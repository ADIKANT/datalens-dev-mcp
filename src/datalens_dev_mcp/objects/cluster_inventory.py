"""Keep a DataLens entry ID distinct from the managed cluster's own identifier."""

from datalens_dev_mcp.api.errors import DataLensSafetyError, InputContractError
from datalens_dev_mcp.api.platform_sdk import spark_clusters, trino_clusters
from datalens_dev_mcp.api.private import check_portable
from datalens_dev_mcp.objects.navigation import invalid
from datalens_dev_mcp.objects.platform_access import inventory, page, page_options, require

_SDK = {"trino": trino_clusters, "spark": spark_clusters}
_GET = {"trino": "getTrinoCluster", "spark": "getSparkCluster", "airflow": "getAirflowCluster"}
_LIST = {"trino": ("listTrinoClusters", "clusters"), "spark": ("listSparkClusters", "sparkClusters")}


def visible_airflow(runtime):
    # The Public API has no listAirflowClusters. Use the actual visible compute entries.
    require(runtime, "getEntries")
    entries = inventory(
        lambda args: runtime.api.read("getEntries", args),
        "entries",
        {"includeData": False, "scope": "compute"},
        identifier="entryId",
    )
    if any(e["scope"] != "compute" for e in entries.values()):
        raise invalid("Expected a scoped compute inventory")
    return {k: {**v, "id": k} for k, v in entries.items() if "airflow" in v["type"].casefold()}


def is_ready(row):
    return row["status"] == "RUNNING" and row["health"] == "ALIVE"


def get(runtime, engine, cluster_id):
    require(runtime, _GET[engine])
    body = {"id": cluster_id}
    row = runtime.api.read("getAirflowCluster", body) if engine == "airflow" else _SDK[engine](runtime).get(body)
    if row["id"] != cluster_id:
        raise invalid("Cluster entry ID differs from the selected DataLens ID")
    check_portable(row)
    return row


def preset(runtime, engine, environment_id, preset_id):
    require(runtime, "getTrinoResourcePreset" if engine == "trino" else "getSparkResourcePreset")
    item = _SDK[engine](runtime).get_resource_preset(
        {"cloudEnvironmentId": environment_id, "resourcePresetId": preset_id}
    )
    if item["id"] != preset_id:
        raise invalid("Resource preset identity mismatch")
    return item


def read(runtime, action, engine, **data):
    if action == "get":
        row = get(runtime, engine, data["cluster_id"])
        return {"ok": True, "cluster": row, "ready": is_ready(row)}
    if action == "preset":
        return {"ok": True, "preset": preset(runtime, engine, **data)}
    args = page_options(data)
    if action == "presets":
        require(runtime, "listTrinoResourcePresets" if engine == "trino" else "listSparkResourcePresets")
        return page(_SDK[engine](runtime).list_resource_presets(args), "resourcePresets", args)
    name, key = _LIST[engine]
    require(runtime, name)
    if "catalog_id" in data:
        if engine != "trino":
            raise InputContractError("Catalog list filters are supported by Trino")
        args["catalogId"] = data["catalog_id"]
    result = page(_SDK[engine](runtime).list(args), key, args)
    for row in result["items"]:
        if "collectionId" in args and row["collectionId"] != args["collectionId"]:
            raise DataLensSafetyError("A cluster outside the requested collection was returned")
        if "catalogId" in args and not any(
            item.get("catalogId") == args["catalogId"] for item in row["config"]["catalogsConfig"]
        ):
            raise invalid("A cluster is not linked to the selected REST catalog")
    check_portable(result["items"])
    return result
