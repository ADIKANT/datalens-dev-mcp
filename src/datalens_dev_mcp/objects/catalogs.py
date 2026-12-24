"""Addressed data catalog search and creation of REST catalogs within a single environment."""

from __future__ import annotations

from datalens_dev_mcp.api.errors import DataLensSafetyError, InputContractError
from datalens_dev_mcp.api.platform_sdk import catalogs
from datalens_dev_mcp.api.private import check_portable
from datalens_dev_mcp.objects import cluster_inventory, environments, platform_operations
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


def _scope(runtime, row, environment):
    check_tenant(runtime, row)
    if environment and row["cloudEnvironmentId"] != environment:
        raise invalid("The catalog belongs to another cloud environment")


def _discovery_row(row):
    # Search is for finding assets and their place in the catalog. SQL, access rules
    # and opaque ingestion payloads may contain private source configuration.
    kind = row.get("detailedObject")
    result = {"childrenCount": row["childrenCount"]}
    if not kind:
        return result
    result["detailedObject"] = kind
    details = row[kind]
    result[kind] = {
        key: value
        for key, value in details.items()
        if key
        in {
            "id",
            "name",
            "urn",
            "type",
            "service",
            "domain",
            "tags",
            "termins",
            "parent",
            "path",
            "datacatalogId",
            "glossaryId",
            "classificationId",
            "parentDomainId",
            "parentTermId",
            "majorVersion",
            "minorVersion",
            "createdAt",
            "updatedAt",
            "lastIngestionAt",
            "isPublished",
            "language",
            "subTypes",
            "assetTypeSpecificInfo",
        }
    }
    return result


def read(runtime, action, **data):
    args = page_options(data)
    if action == "search":
        require(runtime, "searchObjects")
        if not data["query"].strip():
            raise InputContractError("Expected a term to search for")
        args["query"] = data["query"]
        if "object_type" in data:
            args["objectType"] = data["object_type"]
        response = runtime.api.read("searchObjects", args)
        result = page(response, "results", args)
        result["items"] = [_discovery_row(row) for row in result["items"]]
        result["search_id"] = response["searchId"]
        result["metadata_only"] = True
    else:
        require(runtime, "listCatalogs")
        result = page(catalogs(runtime).list(args), "restCatalogs", args)
        for row in result["items"]:
            _scope(runtime, row, data.get("environment_id"))
    check_portable(result["items"])
    return result


def all_catalogs(runtime, environment):
    require(runtime, "listCatalogs")
    result = inventory(
        catalogs(runtime).list, "restCatalogs", {"cloudEnvironmentId": environment, "includePermissions": True}
    )
    for row in result.values():
        _scope(runtime, row, environment)
    return result


def _review(runtime, change):
    registry = require(runtime, "createRestCatalog", mutate=True)
    check_portable(change)
    env = change["environment_id"]
    body = {
        "cloudEnvironmentId": env,
        "name": change["name"],
        "bucketSettings": {
            "alias": change["bucket_alias"],
            "storageClass": change["storage_class"],
            "maxSize": str(change["max_bytes"]),
        },
    }
    if "bucket_description" in change:
        body["bucketSettings"]["description"] = change["bucket_description"]
    for k, w in (
        ("labels", "labels"),
        ("description", "description"),
        ("maintenance_enabled", "maintenanceEnabled"),
        ("maintenance_cluster_id", "maintenanceClusterId"),
    ):
        if k in change:
            body[w] = change[k]
    registry.validate("createRestCatalog", body)
    source = None
    if "getCloudEnvironment" in registry.catalog()["operations"]:
        source = environments.get(runtime, env, ready=True)
        permission(source, "createCatalog")
    existing = all_catalogs(runtime, env)
    unique_name(existing, body["name"])
    if any(c["bucket"]["settings"]["alias"] == change["bucket_alias"] for c in existing.values()):
        raise DataLensSafetyError("Review the existing bucket alias before provisioning storage")
    maintenance = None
    if "maintenanceClusterId" in body:
        if body.get("maintenanceEnabled") is False:
            raise InputContractError("Remove the maintenance cluster when disabling maintenance")
        maintenance = cluster_inventory.get(runtime, "spark", body["maintenanceClusterId"])
        if maintenance["cloudEnvironmentId"] != env or not cluster_inventory.is_ready(maintenance):
            raise DataLensSafetyError("Table maintenance needs a ready Spark cluster in the selected environment")
    return preview_result(
        runtime,
        change,
        evidence=[body, source, sorted(existing), maintenance],
        environment_verified=source is not None,
        permission_verified=bool(source and permission(source, "createCatalog")),
        cost_estimate=None,
        required_authority=["allow_cost"],
        maintenance_cluster_id=body.get("maintenanceClusterId"),
        billing_review="Check bucket class, size, access, automatic maintenance, Spark compute and quotas before applying",
    ), body


def preview(runtime, **change):
    return _review(runtime, change)[0]


def apply(runtime, change, provider_scope, preview_digest, operation_id=None, **grants):
    scope = check_scope(runtime, provider_scope)
    plan, body = _review(runtime, change)
    authorized(plan, preview_digest, grants)
    env = body["cloudEnvironmentId"]
    expected = projected(body)
    key = fingerprint([env, body["name"]])
    with OperationStore().domain_claim(scope, operation_id, "rest_catalog", change, targets=("catalog:" + key,)) as (
        record,
        prior,
    ):
        if prior:
            return prior
        reply = catalogs(runtime).create(body)
        return platform_operations.accepted(
            runtime,
            record,
            reply,
            resource_type="rest_catalog",
            environment_id=env,
            resource_id=None,
            action="create",
            expected=expected,
        )


def observe(runtime, info):
    key = platform_operations.target(info, "restCatalogId", "catalogId", "id", "resourceId")
    rows = all_catalogs(runtime, info["environment_id"])
    matched = []
    for row in rows.values():
        if key and row["id"] != key:
            continue
        view = {**row, **(row.get("maintenanceSettings") or {}), "bucketSettings": row["bucket"]["settings"]}
        if matches(view, info["expected"]):
            matched.append(row["id"])
    if len(matched) != 1:
        return "inconclusive", {}
    return "completed", {"resource_id": matched[0], "visible_in_inventory": True}
