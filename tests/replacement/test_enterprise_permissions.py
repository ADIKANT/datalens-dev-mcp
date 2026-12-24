"""Verified v3 collection, workbook and shared-entry permissions can be cumulative."""

from copy import deepcopy

import pytest
from test_access_bindings import rights, submit
from test_containers import apply, book, structure

from datalens_dev_mcp.api.errors import DataLensApiError


def _books(site):
    parents, books, entries = structure(site)
    for row in [*parents.values(), *books.values()]:
        row["permissions"]["limitedView"] = True
    return parents["a"], books, entries


def _create(site):
    return site.invoke("container_preview", action="create_workbook", collection_id="a", title="Temporary")


def _delete(site):
    return site.invoke("container_preview", action="delete_workbook", workbook_id="temporary",
                       preserve=[{"object_type": "workbook", "object_id": "keep"}])


def test_collection_can_create_and_remove_only_a_reviewed_empty_workbook(wire):
    site = wire
    assert site.invoke("auth_check")["ok"]
    site.calls.clear()
    _, books, entries = _books(site)
    before = deepcopy(books)

    def create(body):
        assert body["title"] == "Temporary" and body["collectionId"] == "a"
        row = books["temporary"] = book(site, "temporary", "a")
        row["title"] = body["title"]
        row["permissions"]["limitedView"] = True
        entries["temporary"] = []
        reply = site.sample("createWorkbook")
        reply.update({key: row[key] for key in reply.keys() & row.keys()})
        reply["operation"]["done"] = True
        return reply

    def remove(body):
        assert body == {"workbookId": "temporary"}
        row = books.pop("temporary")
        return {key: row[key] for key in site.sample("deleteWorkbook")}

    site.routes.update(createWorkbook=create, deleteWorkbook=remove)
    plan = _create(site)
    assert plan["ok"] and plan["complete"], plan
    assert plan["destination"]["permissions"]["limitedView"] and plan["destination"]["permissions"]["view"]
    result = apply(site, plan, operation_id="create-temporary")
    assert result["ok"] and result["readback_verified"], result
    deletion = _delete(site)
    assert deletion["confirmed_delete"] == [{"object_type": "workbook", "object_id": "temporary"}]
    assert not apply(site, deletion, confirmed_delete=[])["ok"]
    books["temporary"]["permissions"]["view"] = False
    assert not apply(site, deletion)["ok"] and "deleteWorkbook" not in dict(site.calls)
    books["temporary"]["permissions"]["view"] = True
    removed = apply(site, _delete(site), operation_id="delete-temporary")
    assert removed["ok"] and removed["readback_verified"] and books == before, removed
    assert [name for name, _ in site.calls if not name.startswith("get")] == ["createWorkbook", "deleteWorkbook"]


@pytest.mark.parametrize("reason", ["limited_only", "no_create", "no_browse", "unknown", "missing", "incomplete",
                                    "no_view", "hidden", "duplicate", "foreign"])
def test_destination_refuses_incomplete_access_or_membership(enterprise_26_10, reason):
    site = enterprise_26_10
    parent, books, _ = _books(site)
    permissions = parent["permissions"]
    if reason == "limited_only":
        permissions["view"] = False
    elif reason == "no_create":
        permissions["createWorkbook"] = False
    elif reason == "no_browse":
        permissions["browse"] = False
    elif reason == "unknown":
        permissions["view"] = 1
    elif reason == "missing":
        del parent["permissions"]
    elif reason == "no_view":
        del permissions["view"]
    elif reason == "incomplete":
        site.routes["getCollectionContent"] = {"items": [], "nextPageToken": "more"}
    elif reason == "hidden":
        books["first"]["permissions"]["view"] = False
    elif reason == "duplicate":
        site.routes["getCollectionContent"] = {"items": [dict(books["first"], entity="workbook")] * 2}
    else:
        site.routes["getCollectionContent"] = {"items": [dict(books["first"], entity="workbook", collectionId="wrong")]}
    plan = _create(site)
    assert not plan.get("ok") and not plan.get("complete") and all(k.startswith("get") for k, _ in site.calls)


@pytest.mark.parametrize("reason", ["limited_only", "missing_delete", "hidden_child", "pagination"])
def test_both_workbook_deletion_paths_refuse_missing_evidence(enterprise_26_10, reason):
    site = enterprise_26_10
    _, books, entries = _books(site)
    if reason == "limited_only":
        books["first"]["permissions"]["view"] = False
    elif reason == "missing_delete":
        books["first"]["permissions"]["delete"] = False
    elif reason == "pagination":
        site.routes["getWorkbookEntries"] = {"entries": [], "nextPageToken": "1"}
    else:
        row = site.sample("getWorkbookEntries")["entries"][0]
        entries["first"] = [dict(row, entryId="hidden", hidden=True, workbookId="first")]
    delete = site.invoke("container_preview", action="delete_workbook", workbook_id="first")
    assert not delete["ok"], delete
    preview = site.invoke("cleanup_preview", candidates=[{"object_id": "first", "object_type": "workbook"}],
                          preserve_roots=[])
    assert not preview.get("complete") and not preview.get("delete"), preview
    assert all(k.startswith("get") for k, _ in site.calls)


def test_empty_workbook_cleanup_rechecks_effective_rights_and_independent_absence(enterprise_26_10):
    site = enterprise_26_10
    _, books, _ = _books(site)
    target = {"object_id": "first", "object_type": "workbook"}
    plan = site.invoke("cleanup_preview", candidates=[target], preserve_roots=[])
    assert plan["complete"] and plan["delete"] == [target], plan
    books["first"]["permissions"]["delete"] = False
    assert not site.invoke("cleanup_apply", preview=plan, confirmed_delete=[target])["ok"]
    assert "deleteWorkbook" not in dict(site.calls)
    books["first"]["permissions"]["delete"] = True

    def remove(body):
        assert body == {"workbookId": "first"}
        site.routes["getWorkbook"] = DataLensApiError("gone", http_status=404, response_received=True)
        return {**site.sample("deleteWorkbook"), "workbookId": books.pop("first")["workbookId"]}

    site.routes["deleteWorkbook"] = remove
    plan = site.invoke("cleanup_preview", candidates=[target], preserve_roots=[])
    result = site.invoke("cleanup_apply", preview=plan, confirmed_delete=[target])
    assert result["ok"] and result["results"][0]["absence_verified"], result
    assert site.calls[-1][0] == "getWorkbooksByIds" and set(books) == {"second", "keep"}


def shared_workbook_plan(site, case="both"):
    assert site.invoke("auth_check")["ok"]
    site.calls.clear()
    source = {"limitedView": True, "view": case != "source_limited",
              "createEntryBinding": case != "only_limited_binding", "createLimitedEntryBinding": True}
    target = {"limitedView": True, "view": case != "target_limited", "update": case != "no_update", "delete": True}
    claims = rights(site, entries={"source": source}, workbooks={"target": target} if case != "missing" else {})
    if case == "hidden":
        claims["entries"]["source"]["error"] = "NOT_FOUND"
    bindings = {"items": []}
    if case == "incomplete":
        bindings["nextPageToken"] = "opaque"
    pair = {"sourceId": "source", "targetId": "target"}

    def bind(payload):
        assert payload == {**pair, "delegation": False}
        bindings["items"].append({"entity": "workbook", "workbookId": "target", "collectionId": None,
                                  "collectionTitle": None, "title": "New", "isDelegated": False})
        return {**pair, "isDelegated": False}

    site.routes.update(getSharedEntryBindings=bindings, getEntriesRelations={"relations": []},
                       getSharedEntryDelegation={**pair, "isDelegated": False}, createSharedEntryBinding=bind)
    plan = site.invoke("shared_preview", action="create", delegation=False, source_id="source", target_id="target",
                       target_type="workbook")
    return plan, claims, bindings


@pytest.mark.parametrize("case", ["both", "source_limited", "target_limited", "only_limited_binding", "no_update",
                                  "missing", "hidden", "incomplete", "changed"])
def test_shared_connection_binding_requires_full_visibility_and_explicit_rights(wire, case):
    site = wire
    plan, claims, bindings = shared_workbook_plan(site, case)
    pair = {"sourceId": "source", "targetId": "target"}
    if case not in {"both", "changed"}:
        assert not plan["ok"] and not bindings["items"] and all(k.startswith("get") for k, _ in site.calls)
        return
    assert plan["ok"] and plan["permission_verified"], plan
    if case == "changed":
        claims["entries"]["source"]["fullPermissions"]["view"] = False
        assert not submit(site, plan, "shared_apply")["ok"] and not bindings["items"]
        return
    result = submit(site, plan, "shared_apply")
    assert result["ok"] and result["readback_verified"], result
    assert [k for k, _ in site.calls if not k.startswith("get")] == ["createSharedEntryBinding"]
    assert ("getSharedEntryDelegation", pair) in site.calls
