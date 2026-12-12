"""Exact subject deltas and readback. All actors and grants are synthetic."""

import pytest

from datalens_dev_mcp.api.errors import DataLensApiError
from datalens_dev_mcp.api.schemas import example, resolve


def rights(site, **entities):
    schema = resolve(site.registry.get("getPermissionsBulk")["response_schema"], site.registry.schemas)
    claims = {key: {} for key in ("collections", "workbooks", "entries")}
    for kind, rows in entities.items():
        item = schema["properties"][kind]["additionalProperties"]["anyOf"][0]["properties"]
        name = "fullPermissions" if kind == "entries" else "permissions"
        kind_schema = resolve(item[name], site.registry.schemas)
        if "anyOf" in kind_schema:
            kind_schema = resolve(kind_schema["anyOf"][0], site.registry.schemas)
        for key, options in rows.items():
            val = example(kind_schema, site.registry.schemas)
            val.update(options)
            claims[kind][key] = {name: val}

    def bulk(payload):
        return {
            kind: {
                k: v
                for k, v in records.items()
                if k
                in payload.get(
                    {"entries": "entryIds", "workbooks": "workbookIds", "collections": "collectionIds"}[kind], []
                )
            }
            for kind, records in claims.items()
        }

    site.routes["getPermissionsBulk"] = bulk
    return claims


def grant(role, object_id="book"):
    return {"roleId": role, "inheritedFrom": {"id": object_id, "type": "workbook"}}


def actor(sid, role=None, kind="USER_ACCOUNT", inherited=()):
    return {
        "subjectClaims": {"email": "synthetic@example.invalid", "sub": sid, "subType": kind},
        "accessBindings": [grant(role)] if role else [],
        "inheritedAccessBindings": [grant(r, "root") for r in inherited],
    }


def submit(site, review, tool="access_apply", **opts):
    return site.invoke(tool, **{**{k: review[k] for k in ("provider_scope", "change", "preview_digest")}, **opts})


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize(
    "kind,group,field,prefix",
    [
        ("workbook", "workbooks", "workbookId", "Workbook"),
        ("collection", "collections", "collectionId", "Collection"),
        ("shared_entry", "entries", "entryId", "SharedEntry"),
    ],
)
@pytest.mark.parametrize("installation", ["3", "2"], indirect=True, ids=["v3", "v2"])
def test_role_replacement_is_exact_and_readback_is_independent(installation, edition, kind, group, field, prefix):
    site = installation(edition)
    claims = rights(
        site, **{group: {"book": {"updateAccessBindings": True, "listAccessBindings": True, "limitedView": False}}}
    )
    base = (
        "datalens."
        + {"workbook": "workbooks", "collection": "collections", "shared_entry": "sharedEntries"}[kind]
        + "."
    )
    old, new = base + "viewer", base + "editor"
    others = actor("owner", base + "admin")
    people = [others, actor("team", old, "GROUP", [base + "viewer"])]
    listing = "list" + prefix + "AccessBindings"
    writing = "update" + prefix + "AccessBindings"

    def page(p):
        assert p[field] == "book" and p["getInheritedBindings"]
        return {
            "subjectsWithBindings": people[1:] if p.get("pageToken") else people[:1],
            "nextPageToken": "" if p.get("pageToken") else "more",
        }

    def update(p):
        assert p == {
            field: "book",
            "deltas": [
                {"action": action, "accessBinding": {"subject": {"id": "team", "type": "group"}, "roleId": role}}
                for action, role in [("REMOVE", old), ("ADD", new)]
            ],
        }
        people[1]["accessBindings"] = [grant(new)]
        return {**site.sample(writing), "done": True, "id": "ack"}

    site.routes.update({listing: page, writing: update})
    change = {
        "action": kind,
        "object_id": "book",
        "subject_type": "group",
        "subject_id": "team",
        "remove_role": old,
        "add_role": new,
    }
    listing_result = site.invoke("access", action=kind, object_id="book", inherited=True)
    assert listing_result["ok"], listing_result
    site.calls.clear()
    plan = site.invoke("access_preview", **change)
    if kind == "shared_entry" and (edition == "enterprise" or site.config.api_version == "2"):
        assert not plan["ok"] and not site.calls
        return
    assert plan["ok"] and plan["inherited_roles"] == [base + "viewer"], plan
    assert plan["direct_roles"] == [old] and plan["requested_roles"] == [new]
    assert plan["additional_capabilities"] and plan["dependent_access_may_change"]
    assert not submit(site, plan, provider_scope="wrong")["ok"]
    assert not submit(site, plan, change={**change, "subject_id": "owner"})["ok"]
    people.append(actor("visitor", base + "viewer"))
    assert not submit(site, plan)["ok"] and writing not in [k for k, _ in site.calls]
    people.pop()
    result = submit(site, plan, operation_id="roles")
    assert result["ok"] and result["readback_verified"], result
    assert people[0] == others and people[1]["inheritedAccessBindings"] == [grant(base + "viewer", "root")]
    assert [m for m, _ in site.calls].count(writing) == 1
    claims[group]["book"]["fullPermissions" if group == "entries" else "permissions"]["updateAccessBindings"] = False
    assert not site.invoke("access_preview", **{**change, "remove_role": new, "add_role": old})["ok"]


def test_direct_acl_does_not_remove_inherited_rights_or_other_roles(installation):
    site = installation()
    rights(site, workbooks={"book": {"updateAccessBindings": True, "listAccessBindings": True, "limitedView": False}})
    admin = "datalens.workbooks.admin"
    people = [actor("me", admin, inherited=["datalens.workbooks.viewer"]), actor("other", admin)]
    site.routes.update(listWorkbookAccessBindings={"subjectsWithBindings": people, "nextPageToken": ""})
    who = {"action": "workbook", "object_id": "book", "subject_id": "me", "subject_type": "userAccount"}
    for options in [
        {"remove_role": "datalens.workbooks.viewer"},
        {"add_role": admin},
        {"add_role": "datalens.admin"},
        {"add_role": admin, "remove_role": admin},
        {"nested": True, "remove_role": admin},
    ]:
        assert not site.invoke("access_preview", **who, **options)["ok"]
    review = site.invoke("access_preview", **who, remove_role=admin)
    assert review["admin_loss_risk"] and not submit(site, review)["ok"]

    def wrong(_):
        people.clear()
        return {**site.sample("updateWorkbookAccessBindings"), "done": True}

    site.routes["updateWorkbookAccessBindings"] = wrong
    result = submit(site, review, allow_admin_loss=True)
    assert result["status"] == "inconclusive" and not result["readback_verified"], result


@pytest.mark.parametrize("edition", ["enterprise", "yacloud"])
@pytest.mark.parametrize("installation", ["3", "2"], indirect=True, ids=["v3", "v2"])
def test_folder_acl_single_entry_diff(installation, edition):
    site = installation(edition)
    access = {"editable": True, "permissions": {}, "pendingPermissions": {}}
    site.routes["getPermissions"] = access
    current = site.invoke("access", action="folder_entry", entry_id="item")
    assert current["ok"], current

    def mutate(p):
        assert p == {
            "entryId": "item",
            "nested": False,
            "checkType": "straight",
            "body": {"diff": {"added": {"acl_view": [{"subject": "user-x"}]}}},
        }
        from datalens_dev_mcp.api.schemas import example

        row = example(site.registry.schemas["DlsPermissionParticipant"], site.registry.schemas)
        row.update(kind="user", name="user-x", subject={"cloud_user_id": "user-x"})
        access["permissions"] = {"acl_view": [row]}
        return {"result": "ok"}

    site.routes["modifyPermissions"] = mutate
    plan = site.invoke(
        "access_preview",
        action="folder_entry",
        object_id="item",
        subject_id="user-x",
        subject_type="user",
        add_role="acl_view",
    )
    assert plan["ok"], plan
    result = submit(site, plan)
    assert result["readback_verified"], result
    access["editable"] = False
    assert not site.invoke("access_preview", **plan["change"])["ok"]


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize("installation", ["3", "2"], indirect=True, ids=["v3", "v2"])
def test_members_bulk_and_hidden_entries_and_denied_role(installation, edition):
    site = installation(edition)
    user = site.sample("batchListMembers")["members"][0]
    site.routes.update(
        batchListMembers={"members": [user], "nextPageToken": "more"},
        getEntriesPermissions={"one": {"error": "NOT_FOUND"}},
        getPermissionsBulk={"workbooks": {}, "entries": {}, "collections": {}},
    )
    result = site.invoke("access", action="members", tab_id="GROUP", language="ru", page_size=1, search="group")
    assert result["next_page_token"] == "more" and "pictureData" not in str(result)
    assert site.calls[0][1] == {"tabId": "GROUP", "language": "ru", "pageSize": 1, "search": "group"}
    assert not site.invoke("access", action="bulk")["ok"]
    assert not site.invoke("access", action="bulk", workbook_ids=["book"])["complete"]
    assert not site.invoke("access", action="entries", entry_ids=["one"])["complete"]
    site.routes["getEntriesPermissions"] = {"unrelated": {"error": "NOT_FOUND"}}
    assert not site.invoke("access", action="entries", entry_ids=["one"])["ok"]
    site.routes["getPermissionsBulk"] = DataLensApiError("denied", http_status=403, response_received=True)
    assert site.invoke("access", action="bulk", entry_ids=["item"])["code"] == "permission_denied"
