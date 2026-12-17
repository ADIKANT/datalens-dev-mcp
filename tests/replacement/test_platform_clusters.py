"""Compute lifecycle checks use DataLens entry IDs, exact masks and independent readback."""

import json
from copy import deepcopy

import pytest
from private_files import permissions
from test_access_bindings import rights, submit
from test_platform_catalogs import catalog
from test_platform_environments import process, ready
from test_platform_reads import cluster

from datalens_dev_mcp.operation_store import OperationStore

BASE = {"action": "create", "collection_id": "collection", "environment_id": "env", "name": "sample"}
WORKERS = {"preset_id": "small", "min_count": 0, "max_count": 4}
DRIVER = {"preset_id": "small", "size": 1}
EXECUTOR = {"preset_id": "medium", "min_size": 0, "initial_size": 2, "max_size": 4}
CREATE = {
    "trino": {**BASE, "engine": "trino", "workers": WORKERS, "version": "451"},
    "spark": {**BASE, "engine": "spark", "driver": DRIVER, "executor": EXECUTOR, "version": "3.5"},
    "airflow": {**BASE, "engine": "airflow", "environment_storage": True},
}


def as_response(data):
    result = deepcopy(data)
    for item in (result.get("driver"), result.get("executor"), result.get("workerConfig")):
        if item:
            policy = item["scalePolicy"]
            if "scaleType" not in policy:
                policy["scaleType"] = next(iter(policy))
    return result


def engines(site, engine="spark", existing=True):
    cloud = site.config.installation == "yacloud"
    if cloud:
        ready(site)
    key = engine
    rights(
        site,
        collections={"collection": {"view": True, "limitedView": False, "createSharedEntry": True}},
        entries={key: {"update": True, "view": True, "delete": True, "limitedView": False}},
    )
    site.routes["getEntriesRelations"] = {"relations": []}
    item = cluster(site, engine)
    item["description"] = ""
    item["labels"] = {"team": "existing"}
    if engine == "trino":
        item["config"]["catalogsConfig"] = []
    if engine == "spark" and cloud:
        item["catalogs"] = []
    if engine == "airflow":
        item["cloudEnvironmentStorage"] = {}
        item["config"]["dependencies"] = {"pipPackages": [], "debPackages": []}
    target = engine.capitalize() + "Cluster"
    entries = [] if not existing else [item]
    if engine != "airflow":
        site.routes["list" + target + "s"] = {
            "clusters" if engine == "trino" else "sparkClusters": entries,
            "nextPageToken": "",
        }

    def compute(body):
        assert body["scope"] == "compute" and not body.get("includeData")
        return {
            "entries": [
                {"entryId": r["id"], "scope": "compute", "type": engine, "name": r["name"], "isLocked": True}
                for r in entries
            ]
        }

    site.routes.update(
        getEntries=compute,
        listSparkApplications={"applications": [], "nextPageToken": ""},
        listSparkJobs={"jobs": [], "nextPageToken": ""},
        listCatalogs={"restCatalogs": [catalog(site)], "nextPageToken": ""},
    )
    site.routes["get" + engine.capitalize() + "ResourcePreset"] = lambda p: {
        "cores": "4",
        "memory": "17179869184",
        "id": p["resourcePresetId"],
    }

    def create(body):
        assert body["cloudEnvironmentId"] == "env" and body["collectionId"] == "collection"
        item.update(name=body["name"], labels=body.get("labels", {}))
        if engine == "trino":
            item["config"].update(
                as_response(
                    {
                        k: body[k]
                        for k in ("workerConfig", "trinoVersion", "catalogsConfig", "logging", "retryPolicy")
                        if k in body
                    }
                )
            )
        if engine == "spark":
            item["config"].update(deepcopy(body["config"]))
            item["config"]["resourcePools"] = as_response(item["config"]["resourcePools"])
        entries.append(item)
        return process(done=True, metadata={"entryId": key, "clusterId": "managed-" + engine})

    def change(body):
        assert body.get("id", body.get("clusterId")) == key
        if "id" in body:
            for k, v in body.items():
                if k in ("labels", "catalogs"):
                    item[k] = v
                elif k == "gitSync":
                    item[k] = {k2: v2 for k2, v2 in v.items() if k2 in ("repo", "branch", "subPath")}
                    item.pop("cloudEnvironmentStorage", None)
                elif k == "dependencies":
                    item["config"]["dependencies"].update(v)
                elif k == "resourcePools":
                    item["config"][k] = as_response(v)
                elif k not in ("id", "updateMask"):
                    item["config"].update(as_response({k: v}))
        return process(done=True)

    def delete(body):
        assert body == {"id": key}
        entries.clear()
        return process(done=True)

    def toggle(body, state):
        assert body == {"clusterId": key}
        item.update(status=state)
        return process(done=True)

    def bind(body):
        assert body["clusterId"] == key
        if "catalog" in body:
            item["config"]["catalogsConfig"].append(body["catalog"])
        else:
            item["config"]["catalogsConfig"].remove({"catalogId": body["catalogId"]})
        return process(done=True)

    site.routes.update(
        {
            "create" + target: create,
            "delete" + target: delete,
            "update" + target: change,
            "start" + target: lambda body: toggle(body, "RUNNING"),
            "stop" + target: lambda body: toggle(body, "STOPPED"),
            "addTrinoClusterCatalog": bind,
            "deleteTrinoClusterCatalog": bind,
        }
    )
    return item, entries


def approved(site, plan, op):
    assert plan["ok"], plan
    flags = {k: True for k in plan["required_authority"]}
    if plan.get("confirmed_delete"):
        flags["confirmed_delete"] = plan["confirmed_delete"]
    return submit(site, plan, "cluster_apply", **flags, operation_id=op)


@pytest.mark.parametrize(
    "edition,engine",
    [
        ("yacloud", "trino"),
        ("yacloud", "spark"),
        ("yacloud", "airflow"),
        ("enterprise", "trino"),
        ("enterprise", "spark"),
    ],
)
def test_creation_lifecycle_and_safe_deletion(installation, engine, edition):
    site = installation(edition)
    item, rows = engines(site, engine, False)
    plan = site.invoke("cluster_preview", **CREATE[engine])
    assert plan["ok"] and "allow_cost" in plan["required_authority"] and plan["cost_estimate"] is None, plan
    assert not submit(site, plan, "cluster_apply")["ok"] and not rows
    result = approved(site, plan, "create")
    assert result["readback_verified"] and result["resource_id"] == engine and result["ready"], result
    target = {"cluster_id": engine, "engine": engine}
    if engine != "airflow" and edition == "yacloud":
        plan = site.invoke("cluster_preview", action="stop", **target)
        assert "allow_disruption" in plan["required_authority"]
        assert approved(site, plan, "stop")["readback_verified"] and item["status"] == "STOPPED"
        plan = site.invoke("cluster_preview", action="start", **target)
        assert not submit(site, plan, "cluster_apply")["ok"]
        assert approved(site, plan, "start")["ready"] and item["status"] == "RUNNING"
    else:
        assert not site.invoke("cluster_preview", action="start", **target)["ok"]
    if edition == "enterprise":
        assert not any("ResourcePreset" in m or "CloudEnvironment" in m for m, _ in site.calls)
    plan = site.invoke("cluster_preview", action="delete", **target)
    assert plan["confirmed_delete"] == engine and plan["current"]["name"] == "sample"
    assert not submit(site, plan, "cluster_apply", confirmed_delete="other")["ok"]
    assert approved(site, plan, "delete")["readback_verified"] and not rows


def test_trino_settings_and_catalog_are_verified_independently(installation):
    site = installation()
    row, _ = engines(site, "trino")
    target = {"engine": "trino", "cluster_id": "trino"}
    plan = site.invoke(
        "cluster_preview", **target, action="update", workers=WORKERS, logging=True, retry_policy="QUERY", version="478"
    )
    assert plan["resource_presets"][0]["id"] == "small", plan
    assert approved(site, plan, "tune")["readback_verified"]
    body = next(b for m, b in site.calls if m == "updateTrinoCluster")
    assert set(body["updateMask"]["paths"]) == {"worker_config", "trino_version", "logging", "retry_policy"}
    assert body["workerConfig"]["scalePolicy"] == {"autoScale": {"minCount": "0", "maxCount": "4"}}
    attach = site.invoke("cluster_preview", action="attach_catalog", catalog_id="catalog", **target)
    assert approved(site, attach, "attach")["readback_verified"]
    assert not site.invoke("cluster_preview", action="attach_catalog", catalog_id="catalog", **target)["ok"]
    detach = site.invoke("cluster_preview", action="detach_catalog", catalog_id="catalog", **target)
    assert detach["confirmed_delete"] == "catalog" and approved(site, detach, "detach")["readback_verified"]
    assert row["config"]["catalogsConfig"] == []
    row["status"] = "DELETING"
    assert site.invoke("cluster", action="get", **target)["cluster"]["status"] == "DELETING"
    assert not site.invoke("cluster_preview", action="delete", **target)["ok"]


def test_spark_pool_update_preserves_unselected_settings(installation):
    site = installation()
    row, _ = engines(site)
    old = deepcopy(row["config"])
    plan = site.invoke(
        "cluster_preview",
        action="update",
        engine="spark",
        cluster_id="spark",
        driver=DRIVER,
        labels={"stage": "test"},
        pip_packages=["demo==1.0"],
        catalog_ids=["catalog"],
    )
    result = approved(site, plan, "spark-update")
    assert result["readback_verified"], result
    body = next(b for m, b in site.calls if m == "updateSparkCluster")
    assert set(body["updateMask"]["paths"]) == {"dependencies", "resource_pools", "labels", "catalogs"}
    assert body["dependencies"]["debPackages"] == old["dependencies"]["debPackages"]
    assert row["config"]["resourcePools"]["executor"] == old["resourcePools"]["executor"]
    assert row["labels"] == {"stage": "test", "team": "existing"}
    assert row["config"]["logging"] == old["logging"]


def test_airflow_singleton_and_protected_git_binding(installation, tmp_path):
    root = tmp_path / "protected"
    root.mkdir(mode=0o700)
    permissions(root, 0o700)
    site = installation(secret_dir=str(root))
    row, _ = engines(site, "airflow")
    assert not site.invoke("cluster_preview", **CREATE["airflow"])["ok"]
    update = {
        "action": "update",
        "engine": "airflow",
        "cluster_id": "airflow",
        "pip_packages": ["demo==1.2"],
        "git_sync": {
            "repo": "https://git.example.org/example/project.git",
            "branch": "main",
            "sub_path": "dags",
            "credential_handle": "source",
        },
    }
    assert not site.invoke("cluster_preview", **update)["ok"]
    secret = root / "airflow-source.json"
    secret.write_text(
        json.dumps(
            {
                "repository": update["git_sync"]["repo"],
                "scope": site.config.scope_id(),
                "usernamePassword": {"username": "build", "password": "private-value"},
            }
        )
    )
    permissions(secret, 0o600)
    plan = site.invoke("cluster_preview", **update)
    assert "allow_credential_use" in plan["required_authority"] and "private-value" not in json.dumps(plan)
    assert not submit(site, plan, "cluster_apply", operation_id="deny")["ok"]
    result = approved(site, plan, "af-update")
    assert result["readback_verified"], result
    sent = next(b for m, b in site.calls if m == "updateAirflowCluster")
    assert set(sent["updateMask"]["paths"]) == {"dependencies.pip_packages", "git_sync"}
    assert sent["gitSync"]["usernamePassword"]["password"] == "private-value"
    assert "private-value" not in json.dumps([result, OperationStore().get("af-update")])
    assert row["gitSync"]["branch"] == "main"
    update["git_sync"]["repo"] = "https://git.example.org/other/other.git"
    assert not site.invoke("cluster_preview", **update)["ok"]


@pytest.mark.parametrize(
    "change",
    [
        {"engine": "spark", "driver": DRIVER, "executor": {**EXECUTOR, "initial_size": 9}},
        {"engine": "trino", "workers": {**WORKERS, "max_count": 65}},
        {"engine": "trino", "workers": {**WORKERS, "min_count": 6}},
        {"engine": "trino", "workers": WORKERS, "pip_packages": ["demo"]},
        {"engine": "airflow", "environment_storage": True, "git_sync": {"repo": "example", "password": "private"}},
        {"engine": "airflow"},
        {"engine": "spark", "driver": DRIVER},
    ],
)
def test_invalid_cluster_does_not_reach_dispatch(installation, change):
    site = installation()
    engines(site, change["engine"], False)
    assert not site.invoke("cluster_preview", **BASE, **change)["ok"]
    assert not [k for k, _ in site.calls if k.startswith("create")]


def test_running_jobs_and_related_consumers_block_deletion(installation):
    site = installation()
    row, _ = engines(site)
    app = site.sample("getSparkApplication")
    app.update(clusterId=row["id"], status="RUNNING", id="running")
    site.routes["listSparkApplications"]["applications"] = [app]
    target = {"engine": "spark", "cluster_id": "spark"}
    stop = site.invoke("cluster_preview", action="stop", **target)
    assert stop["active_workloads"] == ["running"]
    assert not site.invoke("cluster_preview", action="delete", **target)["ok"]
    site.routes["listSparkApplications"]["applications"] = []
    site.routes["getEntriesRelations"] = site.sample("getEntriesRelations")
    assert not site.invoke("cluster_preview", action="delete", **target)["ok"]
    site.routes["getEntriesRelations"] = {"relations": []}
    assert not approved(site, stop, "halt")["ok"]
    assert not [k for k, _ in site.calls if k.startswith(("stop", "delete"))]
