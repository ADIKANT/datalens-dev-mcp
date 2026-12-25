"""Exercise each Cloud Data Catalog contract against an independent metadata store."""
from copy import deepcopy

import pytest
from test_access_bindings import submit
from test_platform_environments import ready

from datalens_dev_mcp.api.errors import DataLensApiError
from datalens_dev_mcp.api.schemas import example
from datalens_dev_mcp.operation_store import OperationStore

_SESSION = {"session_id": "session"}


def _site(installation):
    site = installation()
    ready(site)
    for name in ("searchDataCatalog", "batchGetDataCatalogAssets", "getDataCatalogLineage", "getDataCatalogMarkupRules"):
        row = site.sample(name)
        row["sessionId"] = "session"
        site.routes[name] = row
    site.routes["searchDataCatalog"].update(nextPageToken="", results=[])
    asset = site.routes["batchGetDataCatalogAssets"]["assets"][0]
    asset.update(urn="asset", view="FULL", data={"fields": {"internal": {"opaque": True}}})
    asset["columns"][0].update(columnName="price", calculationRule="private-expression",
                               tags=[{"id": "tag", "isAiSuggestion": True}])
    return site, asset


def _apply(site, review, **kw):
    assert review["ok"], review
    return submit(site, review, "data_catalog_apply", allow_metadata_change=True, **kw)


def test_search_lineage_and_asset_scope(installation):
    site, asset = _site(installation)
    site.routes["searchDataCatalog"].update(nextPageToken="next", results=[{"item": "asset", "asset": asset}])
    result = site.invoke("data_catalog", action="search", page_size=8, filter={"has_ai_suggestions": False},
                         any_of=[{"column_term_ids": ["term"]}], exclude={"types": ["CHART"]})
    assert result["ok"] and result["session_id"] == "session" and not result["page_exhausted"], result
    assert site.calls[-1][1] == {"filter": {"hasAiSuggestions": {"value": False}}, "pageSize": "8",
                                 "anyOf": [{"columnTermIds": ["term"]}], "exclude": {"types": ["CHART"]}}
    assert "private-expression" not in str(result) and "opaque" not in str(result)
    assert not site.invoke("data_catalog", action="search", page_token="next", **_SESSION)["ok"]
    result = site.invoke("data_catalog", action="assets", asset_urns=["asset", "another"], **_SESSION)
    assert result["missing_urns"] == ["another"] and result["assets"][0]["urn"] == "asset"
    asset["serviceAccessDenied"] = True
    assert site.invoke("data_catalog", action="assets", asset_urns=["asset"])["assets"] == [
        {"urn": "asset", "serviceAccessDenied": True}
    ]
    site.routes["getDataCatalogLineage"]["assets"] = []
    result = site.invoke("data_catalog", action="lineage", view="NONE", asset_urns=["asset"], direction="UPSTREAM",
                         edge_view="FULL", max_depth=3, **_SESSION)
    assert result["ok"] and result["edges"] and not result["assets"], result
    assert site.calls[-1][1]["maxDepth"] == "3"
    assert not site.invoke("data_catalog", action="rules", session_id="other")["ok"]


@pytest.mark.parametrize("kind,extra,wire", [
    ("domain", {"parent_domain_id": "parent"}, {"parentDomainId": "parent"}),
    ("classification", {"mutual_exclusion": True}, {"mutualExclusion": True}),
    ("tag", {"classification_id": "category"}, {"classificationId": "category"}),
    ("glossary", {"tag_ids": ["link"]}, {"tagIds": ["link"]}),
    ("term", {"glossary_id": "glossary", "synonyms": ["Alias"]}, {"glossaryId": "glossary", "synonyms": ["Alias"]}),
])
def test_create_and_edit_exact_resource_preserve_omissions(installation, kind, extra, wire):
    site, _ = _site(installation)
    row = example(site.registry.schemas["DataCatalogAgent" + kind.title()], site.registry.schemas)
    result = {"sessionId": "session", kind + "Id": "target"}

    def create(req):
        assert req == {"sessionId": "session", "name": "Orders", "description": "Description", **wire}
        row.update(id="target", name="Orders", description="Description", **{k: v for k, v in wire.items() if k != "tagIds"})
        if "tagIds" in wire:
            row["tags"] = [{"id": "link", "isAiSuggestion": False}]
        site.routes["searchDataCatalog"]["results"] = [{"item": kind, kind: row}]
        return result

    def update(req):
        assert req == {**result, "newDescription": {"value": ""}}
        row.update(description="")
        return result

    site.routes["createDataCatalog" + kind.title()] = create
    site.routes["updateDataCatalog" + kind.title()] = update
    plan = site.invoke("data_catalog_preview", action="create_" + kind, name="Orders", description="Description",
                       **_SESSION, **extra)
    assert _apply(site, plan)["readback_verified"]
    before = deepcopy(row)
    plan = site.invoke("data_catalog_preview", action="update_" + kind, target_id="target", description="", **_SESSION)
    answer = _apply(site, plan, operation_id="edit")
    assert answer["readback_verified"] and answer["target_id"] == "target", answer
    assert row == {**before, "description": ""}
    assert _apply(site, plan, operation_id="edit")["reused_receipt"]
    assert "Description" not in str(OperationStore().get("edit"))


def test_rules_recheck_and_asset_readback_include_every_column(installation):
    site, asset = _site(installation)
    rules = site.routes["getDataCatalogMarkupRules"]
    assert site.invoke("data_catalog", action="rules")["rules"]["domainRules"] == rules["domainRules"]

    def update(req):
        assert req == {"sessionId": "session", "newTagsRules": {"value": ""}}
        rules["tagsRules"] = ""
        return {"sessionId": "session", "datacatalogId": "catalog"}

    site.routes["updateDataCatalogMarkupRules"] = update
    args = dict(action="update_rules", tags_rules="", **_SESSION)
    stale = site.invoke("data_catalog_preview", **args)
    rules["documentationRules"] = "Revised"
    assert not _apply(site, stale)["ok"]
    assert not any(m == "updateDataCatalogMarkupRules" for m, _ in site.calls)
    assert _apply(site, site.invoke("data_catalog_preview", **args))["readback_verified"]
    assert rules["documentationRules"] == "Revised"

    def write(req):
        change, = req["changes"]
        assert change["columns"] == [{"columnName": "price", "tags": {"approve": ["tag"]}}]
        asset.update(description="Updated")
        asset["columns"][0]["tags"][0]["isAiSuggestion"] = False
        return {"sessionId": "session", "updatedAssetsCount": "1", "updatedColumnsCount": "1"}

    site.routes["batchUpdateDataCatalogAssets"] = write
    change = {"urn": "asset", "new_description": "Updated",
              "columns": [{"column_name": "price", "tags": {"approve": ["tag"]}}]}
    args = dict(action="update_assets", changes=[change], **_SESSION)
    for item in ({"description_decision": "REJECT"}, {"tags": {"remove": ["x"], "add": ["x"]}},
                 {"columns": [{"column_name": "other", "new_description": "test"}]}):
        assert not site.invoke("data_catalog_preview", **{**args, "changes": [{**change, **item}]})["ok"]
    plan = site.invoke("data_catalog_preview", **args)
    assert not submit(site, plan, "data_catalog_apply", allow_metadata_change=False)["ok"]
    assert _apply(site, plan)["readback_verified"]
    assert not site.invoke("data_catalog_preview", **args)["ok"]


def test_partial_success_retains_uncertainty_and_no_retry(installation):
    site, asset = _site(installation)
    other = {**deepcopy(asset), "urn": "second"}
    site.routes["batchGetDataCatalogAssets"]["assets"].append(other)
    changes = [{"urn": k, "new_description": "New"} for k in ("asset", "second")]

    def partial(req):
        other["description"] = "New"
        return {"sessionId": "session", "updatedAssetsCount": "2", "updatedColumnsCount": "0"}

    site.routes["batchUpdateDataCatalogAssets"] = partial
    plan = site.invoke("data_catalog_preview", action="update_assets", changes=changes, **_SESSION)
    answer = _apply(site, plan, operation_id="partial")
    assert answer["status"] == "uncertain" and not answer["readback_verified"]
    assert _apply(site, plan, operation_id="partial")["reused_receipt"]
    assert [m for m, _ in site.calls].count("batchUpdateDataCatalogAssets") == 1
    site.routes["getDataCatalogMarkupRules"] = DataLensApiError("denied", http_status=403, response_received=True)
    assert not site.invoke("data_catalog_preview", action="update_rules", tags_rules="draft", **_SESSION)["ok"]
    for edition, version in (("enterprise", "3"), ("yacloud", "2")):
        other_site = installation(edition, api_version=version)
        assert not other_site.invoke("data_catalog", action="rules")["ok"]
        assert not other_site.calls
