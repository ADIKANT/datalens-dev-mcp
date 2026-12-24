import pytest


@pytest.mark.parametrize("edition", ["enterprise", "yacloud"])
@pytest.mark.parametrize("installation", ["3", "2"], indirect=True, ids=["v3", "v2"])
def test_search_uses_closed_fields_and_opaque_tokens(installation, edition):
    site = installation(edition)
    site.routes["getEntries"] = {"entries": [], "nextPageToken": "next"}
    args = {
        "action": "entries",
        "ids": ["a"],
        "scopes": ["report", "widget"],
        "created_by": ["author"],
        "name": "Sample",
        "type": ["table_node"],
        "order_field": "name",
        "page_size": 5,
        "include_links": True,
    }
    singleton = edition == "enterprise" and site.config.api_version == "2"
    if singleton:
        assert not site.invoke("navigation", **args)["ok"]
        args["scopes"] = ["widget"]
        assert not site.invoke("navigation", **{**args, "type": ["a", "b"]})["ok"]
        assert not site.calls
    result = site.invoke("navigation", **args)
    assert result["ok"] and not result["complete"] and result["next_page_token"] == "next", result
    assert site.calls[0] == (
        "getEntries",
        {
            "filters": {"name": "Sample"},
            "ids": ["a"],
            "type": "table_node" if singleton else ["table_node"],
            **({"scope": "widget"} if singleton else {"scopes": ["report", "widget"]}),
            "createdBy": ["author"],
            "includeLinks": True,
            "orderBy": {"field": "name", "direction": "asc"},
            "pageSize": 5,
        },
    )
    site.routes["getEntries"] = {"entries": []}
    assert site.invoke("navigation", page_token="next", **args)["complete"]
    assert site.calls[-1][1]["pageToken"] == "next"
    for invalid in (
        {"scope": "report"},
        {"type": []},
        {"type": [str(i) for i in range(11)]},
        {"method": "deleteReport"},
        {"include_data": True},
        {"page": 1},
        {"scopes": ["unknown"]},
    ):
        assert not site.invoke("navigation", **{**args, **invalid})["ok"]
    assert len(site.calls) == 2


def test_collection_and_directory_pagination_are_not_interchangeable(installation):
    site = installation()
    site.routes["getCollectionContent"] = {"items": [], "nextPageToken": "opaque"}
    site.routes["getTenantDetails"] = {
        **site.sample("getTenantDetails"),
        "orgId": site.config.org_id,
        "foldersEnabled": True,
    }
    site.routes["listDirectory"] = {"entries": [], "breadCrumbs": [], "hasNextPage": True}
    result = site.invoke("collections", action="content", collection_id=None, page_token="from", mode="onlyWorkbooks")
    assert result["next_page_token"] == "opaque" and not result["complete"]
    assert site.calls[0][1]["page"] == "from" and site.calls[0][1]["collectionId"] is None
    result = site.invoke("navigation", action="directory", path="Synthetic/", page=3)
    assert result["next_page"] == 4 and not result["complete"]
    assert site.calls[1][0] == "getTenantDetails" and site.calls[2][1]["page"] == 3
    assert not site.invoke("navigation", action="directory", page_token="from")["ok"]
    site.runtime.tenant_features = {"foldersEnabled": False}
    assert site.invoke("navigation", action="directory")["code"] == "feature_disabled"
    assert len(site.calls) == 3


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize("installation", ["3", "2"], indirect=True, ids=["v3", "v2"])
def test_batch_preserves_order_and_does_not_infer_deletion(installation, edition):
    site = installation(edition)
    rows = [{**site.sample("getWorkbooksByIds")[0], "workbookId": key} for key in ["b", "a"]]
    site.routes["getWorkbooksByIds"] = rows
    result = site.invoke("collections", action="workbooks", workbook_ids=["a", "b", "missing"])
    assert [x["workbookId"] for x in result["items"]] == ["a", "b"]
    assert result["unresolved"] == ["missing"] and not result["complete"]
    site.routes["getWorkbooksByIds"] = [*rows, *rows]
    assert not site.invoke("collections", action="workbooks", workbook_ids=["a", "b"])["ok"]


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize("installation", ["3", "2"], indirect=True, ids=["v3", "v2"])
def test_workbook_filter_binding_and_requested_order(installation, edition):
    site = installation(edition)
    sample = site.sample("getWorkbookEntries")["entries"][0]
    site.routes["getWorkbookEntries"] = {
        "entries": [
            {
                **sample,
                "workbookId": "b",
                "entryId": entry,
                "scope": "report",
                "type": "",
                "permissions": {"read": True, "edit": False, "execute": False, "admin": False},
            }
            for entry in ("z", "a")
        ],
        "nextPageToken": "more",
    }
    args = {
        "workbook_id": "b",
        "page_size": 2,
        "max_pages": 1,
        "scope": ["report", "dash"],
        "created_by": "author",
        "order_field": "scope",
        "order_direction": "desc",
        "include_permissions": True,
    }
    if site.config.api_version == "2" and edition == "enterprise":
        assert not site.invoke("workbook_entries", **args)["ok"]
        assert not site.calls
        args["order_field"] = "name"
    result = site.invoke("workbook_entries", **args)
    assert result["ok"], result
    assert [x["id"] for x in result["objects"]] == ["z", "a"]
    assert result["objects"][0]["permissions"]["read"]
    assert site.calls[0][1] == {
        "workbookId": "b",
        "createdBy": "author",
        "scope": ["report", "dash"],
        "pageSize": 2,
        "page": 0,
        "includePermissionsInfo": True,
        "orderBy": {"field": args["order_field"], "direction": "desc"},
    }
    assert not site.invoke("workbook_entries", continuation=result["continuation"], name="other", **args)["ok"]
    site.routes["getWorkbooksList"] = {"workbooks": []}
    assert site.invoke(
        "workbooks_list",
        collection_id="c",
        filter_string="Test",
        only_my=True,
        order_field="updatedAt",
        order_direction="asc",
    )["complete"]
    assert site.calls[-1][1]["filterString"] == "Test" and site.calls[-1][1]["orderField"] == "updatedAt"


def test_favorites_and_suggestions_are_scoped(installation):
    site = installation()
    site.routes["listFavorites"] = {"entities": []}
    site.routes["dlsSuggest"] = [{"name": "Person", "cloud_user_id": "synthetic", "type": "user"}]
    site.routes["checkFavorites"] = [{"entityType": "entry", "entityId": "a", "isFavorite": True, "displayAlias": None}]
    assert site.invoke("navigation", action="favorites", entity_types=["entry"])["complete"]
    assert site.invoke("navigation", action="suggest", search_text="Per")["items"][0]["name"] == "Person"
    entities = [{"entity_id": "a", "entity_type": "entry"}]
    assert site.invoke("navigation", action="favorite_status", entities=entities)["items"][0]["isFavorite"]
    assert not site.invoke("navigation", action="favorites", entities=entities)["ok"]
    assert all(m in {"checkFavorites", "dlsSuggest", "listFavorites"} for m, _ in site.calls)


def _file_entry(**overrides):
    return {
        "entryId": "example", "scope": "connection", "type": "file", "name": "Example",
        "collectionId": None, "workbookId": "book", "key": "book/example", "hidden": False,
        "createdBy": "owner", "updatedBy": "owner", "createdAt": "2026-01-01T00:00:00Z",
        "updatedAt": "2026-01-01T00:00:00Z", "savedId": "rev", "publishedId": None,
        "isFavorite": False, "isLocked": False, "meta": {"opaque": "private"}, **overrides,
    }


@pytest.mark.parametrize("options", [{}, {"include_links": False}])
def test_navigation_cloud_v3_accepts_omitted_links_only_when_not_requested(installation, options):
    site = installation()
    row = _file_entry()
    locked = {"isLocked": True, "entryId": "locked", "scope": "dataset", "type": "dataset", "name": "Locked"}
    site.routes["getEntries"] = {"entries": [locked, row], "nextPageToken": "more"}
    result = site.invoke("navigation", action="entries", page_size=2, **options)
    assert result["ok"] and not result["complete"] and result["next_page_token"] == "more", result
    assert result["items"] == [locked, {k: v for k, v in row.items() if k != "meta"}]
    assert "links" not in row
    expected = {"includeLinks": False} if options else {}
    assert site.calls == [("getEntries", {"pageSize": 2, **expected})]


def test_navigation_cloud_v3_keeps_required_and_malformed_fields_strict(installation):
    site = installation()
    for row, options in [
        (_file_entry(), {"include_links": True}),
        (_file_entry(links=["invalid"]), {}),
        (_file_entry(links={"dataset": 1}), {"include_links": False}),
        (_file_entry(links=False), {"include_links": True}),
        (_file_entry(savedId=None), {}),
        ({k: v for k, v in _file_entry().items() if k != "meta"}, {}),
    ]:
        site.routes["getEntries"] = {"entries": [row]}
        result = site.invoke("navigation", action="entries", **options)
        assert result["code"] == "invalid_response", result
    for links in [None, {}, {"model": "dataset"}]:
        site.routes["getEntries"] = {"entries": [_file_entry(links=links)]}
        result = site.invoke("navigation", action="entries", include_links=True)
        assert result["items"][0]["links"] == links


def test_navigation_omission_is_not_an_openapi_or_cross_edition_change():
    from datalens_dev_mcp.api.errors import DataLensApiError
    from datalens_dev_mcp.api.schemas import OperationRegistry

    value = {"entries": [_file_entry()]}
    registry = OperationRegistry.load()
    registry.validate_response("getEntries", value, request={"scope": "connection"})
    assert "links" not in value["entries"][0]
    with pytest.raises(DataLensApiError):
        registry.validate("getEntries", value, response=True)
    with pytest.raises(DataLensApiError):
        registry.validate_response("getEntries", value)
    for installation, version in [("enterprise", "3"), ("yacloud", "2")]:
        with pytest.raises(DataLensApiError):
            OperationRegistry.load(installation, version).validate_response("getEntries", value, request={})
