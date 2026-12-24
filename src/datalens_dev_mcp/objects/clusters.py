"""Review and apply a single infrastructure action. Keep mutations out of inventory paths."""

from __future__ import annotations

from datalens_dev_mcp.api.errors import DataLensSafetyError
from datalens_dev_mcp.api.platform_sdk import spark_apps, spark_clusters, trino_clusters
from datalens_dev_mcp.api.private import check_portable
from datalens_dev_mcp.objects import catalogs, cluster_inventory, environments, platform_operations, spark_inventory
from datalens_dev_mcp.objects.access import effective
from datalens_dev_mcp.objects.cluster_settings import compile_change, view
from datalens_dev_mcp.objects.inventory import external_links, fingerprint, require_right
from datalens_dev_mcp.objects.navigation import invalid
from datalens_dev_mcp.objects.platform_access import (
    authorized,
    inventory,
    matches,
    permission,
    projected,
    require,
    unique_name,
)
from datalens_dev_mcp.objects.preview import check_scope, preview_result
from datalens_dev_mcp.operation_store import OperationStore

_METHODS = {
    "trino": {
        "create": "createTrinoCluster",
        "delete": "deleteTrinoCluster",
        "start": "startTrinoCluster",
        "stop": "stopTrinoCluster",
        "update": "updateTrinoCluster",
        "attach_catalog": "addTrinoClusterCatalog",
        "detach_catalog": "deleteTrinoClusterCatalog",
    },
    "spark": {
        "create": "createSparkCluster",
        "delete": "deleteSparkCluster",
        "start": "startSparkCluster",
        "stop": "stopSparkCluster",
        "update": "updateSparkCluster",
    },
    "airflow": {"create": "createAirflowCluster", "update": "updateAirflowCluster", "delete": "deleteAirflowCluster"},
}
_BUSY = {"STATUS_UNSPECIFIED", "STATUS_UNKNOWN", "DELETING", "CREATING", "UPDATING", "STARTING", "STOPPING"}


def _inventory(runtime, engine):
    if engine == "airflow":
        return cluster_inventory.visible_airflow(runtime)
    if engine == "spark":
        require(runtime, "listSparkClusters")
        return inventory(spark_clusters(runtime).list, "sparkClusters")
    require(runtime, "listTrinoClusters")
    return inventory(trino_clusters(runtime).list, "clusters")


def _active_spark(runtime, row):
    if runtime.config.installation == "enterprise":
        require(runtime, "listSparkJobs")
        items = inventory(lambda args: runtime.api.read("listSparkJobs", args), "jobs", {"clusterId": row["id"]})
    else:
        require(runtime, "listSparkApplications")
        items = inventory(spark_apps(runtime).list, "applications", {"clusterId": row["id"]})
    if any(not spark_inventory.belongs(runtime, task, row) for task in items.values()):
        raise invalid("Workload inventory belongs to another cluster")
    return sorted(k for k, item in items.items() if item["status"] not in {"DONE", "ERROR", "CANCELLED"})


def _resources(runtime, change, registry, env_id, needs, notes):
    resources = []
    if change["action"] not in {"create", "start", "update"}:
        return resources, None
    if "getCloudEnvironment" in registry.catalog()["operations"]:
        env = environments.get(runtime, env_id, ready=True)
        permission(env, "use")
        if change.get("environment_storage") and env.get("storage") is None:
            raise DataLensSafetyError("Airflow requires an enabled bucket in the selected environment")
    else:
        notes.append("Environment access and capacity require installation-specific verification")
        needs.add("resources_verified")
        env = None
    engine = change["engine"]
    ids = {change[k]["preset_id"] for k in ("driver", "executor", "workers") if k in change}
    if engine == "airflow":
        needs.update({"allow_code_execution", "resources_verified"})
        notes.append("Verify Airflow capacity, scheduled DAGs, dependencies and singleton status for this tenant")
    for identifier in sorted(ids):
        if "get" + engine.capitalize() + "ResourcePreset" not in registry.catalog()["operations"]:
            notes.append("Preset enumeration is unavailable. Check the exact ID and quota in the active installation")
            needs.add("resources_verified")
            break
        resources.append(cluster_inventory.preset(runtime, engine, env_id, identifier))
    return resources, env


def _dependencies(runtime, change, row, needs, notes):
    links = external_links(runtime, [row["id"]])
    action = change["action"]
    if action == "delete" and links["consumers"]:
        raise DataLensSafetyError("A cluster with dependent entries cannot be deleted")
    running = []
    if change["engine"] == "spark" and action != "start":
        running = _active_spark(runtime, row)
        if action == "delete" and running:
            raise DataLensSafetyError("A Spark workload may still be active. Review it separately before deletion")
        if running:
            notes.append("Running workloads may be interrupted by this action")
            needs.add("allow_disruption")
    elif change["engine"] in ("trino", "airflow") and action not in ("start", "attach_catalog"):
        notes.append("Check active queries or DAG runs in the engine before disruption. DataLens does not list them")
        needs.add("active_workloads_checked")
    return links, running


def _review(runtime, change):
    action = change["action"]
    engine = change["engine"]
    method = _METHODS[engine][action]
    registry = require(runtime, method, mutate=True)
    check_portable(change)
    needs = set()
    notes = ["Review the cloud tariff, quotas and the effect on related workloads before applying"]
    key = change.get("cluster_id")
    row = cluster_inventory.get(runtime, engine, key) if key else None
    collection = row["collectionId"] if row else change["collection_id"]
    env_id = row["cloudEnvironmentId"] if row else change["environment_id"]
    rights = effective(runtime, "entry" if key else "collection", key or collection)
    if key:
        required = "delete" if action == "delete" else "update"
        if "edit" in rights:
            required = "admin" if action == "delete" else "edit"
        require_right(rights, required)
        if row["status"] in _BUSY:
            raise DataLensSafetyError("This cluster already has an operation in progress or unknown state")
        if action == "start" and row["status"] != "STOPPED" or action == "stop" and row["status"] != "RUNNING":
            raise DataLensSafetyError("Current cluster state does not permit the selected power action")
    else:
        require_right(rights, "createSharedEntry")
    items = _inventory(runtime, engine) if action in {"create", "delete"} else {}
    if action == "create":
        if engine == "airflow" and items:
            raise DataLensSafetyError("Only one Airflow cluster is supported per DataLens tenant")
        unique_name({k: v for k, v in items.items() if v.get("collectionId") == collection}, change["name"])
    if action == "delete" and key not in items:
        raise DataLensSafetyError("Confirm the cluster in the independent inventory before deleting it")
    if action in {"create", "start", "update"}:
        needs.add("allow_cost")
    if action in {"delete", "stop", "detach_catalog"} or action == "update" and row["status"] == "RUNNING":
        needs.add("allow_disruption")
    if action == "delete":
        needs.add("allow_data_loss")
    if change.get("git_sync"):
        needs.add("allow_credential_use")
    if any(change.get(k) for k in ("pip_packages", "deb_packages")):
        needs.update({"allow_software_install", "allow_code_execution"})
    links, running = _dependencies(runtime, change, row, needs, notes) if row else ({}, [])
    body, expect = compile_change(runtime, change, row)
    registry.validate(method, body)
    presets, source = _resources(runtime, change, registry, env_id, needs, notes)
    refs = change.get("catalog_ids", [])
    if action == "attach_catalog":
        refs = [change["catalog_id"]]
    catalog_state = []
    if refs or "catalog_ids" in change:
        needs.add("allow_catalog_access")
        existing = catalogs.all_catalogs(runtime, env_id)
        for ref in refs:
            if ref not in existing:
                raise DataLensSafetyError("The requested catalog is unavailable in this cluster's environment")
            obj = existing[ref]
            permission(obj, "read")
            catalog_state.append([ref, obj.get("updatedAt"), obj.get("permissions")])
    if change.get("engine") == "spark" and action == "delete":
        used = [
            k
            for k, v in catalogs.all_catalogs(runtime, env_id).items()
            if (v.get("maintenanceSettings") or {}).get("maintenanceClusterId") == key
        ]
        if used:
            raise DataLensSafetyError("This cluster is referenced by catalog maintenance settings")
    delete = key if action == "delete" else change["catalog_id"] if action == "detach_catalog" else None
    # Bind credential rotation via the digest only. Never echo the compiled Git credential.
    visible = view(row) if row else None
    return (
        preview_result(
            runtime,
            change,
            evidence=[row, body, rights, presets, source, links, running, sorted(items), catalog_state],
            current=visible,
            cluster_status=row.get("status") if row else None,
            dependency_review=links,
            active_workloads=running,
            resource_presets=presets,
            cost_estimate=None,
            confirmed_delete=delete,
            required_authority=sorted(needs),
            warnings=notes,
        ),
        body,
        projected(expect),
        items,
    )


def preview(runtime, **change):
    return _review(runtime, change)[0]


def _send(runtime, engine, action, body):
    if engine == "airflow" or action == "update":
        return runtime.api.write(_METHODS[engine][action], body)
    api = trino_clusters(runtime) if engine == "trino" else spark_clusters(runtime)
    if action == "attach_catalog":
        return api.attach_catalog(body)
    if action == "detach_catalog":
        return api.detach_catalog(body)
    return {"create": api.create, "start": api.start, "stop": api.stop, "delete": api.delete}[action](body)


def apply(runtime, change, provider_scope, preview_digest, operation_id=None, **grants):
    scope = check_scope(runtime, provider_scope)
    review, body, expected, items = _review(runtime, change)
    authorized(review, preview_digest, grants)
    engine = change["engine"]
    action = change["action"]
    key = change.get("cluster_id")
    target = key or (
        "singleton" if engine == "airflow" else fingerprint([change["collection_id"], change["name"].casefold()])
    )
    with OperationStore().domain_claim(
        scope, operation_id, "cluster", change, targets=("cluster:" + engine + ":" + target,)
    ) as (record, prior):
        if prior:
            return prior
        reply = _send(runtime, engine, action, body)
        return platform_operations.accepted(
            runtime,
            record,
            reply,
            resource_type="cluster",
            engine=engine,
            action=action,
            resource_id=key,
            expected=expected,
            preserved=sorted(set(items) - {key}) if action == "delete" else [],
        )


def observe(runtime, info):
    engine = info["engine"]
    action = info["action"]
    key = platform_operations.target(info, "entryId", "clusterEntryId", "id")
    if action == "delete":
        rows = _inventory(runtime, engine)
        absent = key not in rows and set(info["preserved"]) <= set(rows)
        return ("completed" if absent else "inconclusive"), {"absence_confirmed": absent, "ready": False}
    if not key and action == "create":
        # Public entry IDs are distinct from managed cluster IDs in operation metadata.
        rows = _inventory(runtime, engine)
        ids = [
            k
            for k, v in rows.items()
            if fingerprint(v["name"]) == info["expected"]["name"]
            and (engine == "airflow" or fingerprint(v["collectionId"]) == info["expected"]["collectionId"])
        ]
        key = ids[0] if len(ids) == 1 else None
    if not key:
        return "inconclusive", {}
    actual = cluster_inventory.get(runtime, engine, key)
    state = actual["status"]
    ready = cluster_inventory.is_ready(actual)
    extra = {"resource_id": key, "resource_status": state, "health": actual["health"], "ready": ready}
    if state == "ERROR":
        return "failed", extra
    if state in _BUSY:
        return (
            "running" if state not in {"STATUS_UNSPECIFIED", "STATUS_UNKNOWN", "DELETING"} else "inconclusive"
        ), extra
    if not matches(view(actual), info["expected"]):
        return "inconclusive", extra
    if action == "stop":
        return ("completed" if state == "STOPPED" else "inconclusive"), extra
    if action in ("create", "start") and state != "RUNNING":
        return "inconclusive", extra
    if state == "RUNNING" and not ready:
        return ("failed" if actual["health"] == "DEAD" else "inconclusive"), extra
    return "completed", extra
