"""Cloud environment reads, impact assessment and exact partial changes."""

from __future__ import annotations

from datalens_dev_mcp.api.errors import DataLensSafetyError, InputContractError
from datalens_dev_mcp.api.platform_sdk import environments
from datalens_dev_mcp.api.private import check_portable
from datalens_dev_mcp.objects import platform_operations
from datalens_dev_mcp.objects.inventory import fingerprint
from datalens_dev_mcp.objects.navigation import invalid
from datalens_dev_mcp.objects.platform_access import (
    authorized,
    check_tenant,
    inventory,
    matches,
    page,
    page_options,
    permission,
    projected,
    require,
    unique_name,
)
from datalens_dev_mcp.objects.preview import check_scope, preview_result
from datalens_dev_mcp.operation_store import OperationStore

_ACTIONS = {"create": "createCloudEnvironment", "update": "updateCloudEnvironment", "delete": "deleteCloudEnvironment"}


def get(runtime, environment_id, *, permissions=True, ready=False):
    require(runtime, "getCloudEnvironment")
    row = environments(runtime).get({"id": environment_id, "includePermissions": permissions})
    check_tenant(runtime, row)
    if row["id"] != environment_id:
        raise invalid("Cloud environment identity mismatch")
    if ready and row["status"] != "READY":
        raise DataLensSafetyError("This operation requires a ready cloud environment")
    check_portable(row)
    return row


def read(runtime, action, **data):
    if action == "get":
        return {
            "ok": True,
            "environment": get(runtime, data["environment_id"], permissions=data.get("include_permissions", False)),
        }
    require(runtime, "listCloudEnvironments")
    args = page_options(data)
    result = page(environments(runtime).list(args), "cloudEnvironments", args)
    for row in result["items"]:
        check_tenant(runtime, row)
    check_portable(result["items"])
    return result


def _all(runtime):
    require(runtime, "listCloudEnvironments")
    items = inventory(environments(runtime).list, "cloudEnvironments")
    for row in items.values():
        check_tenant(runtime, row)
    return items


def _dependencies(runtime, env):
    from datalens_dev_mcp.api.platform_sdk import catalogs, spark_clusters, storage, trino_clusters
    from datalens_dev_mcp.objects import cluster_inventory

    identifier = env["id"]
    for method in ("listCatalogs", "listTrinoClusters", "listSparkClusters", "listDataTransfers"):
        require(runtime, method)
    groups = {
        "catalogs": inventory(catalogs(runtime).list, "restCatalogs", {"cloudEnvironmentId": identifier}),
        "airflow": {
            k: cluster_inventory.get(runtime, "airflow", k) for k in cluster_inventory.visible_airflow(runtime)
        },
        "trino": inventory(trino_clusters(runtime).list, "clusters"),
        "spark": inventory(spark_clusters(runtime).list, "sparkClusters"),
        "transfers": inventory(
            lambda args: runtime.api.read("listDataTransfers", args), "transfers", {"pageSize": "100"}
        ),
    }
    linked = {
        kind: sorted(key for key, row in items.items() if row["cloudEnvironmentId"] == identifier)
        for kind, items in groups.items()
    }
    if env.get("storage") is not None:
        bucket = storage(runtime).list({"cloudEnvironmentId": identifier, "pageSize": 1})
        linked["bucket_nonempty"] = bool(bucket["keys"] or bucket["nextPageToken"])
    return linked


def _review(runtime, change):
    action = change["action"]
    method = _ACTIONS[action]
    registry = require(runtime, method, mutate=True)
    check_portable(change)
    key = change.get("environment_id")
    items = _all(runtime)
    env = None
    rights = False
    required = []
    dependencies = {}
    warnings = []
    body = {
        wire: change[k]
        for k, wire in (
            ("name", "name"),
            ("description", "description"),
            ("cloud_id", "cloudId"),
            ("subnet_id", "subnetId"),
            ("security_group_ids", "securityGroupIds"),
        )
        if k in change
    }
    if "storage_max_bytes" in change:
        body["storage"] = {"maxSize": str(change["storage_max_bytes"])}
        required.append("allow_cost")
        if not change["storage_max_bytes"]:
            warnings.append("Zero removes the storage size limit")
    if "name" in change:
        unique_name(items, change["name"], exclude=key)
    if action == "create":
        required.append("allow_cost")
        warnings.append(
            "Verify cloud IAM, billing account, quotas, subnet, route and network controls outside the DataLens API"
        )
    else:
        env = get(runtime, key)
        if key not in items or any(
            items[key].get(k) != env.get(k) for k in ("name", "status", "cloudId", "subnetId", "updatedAt")
        ):
            raise DataLensSafetyError("Environment changed or is hidden in the current inventory")
        rights = permission(env, action)
        if env["status"] in ("CREATING", "DELETING", "STATUS_UNSPECIFIED"):
            raise DataLensSafetyError("The environment is not in a stable state")
        if action == "delete" or "securityGroupIds" in body or "storage" in body:
            dependencies = _dependencies(runtime, env)
            warnings.append(
                "Only visible compute entries can be checked for Airflow. Review hidden resources and active usage separately"
            )
        if action == "delete":
            if any(dependencies.values()):
                raise DataLensSafetyError("A linked resource or stored object prevents environment deletion")
            required.extend(["allow_disruption", "allow_data_loss"])
        else:
            if "storage" in body and env.get("storage") is None:
                raise DataLensSafetyError("An environment without storage cannot acquire it through this update")
            if not body or all(env.get(k) == v for k, v in body.items()):
                raise InputContractError("No environment changes were provided")
            if "securityGroupIds" in body:
                required.append("allow_disruption")
            if "storage" in body:
                new = int(body["storage"]["maxSize"])
                old = int(env["storage"]["maxSize"])
                if new and (not old or new < old):
                    warnings.append("Check actual usage against the reduced storage allowance")
                    required.append("allow_disruption")
        body["id"] = key
    registry.validate(method, body)
    return (
        preview_result(
            runtime,
            change,
            evidence=[body, env, sorted(items), dependencies],
            current=env,
            dependencies=dependencies,
            permission_verified=rights,
            cost_estimate=None,
            warnings=warnings,
            required_authority=sorted(set(required)),
            confirmed_delete=key if action == "delete" else None,
        ),
        body,
        items,
    )


def preview(runtime, **change):
    return _review(runtime, change)[0]


def apply(runtime, change, provider_scope, preview_digest, operation_id=None, **grants):
    scope = check_scope(runtime, provider_scope)
    plan, body, items = _review(runtime, change)
    authorized(plan, preview_digest, grants)
    key = body.get("id")
    sdk = environments(runtime)
    action = change["action"]
    send = {"create": sdk.create, "update": sdk.update, "delete": sdk.delete}[action]
    identity = key or fingerprint(body["name"].casefold())
    expected = {k: v for k, v in body.items() if k != "id"}
    if action == "update":
        expected = {
            **{
                k: plan["current"].get(k)
                for k in ("cloudId", "subnetId", "securityGroupIds", "name", "storage", "description")
                if k in plan["current"]
            },
            **expected,
        }
    with OperationStore().domain_claim(
        scope, operation_id, "cloud_environment", change, targets=("environment:" + identity,)
    ) as (record, prior):
        if prior:
            return prior
        return platform_operations.accepted(
            runtime,
            record,
            send(body),
            resource_type="environment",
            resource_id=key,
            action=action,
            expected=projected(expected),
            preserved=sorted(set(items) - {key}) if action == "delete" else [],
        )


def observe(runtime, info):
    key = platform_operations.target(info, "cloudEnvironmentId", "environmentId", "id", "resourceId")
    if info["action"] == "delete":
        items = _all(runtime)
        ok = key not in items and set(info["preserved"]) <= set(items)
        return ("completed" if ok else "inconclusive"), {"absence_confirmed": ok}
    if not key and info["action"] == "create":
        candidates = [r["id"] for r in _all(runtime).values() if matches(r, info["expected"])]
        key = candidates[0] if len(candidates) == 1 else None
    if not key:
        return "inconclusive", {}
    actual = get(runtime, key)
    state = actual["status"]
    evidence = {"resource_id": key, "resource_status": state}
    if state == "CREATING":
        return "running", evidence
    if state in {"ERROR", "BROKEN"}:
        return "failed", evidence
    return ("completed" if state == "READY" and matches(actual, info["expected"]) else "inconclusive"), evidence
