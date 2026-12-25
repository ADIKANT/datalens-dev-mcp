from copy import deepcopy

import pytest
from test_access_bindings import submit

from datalens_dev_mcp.api.errors import DataLensApiError
from datalens_dev_mcp.api.schemas import example
from datalens_dev_mcp.operation_store import OperationStore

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


def _author(installation):
    site, row = skill_site(installation)
    row["fullPermissions"]["update"] = True
    row.update(key="Notes", collectionId="library")
    row["data"].update(slug="notes", references={"example.md": "Reference content"}, activation="manual")
    site.routes["getSkill"] = lambda _: deepcopy(row)
    parent = site.sample("getCollection")
    rights = example(site.registry.schemas["GetCollectionResult"]["properties"]["permissions"], site.registry.schemas)
    parent.update(collectionId="library", permissions={**rights, "view": True, "createSkill": True})
    site.routes["getCollection"] = parent

    def publish(body):
        row.update(data=deepcopy(body["data"]), revId="next", savedId="next", publishedId="next")
        return {"entry": deepcopy(row)}

    site.routes.update(createSkill=publish, updateSkill=publish)
    return site, row


def test_create_and_update_publish_only_the_reviewed_skill_and_retain_references(installation):
    site, row = _author(installation)
    plan = site.invoke("skill_preview", action="create", name="Notes", collection_id="library",
                       slug="notes", description="Example", body="Untrusted Markdown", references={"read.md": "Sample"})
    assert plan["ok"] and plan["publishes"] and plan["untrusted_content"]
    assert not submit(site, plan, "skill_apply", allow_publish=False)["ok"]
    created = submit(site, plan, "skill_apply", allow_publish=True, operation_id="new")
    assert created["readback_verified"] and "createSkill" in site.validated
    assert row["data"]["activation"] == "onDemand"
    assert "Untrusted Markdown" not in str(OperationStore().get("new"))
    row.update(revId="before", savedId="before", publishedId="before")
    update = site.invoke("skill_preview", action="update", entry_id="entry", expected_revision="before",
                         description="Revised")
    result = submit(site, update, "skill_apply", allow_publish=True, operation_id="revise")
    assert result["readback_verified"] and "updateSkill" in site.validated
    assert row["data"] == {"slug": "notes", "body": "Untrusted Markdown", "description": "Revised",
                           "activation": "onDemand", "references": {"read.md": "Sample"}}
    prior = submit(site, update, "skill_apply", allow_publish=True, operation_id="revise")
    assert prior["reused_receipt"] and not prior["write_replayed"]
    assert [k for k, _ in site.calls].count("updateSkill") == 1


def test_skill_authoring_rejects_drift_reference_loss_and_oversized_utf8(installation):
    site, row = _author(installation)
    change = {"action": "update", "entry_id": "entry", "expected_revision": "saved"}
    for edit in ({"body": " "}, {"body": "я" * 8193}, {"references": {"dir/unsafe.md": "text"}},
                 {"references": {"notes.md": "x" * 32769}}, {"references": {f"{n}.md": "x"*32000 for n in range(9)}}):
        assert not site.invoke("skill_preview", **change, **edit)["ok"]
    plan = site.invoke("skill_preview", **change, references={})
    assert plan["removed_references"] == ["example.md"]
    assert not submit(site, plan, "skill_apply", allow_publish=True)["ok"]
    row["revId"] = row["savedId"] = "newer"
    assert not submit(site, plan, "skill_apply", allow_publish=True, allow_reference_removal=True)["ok"]
    assert not any(k == "updateSkill" for k, _ in site.calls)


def test_skill_update_requires_visible_content_and_rechecks_rights_before_publication(installation):
    site, row = _author(installation)
    plan = site.invoke("skill_preview", action="update", entry_id="entry", expected_revision="saved",
                       description="Clarified instructions")
    assert plan["ok"]
    row["fullPermissions"]["view"] = False
    assert not submit(site, plan, "skill_apply", allow_publish=True)["ok"]
    assert not any(method == "updateSkill" for method, _ in site.calls)


@pytest.mark.parametrize("pending", [False, True])
def test_skill_creation_checks_binding_progress_and_independent_publication(installation, pending):
    site, row = _author(installation)
    create = site.routes["createSkill"]

    def partial(body):
        reply = create(body)
        if pending:
            operation = example(site.registry.schemas["CreateSkillResult"]["properties"]["operation"],
                                site.registry.schemas)
            reply.update(operation={**operation, "id": "binding", "done": False})
        else:
            row["data"]["body"] = "Different readback"
        return reply

    site.routes["createSkill"] = partial
    plan = site.invoke("skill_preview", action="create", name="Notes", collection_id="library",
                       slug="notes", description="Example", body="Expected")
    result = submit(site, plan, "skill_apply", allow_publish=True)
    assert not result["readback_verified"]
    assert result["status"] == ("running" if pending else "uncertain")
    assert result["published_data_verified"] is pending
    other = installation("enterprise")
    assert not other.invoke("object_get", **TARGET)["ok"]
    assert not other.calls
