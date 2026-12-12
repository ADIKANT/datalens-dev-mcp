"""Cloud Spark applications and Enterprise Spark jobs have distinct identifiers and filters."""

from datalens_dev_mcp.api.errors import InputContractError
from datalens_dev_mcp.api.platform_sdk import spark_apps
from datalens_dev_mcp.api.private import check_portable
from datalens_dev_mcp.objects import cluster_inventory
from datalens_dev_mcp.objects.navigation import invalid
from datalens_dev_mcp.objects.platform_access import page, page_options, require
from datalens_dev_mcp.objects.platform_logs import safe_log


def enterprise(runtime):
    return runtime.config.installation == "enterprise"


def belongs(runtime, row, cluster):
    actual = row.get("clusterId")
    return bool(actual) and (actual == cluster["id"] or enterprise(runtime) and actual == cluster["clusterId"])


def public(row):
    result = {
        key: value
        for key, value in row.items()
        if key
        in {
            "id",
            "name",
            "clusterId",
            "status",
            "applicationSpec",
            "jobSpec",
            "createdAt",
            "startedAt",
            "finishedAt",
            "catalogs",
            "createdBy",
        }
    }
    check_portable(result)
    return result


def get(runtime, cluster_id, identifier, *, cluster=None):
    job = enterprise(runtime)
    require(runtime, "getSparkJob" if job else "getSparkApplication")
    cluster = cluster or cluster_inventory.get(runtime, "spark", cluster_id)
    row = (
        runtime.api.read("getSparkJob", {"clusterId": cluster_id, "jobId": identifier})
        if job
        else spark_apps(runtime).get({"clusterId": cluster_id, "applicationId": identifier})
    )
    if row["id"] != identifier or not belongs(runtime, row, cluster):
        raise invalid("Spark workload does not match its cluster or requested ID")
    return row


def read(runtime, action, cluster_id, **data):
    job = enterprise(runtime)
    if (
        job
        and ("application_id" in data or "filters" in data)
        or not job
        and ("job_id" in data or "job_filter" in data)
    ):
        raise InputContractError("Use Cloud application IDs and filters, or an Enterprise job ID and scalar job filter")
    key = "job_id" if job else "application_id"
    body = {**page_options(data), "clusterId": cluster_id}
    if action == "list":
        require(runtime, "listSparkJobs" if job else "listSparkApplications")
        cluster = cluster_inventory.get(runtime, "spark", cluster_id)
        if "job_filter" in data:
            body["filter"] = data["job_filter"]
        result = page(
            runtime.api.read("listSparkJobs", body) if job else spark_apps(runtime).list(body),
            "jobs" if job else "applications",
            body,
        )
        if any(not belongs(runtime, r, cluster) for r in result["items"]):
            raise invalid("Spark workload belongs to an unexpected cluster")
        result["items"] = [public(r) for r in result["items"]]
        return result
    if key not in data:
        raise InputContractError("Specify the exact Spark workload ID")
    if action == "logs":
        require(runtime, "listSparkJobLog" if job else "listSparkApplicationLog")
    row = get(runtime, cluster_id, data[key])
    if action == "get":
        return {"ok": True, "workload": public(row)}
    body["jobId" if job else "applicationId"] = data[key]
    if "page_size" not in data:
        body["pageSize"] = 16384
    result = runtime.api.read("listSparkJobLog", body) if job else spark_apps(runtime).list_log(body)
    token = result.get("nextPageToken") or None
    if token and token == body.get("pageToken") or len(result["content"].encode()) > 65536:
        raise invalid("Log page exceeded its bound or repeated the page token")
    return {
        "ok": True,
        "content": safe_log(result["content"]),
        "next_page_token": token,
        "complete": token is None,
        "status": row["status"],
    }
