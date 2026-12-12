"""Ownership, scope drift and data minimization across Platform operations."""

import json

import pytest
from test_access_bindings import submit
from test_platform_clusters import CREATE as CLUSTER
from test_platform_clusters import approved, engines
from test_platform_environments import CREATE, DELETE, process, ready

from datalens_dev_mcp.api.schemas import example, resolve
from datalens_dev_mcp.objects.platform_logs import safe_log


@pytest.mark.parametrize("done", [False, True])
def test_unresolved_create_cannot_be_duplicated_with_a_new_operation_id(installation, done):
    site = installation()
    ready(site)
    site.routes.update(createCloudEnvironment=process(done=done, metadata={"cloudEnvironmentId": "pending"}))
    plan = site.invoke("environment_preview", **CREATE)
    first = submit(site, plan, "environment_apply", operation_id="first", allow_cost=True)
    assert first["status"] == ("inconclusive" if done else "running")
    second = submit(site, plan, "environment_apply", operation_id="duplicate", allow_cost=True)
    assert not second["ok"] and "first" in second["error"]
    assert [m for m, _ in site.calls].count("createCloudEnvironment") == 1


def test_disagreeing_ids_never_prove_creation(installation):
    site = installation()
    ready(site)
    site.routes.update(createCloudEnvironment=process(metadata={"cloudEnvironmentId": "one"}))
    plan = site.invoke("environment_preview", **CREATE)
    first = submit(site, plan, "environment_apply", operation_id="first", allow_cost=True)
    assert first["status"] == "running"
    site.routes.update(getLakehouseOperation=process(done=True, metadata={"cloudEnvironmentId": "two"}))
    site.routes["getCloudEnvironment"].update(id="two", name="Second", storage={"maxSize": "4096"})
    result = site.invoke("platform_operation", operation_id="first")
    assert not result["ok"] and not result.get("readback_verified")
    assert not [b for m, b in site.calls if m == "getCloudEnvironment" and b["id"] == "two"]


def test_conflicting_resource_identifiers_within_response(installation):
    site = installation()
    ready(site)
    site.routes.update(
        createCloudEnvironment=process(done=True, response={"cloudEnvironmentId": "one", "resourceId": "two"})
    )
    plan = site.invoke("environment_preview", **CREATE)
    site.routes["getCloudEnvironment"] = dict(
        site.routes["getCloudEnvironment"], id="one", name="Second", storage={"maxSize": "4096"}
    )
    result = submit(site, plan, "environment_apply", operation_id="first", allow_cost=True)
    assert not result.get("readback_verified")
    assert not [b for m, b in site.calls if m == "getCloudEnvironment" and b["id"] == "one"]


def test_environment_delete_detects_visible_airflow_dependency(installation):
    site = installation()
    engines(site, "airflow")
    site.routes["listCatalogs"] = {"restCatalogs": [], "nextPageToken": ""}
    assert not site.invoke("environment_preview", **DELETE)["ok"]
    assert any(m == "getAirflowCluster" for m, _ in site.calls)


def test_cluster_review_binds_environment_network(installation):
    site = installation()
    engines(site, "trino", existing=False)
    plan = site.invoke("cluster_preview", **CLUSTER["trino"])
    assert plan["ok"], plan
    site.routes["getCloudEnvironment"]["securityGroupIds"].append("changed")
    result = approved(site, plan, "create")
    assert not result["ok"] and not [m for m, _ in site.calls if m == "createTrinoCluster"]


@pytest.mark.parametrize("variant", [0, 7])
def test_catalog_discovery_does_not_materialize_opaque_sql_and_provider_payloads(installation, variant):
    site = installation()
    ready(site)
    schema = resolve(site.registry.get("searchObjects")["response_schema"], site.registry.schemas)
    item_schema = resolve(schema["properties"]["results"]["items"], site.registry.schemas)
    row = example(item_schema, site.registry.schemas, variant=variant)
    if variant == 0:
        row["asset"]["payload"] = "opaque-provider-data"
        row["asset"]["query"]["text"] = "opaque-provider-data"
    else:
        row["query"]["statement"] = "opaque-provider-data"
    site.routes["searchObjects"] = {"results": [row], "searchId": "find", "nextPageToken": ""}
    result = site.invoke("catalog", action="search", query="example")
    assert result["ok"] and result["items"][0]["detailedObject"] == row["detailedObject"], result
    assert "opaque-provider-data" not in json.dumps(result)


def test_private_log_continuations_and_credentials_are_withheld():
    assert "hidden-value" not in safe_log("auth failed\napi_key:\n   hidden-value\nnormal message")
    assert "hidden-value" not in safe_log("jdbc:postgresql://login:hidden-value@db.example/db")


def test_failed_operation_is_terminal_for_that_operation_id(installation):
    site = installation()
    ready(site)
    site.routes.update(createCloudEnvironment=process(done=True, error={"code": 7, "message": "untrusted"}))
    plan = site.invoke("environment_preview", **CREATE)
    for _ in range(2):
        result = submit(site, plan, "environment_apply", operation_id="same", allow_cost=True)
        assert result["status"] == "failed", result
    assert result["reused_receipt"]
    assert [m for m, _ in site.calls].count("createCloudEnvironment") == 1
