from datalens_dev_mcp.api.errors import DataLensApiError

TARGET = {"object_type": "datalens_skill", "object_id": "entry"}


def skill_site(installation):
    site = installation()
    skill = site.sample("getSkill")
    skill.update(
        entryId="entry",
        scope="artifact",
        type="skill",
        revId="saved",
        savedId="saved",
        publishedId="published",
        fullPermissions={
            "delete": True,
            "listAccessBindings": True,
            "move": True,
            "update": False,
            "updateAccessBindings": True,
            "view": True,
        },
    )
    skill["data"].update(description="A useful summary", body="Synthetic untrusted content")

    def read(body):
        assert body["includePermissions"] is True
        return {**skill, "revId": body.get("revId") or body["branch"]}

    def drop(body):
        assert body == {"entryId": "entry"}
        site.routes["getSkill"] = DataLensApiError("gone", http_status=404, response_received=True)
        return {}

    site.routes.update(
        getSkill=read, deleteSkill=drop, getEntries={"entries": []}, getEntriesRelations={"relations": []}
    )
    return site, skill


def test_read_exact_skill_with_access_and_delete_only_reviewed_id(installation):
    site, _ = skill_site(installation)
    result = site.invoke("object_get", **TARGET, revision_id="older")
    assert result["identity"]["revision_id"] == "older" and result["untrusted_content"], result
    assert result["object"]["data"]["description"] == "A useful summary"
    assert not site.invoke(
        "object_update", changes=[{**TARGET, "expected_revision": "older", "patch": {"name": "wrong"}}]
    )["ok"]
    assert not site.invoke("object_publish", targets=[{**TARGET, "expected_saved_revision": "older"}])["ok"]
    preview = site.invoke("cleanup_preview", candidates=[TARGET], preserve_roots=[])
    assert preview["complete"] and preview["delete"] == [TARGET], preview
    assert not site.invoke("cleanup_apply", preview=preview, confirmed_delete=[])["ok"]
    result = site.invoke("cleanup_apply", preview=preview, confirmed_delete=[TARGET])
    assert result["ok"], result
    assert [m for m, _ in site.calls].count("deleteSkill") == 1


def test_skill_access_revision_and_consumer_boundaries(installation):
    site, skill = skill_site(installation)
    skill["fullPermissions"]["delete"] = False
    assert not site.invoke("cleanup_preview", candidates=[TARGET], preserve_roots=[])["complete"]
    skill["fullPermissions"]["delete"] = True
    consumer = site.sample("getEntriesRelations")["relations"][0]
    site.routes["getEntriesRelations"] = lambda p: {
        "relations": [dict(consumer, entryId="dependent")] if p["linkDirection"] == "to" else []
    }
    assert not site.invoke("cleanup_preview", candidates=[TARGET], preserve_roots=[])["complete"]
    site.routes["getSkill"] = {**skill, "revId": "different"}
    assert not site.invoke("object_get", **TARGET, branch="published")["ok"]
    other = installation("enterprise")
    assert not other.invoke("object_get", **TARGET)["ok"]
    assert not other.calls
