"""Catalog access, table search and creation on separately scoped editions."""

import pytest
from test_access_bindings import submit
from test_platform_environments import process, ready

CREATE_CATALOG = {
    "environment_id": "env",
    "name": "example",
    "storage_class": "STANDARD",
    "max_bytes": 2048,
    "bucket_alias": "Alias",
    "labels": {"team": "synthetic"},
}


def catalog(site, key="catalog", env="env"):
    return {
        "id": key,
        "name": "example",
        "tenantId": "tenant",
        "cloudEnvironmentId": env,
        "organizationId": site.config.org_id or "tenant",
        "createdById": "user",
        "description": "",
        "bucket": {"settings": {"storageClass": "STANDARD", "alias": "Alias", "maxSize": "2048"}},
        "labels": {"team": "synthetic"},
        "permissions": {"read": True, "edit": True},
    }


def setup_catalog(site):
    if site.config.installation == "yacloud":
        ready(site)
    records = []
    site.routes["listCatalogs"] = {"restCatalogs": records, "nextPageToken": ""}

    def create(body):
        assert body == {
            "cloudEnvironmentId": "env",
            "name": "example",
            "bucketSettings": {"storageClass": "STANDARD", "alias": "Alias", "maxSize": "2048"},
            "labels": {"team": "synthetic"},
        }
        records.append(catalog(site))
        return process(done=True, metadata={"restCatalogId": "catalog"})

    site.routes["createRestCatalog"] = create
    return records


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_review_create_catalog_and_verify_under_parent(installation, edition):
    site = installation(edition)
    setup_catalog(site)
    plan = site.invoke("catalog_preview", **CREATE_CATALOG)
    assert plan["ok"] and "allow_cost" in plan["required_authority"], plan
    assert not submit(site, plan, "catalog_apply")["ok"]
    result = submit(site, plan, "catalog_apply", allow_cost=True)
    assert result["ok"] and result["readback_verified"] and result["resource_id"] == "catalog", result
    assert not site.invoke("catalog_preview", **CREATE_CATALOG)["ok"]
    if edition == "enterprise":
        assert "getCloudEnvironment" not in [m for m, _ in site.calls]
        assert not site.invoke("catalog_preview", **{**CREATE_CATALOG, "name": "other", "maintenance_enabled": True})[
            "ok"
        ]
    items = site.invoke(
        "catalog", action="list", environment_id="env", sort_by="name", reverse_order=True, include_permissions=True
    )
    assert items["complete"] and items["items"][0]["id"] == "catalog", items
    assert site.calls[-1][1]["reverseOrder"] is True
    assert not site.invoke("catalog", action="list", environment_id="other")["ok"]


def test_search_and_list_continuation(installation):
    site = installation()
    ready(site)
    site.routes["searchObjects"] = {"results": [{"childrenCount": "1"}], "searchId": "find", "nextPageToken": "p2"}
    result = site.invoke("catalog", action="search", query="example", object_type="rest-catalog-table", page_size=2)
    assert not result["complete"] and result["search_id"] == "find" and result["next_page_token"] == "p2", result
    assert site.calls[-1] == ("searchObjects", {"query": "example", "objectType": "rest-catalog-table", "pageSize": 2})
    queries = site.invoke("catalog", action="search", query="example", object_type="sql-query")
    assert queries["metadata_only"] and site.calls[-1][1]["objectType"] == "sql-query"
    assert "searchObjects" in site.validated
    assert not site.invoke("catalog", action="search", query="example", page_token="p2")["ok"]
    assert not site.invoke("catalog", action="search", query="example", object_type="unknown")["ok"]
    assert not installation("enterprise").invoke("catalog", action="search", query="example")["ok"]


def test_maintenance_target_must_match_the_catalog_environment(installation):
    site = installation()
    setup_catalog(site)
    cluster = site.sample("getSparkCluster")
    cluster.update(id="spark", cloudEnvironmentId="different", status="RUNNING", health="ALIVE")
    site.routes["getSparkCluster"] = cluster
    data = {**CREATE_CATALOG, "maintenance_enabled": True, "maintenance_cluster_id": "spark"}
    assert not site.invoke("catalog_preview", **data)["ok"]
    cluster["cloudEnvironmentId"] = "env"
    assert site.invoke("catalog_preview", **data)["ok"]
    assert "createRestCatalog" not in [k for k, _ in site.calls]
