"""Closed Platform inspections. Operations use entry IDs and edition-specific shapes."""

import json

import pytest
from test_platform_environments import ready


def cluster(site, engine="spark", key=None, env="env"):
    name = engine.capitalize() + "Cluster"
    obj = site.sample("get" + name)
    obj.update(
        id=key or engine,
        clusterId="managed-" + engine,
        name="Example-" + engine,
        collectionId="collection",
        cloudEnvironmentId=env,
        status="RUNNING",
        health="ALIVE",
    )
    if "entryId" in obj:
        obj["entryId"] = obj["id"]
    site.routes["get" + name] = obj
    if engine != "airflow":
        site.routes["list" + name + "s"] = {
            "clusters" if engine == "trino" else "sparkClusters": [obj],
            "nextPageToken": "",
        }
    return obj


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize("engine", ["trino", "spark", "airflow"])
def test_get_list_health_and_scope(installation, edition, engine):
    site = installation(edition)
    if engine == "airflow" and edition == "enterprise":
        assert (
            site.invoke("cluster", action="get", engine=engine, cluster_id=engine)["code"]
            == "not_available_in_installation"
        )
        assert not site.calls
        return
    if edition == "yacloud":
        ready(site)
    row = cluster(site, engine)
    item = site.invoke("cluster", action="get", engine=engine, cluster_id=engine)
    assert item["ready"] and item["cluster"]["id"] == engine and "config" in item["cluster"], item
    assert site.calls[-1][1] == {"id": engine}
    row["health"] = "DEGRADED"
    assert not site.invoke("cluster", action="get", engine=engine, cluster_id=engine)["ready"]
    assert not site.invoke("cluster", action="get", engine=engine, cluster_id=row["clusterId"])["ok"]
    page = site.invoke("cluster", action="list", engine=engine)
    if engine == "airflow":
        assert not page["ok"]
        return
    assert page["complete"] and page["items"][0]["id"] == engine
    assert not site.invoke("cluster", action="list", engine=engine, collection_id="other")["ok"]
    if engine == "spark" and edition == "enterprise":
        assert not site.invoke("cluster", action="list", engine=engine, collection_id="collection")["ok"]


@pytest.mark.parametrize("engine", ["trino", "spark"])
def test_preset_identity_and_pagination(installation, engine):
    site = installation()
    ready(site)
    preset = {"id": "small", "cores": "4", "memory": "8388608"}
    name = engine.capitalize() + "ResourcePreset"
    site.routes.update(
        {"get" + name: preset, "list" + name + "s": {"resourcePresets": [preset], "nextPageToken": "next"}}
    )
    opts = {"environment_id": "env", "engine": engine}
    assert site.invoke("cluster", **opts, action="preset", preset_id="small")["preset"] == preset
    assert not site.invoke("cluster", **opts, action="preset", preset_id="other")["ok"]
    result = site.invoke("cluster", **opts, action="presets", page_size=1)
    assert result["next_page_token"] == "next" and not result["complete"]
    assert not installation("enterprise").invoke("cluster", **opts, action="presets")["ok"]


@pytest.mark.parametrize("edition,family", [("yacloud", "Application"), ("enterprise", "Job")])
def test_spark_versioned_ids_lists_and_bounded_logs(installation, edition, family):
    site = installation(edition)
    if edition == "yacloud":
        ready(site)
    cluster(site)
    key = family.lower() + "Id"
    stem = "Spark" + family
    item = site.sample("get" + stem)
    item.update(id="task", clusterId="spark", status="RUNNING", name="Task")
    subtype = item[family.lower() + "Spec"]
    if "args" in item[subtype]:
        item[subtype]["args"] = ["sensitive-input"]
    site.routes.update(
        {
            "get" + stem: item,
            "list" + stem + "s": {family.lower() + "s": [item], "nextPageToken": "pg"},
            "list" + stem + "Log": {
                "content": "ok\npassword=sensitive-input\nBearer sensitive-input\nend",
                "nextPageToken": "nx",
            },
        }
    )
    args = {"cluster_id": "spark", family.lower() + "_id": "task"}
    result = site.invoke("spark", action="get", **args)
    assert result["ok"] and result["workload"]["id"] == "task" and "sensitive-input" not in json.dumps(result)
    assert site.calls[-1] == ("get" + stem, {"clusterId": "spark", key: "task"})
    listed = site.invoke(
        "spark",
        action="list",
        cluster_id="spark",
        **({"filters": ['name="Task"']} if edition == "yacloud" else {"job_filter": "name=Task"}),
    )
    assert listed["next_page_token"] == "pg" and not listed["complete"] and "sensitive-input" not in json.dumps(listed)
    assert site.calls[-1][1]["filter"] == (['name="Task"'] if edition == "yacloud" else "name=Task")
    logs = site.invoke("spark", action="logs", **args, page_size=512)
    assert logs["next_page_token"] == "nx" and "ok" in logs["content"] and "sensitive-input" not in json.dumps(logs)
    calls = len(site.calls)
    assert not site.invoke(
        "spark",
        action="logs",
        cluster_id="spark",
        **({"job_id": "task"} if edition == "yacloud" else {"application_id": "task"}),
    )["ok"]
    assert len(site.calls) == calls
    item["clusterId"] = "other"
    assert not site.invoke("spark", action="get", **args)["ok"]


def test_transfers_and_typed_log_selection(installation):
    site = installation()
    ready(site)
    obj = site.sample("getDataTransfer")
    obj.update(id="transfer", collectionId="collection", cloudEnvironmentId="env", status="STOPPED")
    site.routes.update(
        getDataTransfer=obj,
        listDataTransfers={"transfers": [obj], "nextPageToken": ""},
        getDataTransferLogs={
            "logEvents": [
                {
                    "level": "ERROR",
                    "createdAt": {"seconds": "1"},
                    "streamName": "stream",
                    "logGroupId": "logs",
                    "message": "bad input",
                    "payload": "private-value",
                }
            ],
            "nextPageToken": "new",
            "previousPageToken": "older",
        },
    )
    assert site.invoke("data_transfer", action="get", transfer_id="transfer")["transfer"]["id"] == "transfer"
    assert not site.invoke("data_transfer", action="get", transfer_id="other")["ok"]
    items = site.invoke("data_transfer", action="list", collection_id="collection", page_size=8)
    assert items["complete"] and len(items["items"]) == 1
    assert site.calls[-1][1] == {"collectionId": "collection", "pageSize": "8"}
    opts = {
        "action": "logs",
        "transfer_id": "transfer",
        "title": "Replication",
        "log_type": "replication",
        "page_size": 5,
        "levels": ["ERROR"],
        "since": "2026-01-01T04:00:00+04:00",
    }
    result = site.invoke("data_transfer", **opts)
    assert (
        result["next_page_token"] == "new"
        and result["previous_page_token"] == "older"
        and "private-value" not in json.dumps(result)
    )
    assert site.calls[-1][1] == {
        "pageSize": "5",
        "logEntity": {"transferId": "transfer", "title": "Replication", "replicationLog": {}},
        "criteria": {"levels": ["ERROR"], "since": {"seconds": "1767225600"}},
    }
    assert not site.invoke("data_transfer", **opts, until="2025-01-01T00:00:00Z")["ok"]
    assert not site.invoke("data_transfer", **opts, log_operation_id="wrong")["ok"]
    assert not site.invoke("data_transfer", **{**opts, "log_type": "operation"})["ok"]


def test_storage_prefix_and_object_boundaries(installation):
    site = installation()
    ready(site)
    site.routes.update(
        getBucketObjectMetadata={"size": "12"}, listBucketObjects={"keys": ["source/item"], "nextPageToken": ""}
    )
    opts = {"environment_id": "env"}
    assert site.invoke("storage", action="list", prefix="source/", **opts)["items"] == ["source/item"]
    assert not site.invoke("storage", action="list", prefix="other/", **opts)["ok"]
    assert site.invoke("storage", action="metadata", path="source/item", **opts)["size"] == 12
    for path in (
        "/root",
        "../file",
        "dir/%2e%2e/text",
        "file\x00",
        "http://host",
        "a//b",
        "file?token=anything",
        "я" * 513,
    ):
        assert not site.invoke("storage", action="metadata", path=path, **opts)["ok"]
