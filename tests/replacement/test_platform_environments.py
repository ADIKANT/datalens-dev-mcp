"""Cloud environment changes and independent, scoped Lakehouse operation confirmation."""

import json

import pytest
from test_access_bindings import submit

from datalens_dev_mcp.api.errors import DataLensApiError
from datalens_dev_mcp.operation_store import OperationStore


def ready(site, enabled=True):
    site.routes["getTenantDetails"] = {
        "tenantId": "tenant",
        "orgId": site.config.org_id,
        "dlpEnabled": enabled,
        "foldersEnabled": False,
        "settings": {},
    }
    return environment(site)


def environment(site):
    env = site.sample("getCloudEnvironment")
    env.update(
        id="env",
        name="Example",
        tenantId="tenant",
        cloudId="cloud",
        subnetId="subnet",
        securityGroupIds=["sg1"],
        status="READY",
        storage={"maxSize": "2048"},
        permissions={"read": True, "update": True, "delete": True},
    )
    site.routes.update(
        getEntries={"entries": []},
        getCloudEnvironment=env,
        listCloudEnvironments={"cloudEnvironments": [env], "nextPageToken": ""},
        listCatalogs={"restCatalogs": [], "nextPageToken": ""},
        listTrinoClusters={"clusters": [], "nextPageToken": ""},
        listSparkClusters={"sparkClusters": [], "nextPageToken": ""},
        listDataTransfers={"transfers": [], "nextPageToken": ""},
        listBucketObjects={"keys": [], "nextPageToken": ""},
    )
    return env


def process(identifier="operation", done=False, **extra):
    return {"id": identifier, "metadata": {}, "done": done, **extra}


CREATE = {
    "action": "create",
    "name": "Second",
    "cloud_id": "cloud",
    "subnet_id": "subnet",
    "security_group_ids": ["sg1"],
    "storage_max_bytes": 4096,
}
RENAME = {"action": "update", "environment_id": "env", "name": "Another"}
DELETE = {"action": "delete", "environment_id": "env"}


def test_list_and_read_are_bounded_and_scope_checked(installation):
    site = installation()
    env = ready(site)
    site.routes["listCloudEnvironments"]["nextPageToken"] = "next"
    result = site.invoke(
        "environment", action="list", filters=['name="Example"'], page_size=5, include_permissions=True
    )
    assert not result["complete"] and result["next_page_token"] == "next"
    assert result["items"][0]["id"] == "env"
    assert site.calls[-1] == (
        "listCloudEnvironments",
        {"pageSize": 5, "includePermissions": True, "filter": ['name="Example"']},
    )
    item = site.invoke("environment", action="get", environment_id="env")
    assert item["environment"]["storage"]["maxSize"] == "2048"
    env["tenantId"] = "elsewhere"
    assert not site.invoke("environment", action="get", environment_id="env")["ok"]
    env["tenantId"] = "tenant"
    assert not site.invoke("environment", action="get", environment_id="other")["ok"]
    assert not site.invoke("environment", action="list", filters=["unreviewed"])["ok"]


def test_platform_off_or_method_absent(installation):
    site = installation()
    ready(site, enabled=False)
    assert site.invoke("environment", action="list")["code"] == "feature_disabled"
    assert not any(k != "getTenantDetails" for k, _ in site.calls)
    site = installation("enterprise")
    assert site.invoke("environment_preview", **CREATE)["code"] == "not_available_in_installation"
    assert not site.calls


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_external_operation_exposes_only_safe_status(installation, edition):
    site = installation(edition)
    if edition == "yacloud":
        ready(site)
    site.routes["getLakehouseOperation"] = process(
        done=True,
        description="Example",
        createdAt={"seconds": "1"},
        modifiedAt={"seconds": "2"},
        metadata={"envId": "env", "privateKey": "never-persist"},
        response={"id": "env", "token": "never-persist"},
    )
    result = site.invoke("platform_operation", lakehouse_operation_id="operation")
    assert (
        result["ok"] and result["done"] and result["status"] == "operation_done" and not result["readback_verified"]
    ), result
    assert result["created_at"] == {"seconds": "1"} and result["modified_at"] == {"seconds": "2"}
    assert result["response"]["id"] == "env" and "never-persist" not in json.dumps(result)
    assert not site.invoke("platform_operation", lakehouse_operation_id="elsewhere")["ok"]
    assert not site.invoke("platform_operation", lakehouse_operation_id="operation", operation_id="oops")["ok"]
    site.routes["getLakehouseOperation"] = process(
        done=True, error={"code": 7, "message": "private-issue", "details": [{"token": "never-persist"}]}
    )
    late = site.invoke("platform_operation", lakehouse_operation_id="operation")
    assert late["code"] == "platform_operation_failed" and late["error_code"] == 7 and not late["ok"]
    assert "private-issue" not in json.dumps(late) and "never-persist" not in json.dumps(late)


def test_create_resume_and_recheck_independently(installation):
    site = installation()
    ready(site)
    operation = process(metadata={"cloudEnvironmentId": "new"})
    site.routes.update(createCloudEnvironment=operation)
    plan = site.invoke("environment_preview", **CREATE)
    assert plan["ok"] and "allow_cost" in plan["required_authority"] and plan["cost_estimate"] is None
    assert not submit(site, plan, "environment_apply", operation_id="create-env")["ok"]
    assert "createCloudEnvironment" not in [k for k, _ in site.calls]
    result = submit(site, plan, "environment_apply", operation_id="create-env", allow_cost=True)
    assert result["status"] == "running" and not result["readback_verified"]
    assert result["lakehouse_operation_id"] == "operation"
    assert site.calls[-1] == (
        "createCloudEnvironment",
        {
            "name": "Second",
            "cloudId": "cloud",
            "subnetId": "subnet",
            "securityGroupIds": ["sg1"],
            "storage": {"maxSize": "4096"},
        },
    )
    other = installation("enterprise")
    assert other.invoke("platform_operation", operation_id="create-env")["code"] == "scope_mismatch"
    assert not other.calls
    again = installation()
    new = ready(again)
    new.update(id="new", name="Second", status="CREATING", storage={"maxSize": "4096"})
    again.routes["getLakehouseOperation"] = {**operation, "done": True, "response": {"id": "new"}}
    result = again.invoke("platform_operation", operation_id="create-env")
    assert not result["readback_verified"] and result["status"] == "running", result
    new.update(status="READY")
    final = again.invoke("operation_reconcile", operation_id="create-env")
    assert final["ok"] and final["readback_verified"] and final["resource_id"] == "new", final
    assert not any(m.startswith("create") for m, _ in again.calls)


def test_current_environment_dependencies_and_permissions_bound_to_preview(installation):
    site = installation()
    env = ready(site)
    assert not site.invoke("environment_preview", action="update", environment_id="env", name=env["name"])["ok"]
    env["permissions"]["update"] = False
    assert not site.invoke("environment_preview", **RENAME)["ok"]
    env["permissions"]["update"] = True
    plan = site.invoke("environment_preview", **RENAME)
    assert plan["ok"] and plan["current"]["name"] == "Example", plan
    env["securityGroupIds"].append("drift")
    assert not submit(site, plan, "environment_apply", operation_id="update")["ok"]
    env["securityGroupIds"].pop()

    def update(body):
        assert body == {"id": "env", "name": "Another"}
        env["name"] = "Another"
        return process(done=True)

    site.routes["updateCloudEnvironment"] = update
    final = submit(site, plan, "environment_apply", operation_id="update")
    assert final["readback_verified"], final
    assert site.calls[-1][0] == "getCloudEnvironment"


def test_delete_confirms_dependencies_and_absence_in_complete_inventory(installation):
    site = installation()
    ready(site)
    site.routes["listBucketObjects"]["keys"] = ["keep"]
    assert not site.invoke("environment_preview", **DELETE)["ok"]
    site.routes["listBucketObjects"]["keys"] = []
    plan = site.invoke("environment_preview", **DELETE)
    assert plan["confirmed_delete"] == "env" and "allow_data_loss" in plan["required_authority"]
    flags = {key: True for key in plan["required_authority"]}
    assert not submit(site, plan, "environment_apply", confirmed_delete="other", **flags)["ok"]

    def delete(body):
        assert body == {"id": "env"}
        site.routes["listCloudEnvironments"]["cloudEnvironments"] = []
        return process(done=True)

    site.routes["deleteCloudEnvironment"] = delete
    result = submit(site, plan, "environment_apply", confirmed_delete="env", **flags)
    assert result["readback_verified"] and result["status"] == "completed", result


def test_operation_done_mismatch_or_failed_is_not_success(installation):
    site = installation()
    ready(site)
    site.routes.update(updateCloudEnvironment=process(done=True))
    plan = site.invoke("environment_preview", **RENAME)
    initial = submit(site, plan, "environment_apply", operation_id="first")
    assert not initial["ok"] and initial["status"] == "inconclusive" and not initial["readback_verified"]
    assert OperationStore().get("first")["progress"]["lakehouse_operation_id"] == "operation"
    site.routes["getLakehouseOperation"] = process(done=True, error={"message": "untrusted provider text", "code": 10})
    result = site.invoke("platform_operation", operation_id="first")
    assert not result["ok"] and result["code"] == "platform_operation_failed"
    assert "untrusted provider text" not in json.dumps([result, OperationStore().get("first")])


@pytest.mark.parametrize(
    "failure",
    [TimeoutError(), DataLensApiError("hidden", http_status=500, response_received=True, dispatch_state="dispatched")],
)
def test_no_automatic_reissue_after_ambiguous_dispatch(installation, failure):
    site = installation()
    ready(site)
    plan = site.invoke("environment_preview", **RENAME)
    site.routes["updateCloudEnvironment"] = failure
    for op in ["one", "another"]:
        assert not submit(site, plan, "environment_apply", operation_id=op)["ok"]
    assert [k for k, _ in site.calls].count("updateCloudEnvironment") == 1
