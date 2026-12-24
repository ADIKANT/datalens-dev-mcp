"""Explicitly requested Spark applications and jobs. No silent switch between families."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from datalens_dev_mcp.api.errors import DataLensSafetyError, InputContractError
from datalens_dev_mcp.api.platform_sdk import spark_apps
from datalens_dev_mcp.api.private import check_portable
from datalens_dev_mcp.objects import catalogs, cluster_inventory, platform_operations, spark_inventory
from datalens_dev_mcp.objects.access import effective
from datalens_dev_mcp.objects.inventory import fingerprint
from datalens_dev_mcp.objects.platform_access import authorized, matches, permission, projected, require
from datalens_dev_mcp.objects.preview import check_scope, preview_result
from datalens_dev_mcp.operation_store import OperationStore

_FIELDS = {
    "main_class": "mainClass",
    "main_python_file_uri": "mainPythonFileUri",
    "main_jar_file_uri": "mainJarFileUri",
    "python_file_uris": "pythonFileUris",
    "jar_file_uris": "jarFileUris",
    "file_uris": "fileUris",
    "archive_uris": "archiveUris",
    "properties": "properties",
    "args": "args",
    "packages": "packages",
    "exclude_packages": "excludePackages",
    "repositories": "repositories",
}
_SECRET = re.compile(
    r"(?i)(?:secret|token|authorization|password|passwd|access[._-]?key|private[._-]?key|api[._-]?key|credential|://[^/\s]+@)"
)


def _spec(change, job):
    check_portable(change)
    prop = change.get("properties", {})
    if any(_SECRET.search(v) for v in (*change.get("args", []), *prop.keys(), *prop.values())):
        raise DataLensSafetyError("Move Spark credentials out of arguments and properties")
    spec = {"submit_jar": "spark", "submit_python": "pyspark", "connect": "sparkConnect"}[change["action"]] + (
        "Job" if job else "Application"
    )
    params = {wire: change[key] for key, wire in _FIELDS.items() if key in change}
    for key, values in params.items():
        if key.endswith(("Uri", "Uris")) or key == "repositories":
            for value in [values] if isinstance(values, str) else values:
                parsed = urlsplit(value)
                schemes = {"https"} if key == "repositories" else {"https", "s3a", "s3", "hdfs"}
                if (
                    parsed.scheme not in schemes
                    or not parsed.hostname
                    or parsed.username is not None
                    or parsed.password is not None
                    or parsed.query
                    or ".." in parsed.path.split("/")
                    or re.search(r"[\s\\]", value)
                ):
                    raise InputContractError("Use scoped Spark resource URIs without credentials or signed queries")
    return spec, params


def _review(runtime, change):
    job = spark_inventory.enterprise(runtime)
    cancel = change["action"] == "cancel"
    method = ("cancel" if cancel else "create") + ("SparkJob" if job else "SparkApplication")
    registry = require(runtime, method, mutate=True)
    kind = "job_id" if job else "application_id"
    if cancel and kind not in change:
        raise InputContractError("Use a workload ID belonging to the active edition")
    cluster_id = change["cluster_id"]
    cluster = cluster_inventory.get(runtime, "spark", cluster_id)
    access = effective(runtime, "entry", cluster_id)
    if cancel and not any(access.get(k) is True for k in ("edit", "update", "admin")):
        raise DataLensSafetyError("Permission to manage this Spark cluster is required")
    if not cancel and (
        access.get("execute") is False or not any(access.get(k) is True for k in ("execute", "update", "edit", "admin"))
    ):
        raise DataLensSafetyError("Spark execution permission is required")
    body = {"clusterId": cluster_id}
    snapshot = None
    expected = {}
    evidence = []
    if cancel:
        task = change[kind]
        snapshot = spark_inventory.public(spark_inventory.get(runtime, cluster_id, task, cluster=cluster))
        if snapshot["status"] not in {"PENDING", "PROVISIONING", "RUNNING"}:
            raise DataLensSafetyError("This workload is not eligible for cancellation")
        body["jobId" if job else "applicationId"] = task
        required = ["allow_disruption"]
        selected = []
    else:
        if not cluster_inventory.is_ready(cluster):
            raise DataLensSafetyError("Select a running, healthy Spark cluster")
        spec, params = _spec(change, job)
        body[spec] = params
        if "name" in change:
            body["name"] = change["name"]
        expected = projected(params)
        required = ["allow_cost", "allow_code_execution"]
        if any(
            k in change
            for k in (
                "repositories",
                "main_jar_file_uri",
                "main_python_file_uri",
                "file_uris",
                "jar_file_uris",
                "archive_uris",
                "python_file_uris",
                "packages",
            )
        ):
            required.append("allow_external")
        selected = change.get("catalog_ids", [c["catalogId"] for c in cluster.get("catalogs", [])])
        if selected:
            required.append("allow_catalog_access")
            existing = catalogs.all_catalogs(runtime, cluster["cloudEnvironmentId"])
            for identifier in selected:
                if identifier not in existing:
                    raise DataLensSafetyError("Select catalogs available to the current Spark environment")
                row = existing[identifier]
                permission(row, "read")
                evidence.append([identifier, row.get("updatedAt"), row.get("permissions")])
        if "catalog_ids" in change:
            body["catalogs"] = [{"catalogId": s} for s in selected]
    registry.validate(method, body)
    return (
        preview_result(
            runtime,
            change,
            evidence=[method, cluster, access, body, snapshot, evidence],
            engine="spark",
            contract="job" if job else "application",
            current=snapshot,
            required_authority=required,
            cost_estimate=None,
            resource_pools=cluster["config"]["resourcePools"],
            catalog_ids=selected,
            warnings=[
                "Review dependencies, compute cost, data access and any external reads or writes before execution"
            ]
            if not cancel
            else [],
        ),
        body,
        expected,
    )


def preview(runtime, **change):
    return _review(runtime, change)[0]


def apply(runtime, change, provider_scope, preview_digest, operation_id=None, **grants):
    scope = check_scope(runtime, provider_scope)
    plan, body, expected = _review(runtime, change)
    authorized(plan, preview_digest, grants)
    cluster = change["cluster_id"]
    cancel = change["action"] == "cancel"
    workload = change.get("job_id", change.get("application_id"))
    job = spark_inventory.enterprise(runtime)
    target = "spark:" + cluster + ":" + (workload or fingerprint(body))
    with OperationStore().domain_claim(scope, operation_id, "spark_workload", change, targets=(target,)) as (
        record,
        prior,
    ):
        if prior:
            return prior
        if job:
            reply = runtime.api.write("cancelSparkJob" if cancel else "createSparkJob", body)
        else:
            client = spark_apps(runtime)
            reply = client.cancel(body) if cancel else client.create(body)
        return platform_operations.accepted(
            runtime,
            record,
            reply,
            resource_type="spark_workload",
            action=change["action"],
            cluster_id=cluster,
            resource_id=workload,
            cancellation_verified=False,
            expected=expected,
            name_digest=fingerprint(change["name"]) if "name" in change else None,
            catalog_digest=fingerprint(plan["catalog_ids"]) if "catalog_ids" in change else None,
        )


def observe(runtime, info):
    job = spark_inventory.enterprise(runtime)
    key = platform_operations.target(info, "jobId" if job else "applicationId", "id", "resourceId")
    if not key or any(
        x.get("clusterId") and x["clusterId"] != info["cluster_id"] for x in (info["response"], info["metadata"])
    ):
        return "inconclusive", {}
    item = spark_inventory.get(runtime, info["cluster_id"], key)
    status = item["status"]
    result = {
        "resource_id": key,
        "resource_status": status,
        "workload_complete": status in {"DONE", "ERROR", "CANCELLED"},
    }
    if info["action"] == "cancel":
        result["cancellation_verified"] = status == "CANCELLED"
        if status == "CANCELLED":
            return "completed", result
        return ("failed" if result["workload_complete"] else "running"), result
    if status in ("CANCELLED", "ERROR"):
        return "failed", result
    spec = {"submit_jar": "spark", "submit_python": "pyspark", "connect": "sparkConnect"}[info["action"]] + (
        "Job" if job else "Application"
    )
    if (
        item.get("jobSpec" if job else "applicationSpec") != spec
        or not matches(item.get(spec, {}), info["expected"])
        or info["name_digest"]
        and fingerprint(item["name"]) != info["name_digest"]
        or info["catalog_digest"]
        and fingerprint([k["catalogId"] for k in item["catalogs"]]) != info["catalog_digest"]
    ):
        return "inconclusive", result
    if status in ("RUNNING", "DONE"):
        return "completed", result
    return ("running" if status in ("PROVISIONING", "PENDING") else "inconclusive"), result
