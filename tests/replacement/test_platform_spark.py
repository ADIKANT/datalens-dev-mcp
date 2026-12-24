"""Synthetic SDK applications and legacy Enterprise jobs. No actual code is run."""

import json

import pytest
from test_access_bindings import submit
from test_platform_clusters import engines
from test_platform_environments import process

from datalens_dev_mcp.operation_store import OperationStore

BASE = {"cluster_id": "spark", "name": "sample-run", "catalog_ids": ["catalog"], "packages": ["org.example:tools:1.0"]}
RUNS = [
    (
        0,
        {
            **BASE,
            "action": "submit_jar",
            "main_jar_file_uri": "s3a://examples/demo.jar",
            "main_class": "example.Main",
            "args": ["--limit", "20"],
        },
    ),
    (
        1,
        {
            **BASE,
            "action": "submit_python",
            "main_python_file_uri": "s3a://examples/tasks.py",
            "python_file_uris": ["s3a://examples/module.py"],
        },
    ),
    (2, {**BASE, "action": "connect", "properties": {"spark.executor.cores": "2"}}),
]


def jobs(site, index=0):
    cluster, _ = engines(site)
    job = site.config.installation == "enterprise"
    kind = "Job" if job else "Application"
    family = "Spark" + kind
    key = kind.lower() + "Id"
    task = site.sample("get" + family, variant=index)
    task.update(id="task", clusterId="spark", status="RUNNING", name="sample-run", catalogs=[{"catalogId": "catalog"}])
    definition = ("spark", "pyspark", "sparkConnect")[index] + kind
    task[kind.lower() + "Spec"] = definition

    def create(body):
        assert body["clusterId"] == "spark" and definition in body
        task[definition].update(body[definition])
        return process(done=True, response={key: "task", "clusterId": "spark"})

    def cancel(body):
        assert body == {key: "task", "clusterId": "spark"}
        task.update(status="CANCELLED")
        return process(done=True)

    site.routes.update({"create" + family: create, "get" + family: task, "cancel" + family: cancel})
    return cluster, task, kind


def run(site, change, op="start"):
    plan = site.invoke("spark_preview", **change)
    assert plan["ok"], plan
    if change["action"] != "cancel":
        assert {"allow_cost", "allow_code_execution"} <= set(plan["required_authority"])
    assert not submit(site, plan, "spark_apply", operation_id="missing-authority")["ok"]
    return submit(site, plan, "spark_apply", operation_id=op, **{flag: True for flag in plan["required_authority"]})


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize("index,args", RUNS)
def test_start_and_cancel_only_selected_workload(installation, edition, index, args):
    site = installation(edition)
    _, _, kind = jobs(site, index)
    started = run(site, args)
    assert started["readback_verified"] and started["resource_id"] == "task" and not started["workload_complete"], (
        started
    )
    assert started["resource_status"] == "RUNNING"
    summary = site.invoke("spark", action="get", cluster_id="spark", **{kind.lower() + "_id": "task"})
    assert summary["workload"]["id"] == "task"
    params = {"action": "cancel", "cluster_id": "spark", kind.lower() + "_id": "task"}
    result = run(site, params, "cancel")
    assert result["cancellation_verified"] and result["readback_verified"] and result["resource_status"] == "CANCELLED"
    assert not site.invoke("spark_preview", **params)["ok"]
    assert [m for m, _ in site.calls if m.startswith(("createSpark", "cancelSpark"))] == [
        "createSpark" + kind,
        "cancelSpark" + kind,
    ]
    assert "s3a://" not in json.dumps(OperationStore().get("start"))


@pytest.mark.parametrize(
    "patch",
    [
        {"main_jar_file_uri": "s3://example/path?token=private"},
        {"repositories": ["https://user:secret@example.org/repository"]},
        {"properties": {"spark.example.secret": "value"}},
        {"args": ["--password", "private"]},
        {"python_file_uris": ["s3a://examples/sample.py"]},
        {"catalog_ids": ["missing"]},
        {"main_jar_file_uri": "file:///example/path"},
    ],
)
def test_invalid_spark_inputs(installation, patch):
    site = installation()
    jobs(site)
    assert not site.invoke("spark_preview", **{**RUNS[0][1], **patch})["ok"]
    assert not any(k.startswith("create") for k, _ in site.calls)


def test_failure_while_waiting_and_race_to_finish(installation):
    site = installation()
    cluster, task, _ = jobs(site)
    cluster["health"] = "DEGRADED"
    assert not site.invoke("spark_preview", **RUNS[0][1])["ok"]
    cluster["health"] = "ALIVE"
    task["clusterId"] = cluster["clusterId"]
    assert not site.invoke("spark", action="get", cluster_id="spark", application_id="task")["ok"]
    task["clusterId"] = "spark"
    intent = {"cluster_id": "spark", "application_id": "task", "action": "cancel"}
    plan = site.invoke("spark_preview", **intent)
    task.update(status="DONE")
    assert not submit(site, plan, "spark_apply", allow_disruption=True)["ok"]
    assert not any(k.startswith("cancel") for k, _ in site.calls)
    task.update(status="RUNNING")
    site.routes["cancelSparkApplication"] = process(done=True)
    response = run(site, intent, op="try-cancel")
    assert not response["cancellation_verified"] and not response["readback_verified"]
    task["status"] = "DONE"
    site.routes["getLakehouseOperation"] = process(done=True)
    result = site.invoke("platform_operation", operation_id="try-cancel")
    assert not result["ok"] and result["resource_status"] == "DONE" and not result["cancellation_verified"]


def test_recheck_does_not_submit_another_application(installation):
    site = installation()
    _, task, _ = jobs(site)
    site.routes["createSparkApplication"] = process(metadata={"applicationId": "task"})
    assert run(site, RUNS[0][1])["status"] == "running"
    task.update(status="ERROR")
    site.routes["getLakehouseOperation"] = process(done=True)
    failed = site.invoke("operation_reconcile", operation_id="start")
    assert not failed["ok"] and failed["code"] == "resource_failed", failed
    assert [m for m, _ in site.calls].count("createSparkApplication") == 1
