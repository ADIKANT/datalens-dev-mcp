"""Structural actions always re-read membership, references, permissions and destination before dispatch."""

from copy import deepcopy

import pytest

from datalens_dev_mcp.api.errors import DataLensApiError


def collection(site, key, parent=None):
    return dict(
        site.sample("getCollection"),
        collectionId=key,
        title="Collection " + key,
        parentId=parent,
        permissions={
            k: k != "limitedView"
            for k in (
                "browse",
                "copy",
                "createCollection",
                "createSharedEntry",
                "createWorkbook",
                "delete",
                "limitedView",
                "listAccessBindings",
                "move",
                "update",
                "updateAccessBindings",
                "view",
            )
        },
    )


def book(site, key, collection_id=None):
    row = site.sample("getWorkbook")
    return dict(
        row,
        workbookId=key,
        title="Book " + key,
        collectionId=collection_id,
        status="active",
        permissions={k: k != "limitedView" for k in row["permissions"]},
    )


def structure(site):
    collections = {k: collection(site, k) for k in ("a", "z")}
    books = {k: book(site, k, "a") for k in ("first", "second", "keep")}
    entries = {k: [] for k in books}

    def content(body):
        parent = body["collectionId"]
        return {
            "items": [dict(row, entity="workbook") for row in books.values() if row["collectionId"] == parent]
            + [dict(row, entity="collection") for row in collections.values() if row["parentId"] == parent]
        }

    def remove_books(body):
        return {"workbooks": [books.pop(k) for k in body["workbookIds"]]}

    def move_books(body):
        for key in body["workbookIds"]:
            books[key]["collectionId"] = body["collectionId"]
        return {"workbooks": [books[k] for k in body["workbookIds"]]}

    site.routes.update(
        getCollection=lambda p: collections[p["collectionId"]],
        getCollectionBreadcrumbs=lambda p: [collections[p["collectionId"]]],
        getRootCollectionPermissions={"createCollectionInRoot": True, "createWorkbookInRoot": True},
        getCollectionContent=content,
        getWorkbook=lambda p: books[p["workbookId"]],
        getWorkbookEntries=lambda p: {"entries": entries[p["workbookId"]]},
        getWorkbooksByIds=lambda p: [books[k] for k in p["workbookIds"] if k in books],
        getCollectionsByIds=lambda p: [collections[k] for k in p["collectionIds"] if k in collections],
        getEntriesRelations={"relations": []},
        getEntries={"entries": []},
        deleteWorkbooks=remove_books,
        moveWorkbooks=move_books,
    )
    return collections, books, entries


def apply(site, plan, **override):
    args = {k: plan[k] for k in ("preview_digest", "provider_scope", "change", "confirmed_delete")}
    return site.invoke("container_apply", **{**args, **override})


@pytest.mark.parametrize("edition", ["enterprise", "yacloud"])
@pytest.mark.parametrize("installation", ["3", "2"], indirect=True, ids=["v3", "v2"])
def test_scoped_batch_move_and_delete_with_preservation(installation, edition):
    site = installation(edition)
    _, books, _ = structure(site)
    common = {"workbook_ids": ["first", "second"], "preserve": [{"object_type": "workbook", "object_id": "keep"}]}
    before = deepcopy(books["keep"])
    plan = site.invoke("container_preview", action="move_workbooks", collection_id="z", **common)
    assert plan["ok"] and plan["inherited_access_may_change"], plan
    assert not site.invoke(
        "container_apply", change=plan["change"], preview_digest="bad", provider_scope=plan["provider_scope"]
    )["ok"]
    assert not apply(site, plan, provider_scope="another")["ok"]
    assert [m for m, _ in site.calls if m.startswith("move")] == []
    moved = apply(site, plan, operation_id="move")
    assert moved["ok"] and moved["readback_verified"], moved
    assert books["first"]["collectionId"] == books["second"]["collectionId"] == "z"
    plan = site.invoke("container_preview", action="delete_workbooks", **common)
    assert plan["ok"] and len(plan["confirmed_delete"]) == 2
    assert not apply(site, plan, confirmed_delete=plan["confirmed_delete"][:1])["ok"]
    books["first"]["updatedAt"] = "drift"
    assert not apply(site, plan)["ok"]
    assert len(books) == 3
    fresh = site.invoke("container_preview", action="delete_workbooks", **common)
    result = apply(site, fresh, operation_id="delete")
    assert result["ok"] and result["readback_verified"], result
    assert books == {"keep": before}
    assert len([m for m, _ in site.calls if m.startswith("delete")]) == 1


def test_dependency_and_missing_permissions_block_delete_or_move(installation):
    site = installation()
    collections, books, entries = structure(site)
    entries["first"] = [
        dict(
            site.sample("getWorkbookEntries")["entries"][0],
            entryId="chart",
            workbookId="first",
            isLocked=False,
            scope="widget",
            type="table_node",
        )
    ]
    relation = dict(site.sample("getEntriesRelations")["relations"][0], entryId="outside", workbookId="other")
    site.routes["getEntriesRelations"] = lambda p: {"relations": [relation] if p["linkDirection"] == "to" else []}
    result = site.invoke("container_preview", action="delete_workbooks", workbook_ids=["first", "second"])
    assert not result["ok"] and "outside" in str(result), result
    site.routes["getEntriesRelations"] = {"relations": []}
    own = site.invoke("container_preview", action="delete_collection", collection_id="a")
    assert own["ok"] and {x["object_id"] for x in own["confirmed_delete"]} == {
        "a",
        "first",
        "second",
        "keep",
        "chart",
    }, own
    collections["z"]["permissions"]["createWorkbook"] = False
    assert not site.invoke("container_preview", action="move_workbook", collection_id="z", workbook_id="first")["ok"]
    collections["z"]["permissions"]["createWorkbook"] = True
    books["first"]["permissions"]["move"] = False
    assert not site.invoke("container_preview", action="move_workbook", collection_id="z", workbook_id="first")["ok"]
    assert all(m.startswith("get") for m, _ in site.calls)


def test_creation_parent_conflict_and_incomplete_inventory(installation):
    site = installation()
    collections, _, _ = structure(site)
    plan = site.invoke("container_preview", action="create_collection", parent_id=None, title="Collection z")
    assert not plan["ok"], plan
    site.routes["getCollectionContent"] = {"items": [], "nextPageToken": "stuck"}
    assert not site.invoke("container_preview", action="create_collection", parent_id=None, title="New")["ok"]
    site.routes["getCollectionContent"] = {"items": []}
    site.routes["getCollectionBreadcrumbs"] = [collections["a"], collections["z"]]
    assert not site.invoke("container_preview", action="move_collection", collection_id="a", parent_id="z")["ok"]


def test_failure_after_acceptance_keeps_ack_and_no_new_write(installation):
    site = installation()
    structure(site)
    plan = site.invoke(
        "container_preview", action="move_workbooks", workbook_ids=["first", "second"], collection_id="z"
    )

    def accepted(_):
        site.routes["getWorkbook"] = DataLensApiError("hidden", http_status=404, response_received=True)
        return {"workbooks": [book(site, k, "z") for k in ("first", "second")]}

    site.routes["moveWorkbooks"] = accepted
    result = apply(site, plan, operation_id="readback")
    assert not result["ok"] and result["status"] == "inconclusive", result
    assert site.invoke("operation_get", operation_id="readback")["effect_outcome"] == "applied"
    assert not apply(site, plan, operation_id="readback")["ok"]
    assert [m for m, _ in site.calls].count("moveWorkbooks") == 1


@pytest.mark.parametrize("edition", ["enterprise", "yacloud"])
@pytest.mark.parametrize("kind", ["collection", "workbook"])
@pytest.mark.parametrize("installation", ["3", "2"], indirect=True, ids=["v3", "v2"])
def test_sdk_singleton_lifecycle(installation, edition, kind):
    site = installation(edition)
    collections, books, entries = structure(site)
    mapping = collections if kind == "collection" else books
    parent_field = "parentId" if kind == "collection" else "collectionId"
    parent_key = "parent_id" if kind == "collection" else "collection_id"

    def create(body):
        row = collection(site, "unit", "a") if kind == "collection" else book(site, "unit", "a")
        row.update(title=body["title"], description=body["description"])
        if kind == "workbook":
            row.update(operation=dict(site.sample("createWorkbook")["operation"], done=True))
            entries["unit"] = []
        mapping["unit"] = row
        return row

    def edit(body):
        mapping["unit"].update(body)
        return mapping["unit"]

    def delete(_):
        row = mapping.pop("unit")
        return {"collections": [row]} if kind == "collection" else row

    site.routes.update(
        {
            "create" + kind.title(): create,
            "update" + kind.title(): edit,
            "move" + kind.title(): edit,
            "delete" + kind.title(): delete,
        }
    )
    target = {kind + "_id": "unit"}
    for verb, body in (
        ("create", {parent_key: "a", "title": "Unit", "description": "Overview"}),
        ("update", {**target, "description": "New"}),
        ("move", {**target, parent_key: "z", "title": "Renamed"}),
        ("delete", target),
    ):
        plan = site.invoke("container_preview", action=verb + "_" + kind, **body)
        assert plan["ok"], plan
        result = apply(site, plan, operation_id=verb)
        assert result["ok"] and result["readback_verified"], (verb, result, site.calls[-3:])
        if verb == "move":
            assert mapping["unit"]["title"] == "Renamed"
            assert mapping["unit"][parent_field] == "z"
    assert "unit" not in mapping
    assert [m for m, _ in site.calls if not m.startswith("get")] == [
        verb + kind.title() for verb in ("create", "update", "move", "delete")
    ]


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize("installation", ["3", "2"], indirect=True, ids=["v3", "v2"])
def test_bulk_collections_and_exact_descendants(installation, edition):
    site = installation(edition)
    collections, _, _ = structure(site)
    for k in ("c", "d"):
        collections[k] = collection(site, k)

    def move(body):
        for key in body["collectionIds"]:
            collections[key].update(parentId=body["parentId"])
        return {"collections": [collections[key] for key in body["collectionIds"]]}

    def delete(body):
        return {"collections": [collections.pop(k) for k in body["collectionIds"]]}

    site.routes.update(moveCollections=move, deleteCollections=delete)
    for verb in ("move", "delete"):
        plan = site.invoke(
            "container_preview",
            action=verb + "_collections",
            collection_ids=["c", "d"],
            **({"parent_id": "z"} if verb == "move" else {}),
        )
        assert plan["ok"], plan
        result = apply(site, plan)
        assert result["ok"] and result["readback_verified"], result
    assert sorted(collections) == ["a", "z"]


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize("installation", ["3", "2"], indirect=True, ids=["v3", "v2"])
def test_folder_lifecycle(installation, edition):
    site = installation(edition)
    sites = {}
    sample = site.sample("listDirectory")["entries"][0]
    folder = dict(
        sample,
        key="root/a/",
        name="a",
        entryId="folder",
        scope="folder",
        type="",
        isLocked=False,
        workbookId=None,
        collectionId=None,
        permissions={"execute": True, "admin": True, "edit": True, "read": True},
        links=None,
    )

    def create(body):
        sites["folder"] = folder
        return dict(site.sample("createFolder"), entryId="folder", key=body["key"])

    def move(body):
        sites["folder"].update(key="next/b/", name="b")
        return [{"entryId": "folder", "key": "next/b/", "scope": "folder", "type": ""}]

    def delete(_):
        sites.clear()
        return {}

    if "getTenantDetails" in site.registry.catalog()["operations"]:
        site.routes["getTenantDetails"] = {
            **site.sample("getTenantDetails"),
            "orgId": site.config.org_id,
            "foldersEnabled": True,
        }
    site.routes.update(
        createFolder=create,
        deleteFolder=delete,
        moveFolderEntry=move,
        getEntries=lambda p: {"entries": list(sites.values())},
        getEntriesRelations={"relations": []},
        listDirectory={"entries": [], "breadCrumbs": [], "hasNextPage": False},
    )
    for action, options in (
        ("create_folder", {"key": "root/a/"}),
        ("move_entry", {"entry_id": "folder", "destination": "next/", "name": "b"}),
        ("delete_folder", {"folder_id": "folder"}),
    ):
        plan = site.invoke("container_preview", action=action, **options)
        assert plan["ok"], plan
        result = apply(site, plan)
        assert result["ok"] and result["readback_verified"], result
    assert not sites


def test_empty_cleanup_cannot_replace_a_nonempty_cascade_preview(installation):
    site = installation()
    _, _, entries = structure(site)
    entries["first"] = [
        dict(
            site.sample("getWorkbookEntries")["entries"][0],
            entryId="nested",
            workbookId="first",
            isLocked=False,
            scope="report",
            type="",
        )
    ]
    result = site.invoke(
        "cleanup_preview", candidates=[{"object_id": "first", "object_type": "workbook"}], preserve_roots=[]
    )
    assert not result["ok"] and "dl_container_preview" in str(result), result
