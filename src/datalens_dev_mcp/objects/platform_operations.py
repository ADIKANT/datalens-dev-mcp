"""Follow the documented LakehouseOperation. A completed operation needs resource readback."""

from __future__ import annotations

import re
import time

from datalens_dev_mcp.api.budget import current_budget
from datalens_dev_mcp.api.errors import DataLensApiError, DataLensSafetyError, InputContractError, UncertainWriteError
from datalens_dev_mcp.api.platform_sdk import lakehouse
from datalens_dev_mcp.objects.navigation import invalid
from datalens_dev_mcp.objects.platform_access import require
from datalens_dev_mcp.operation_store import OperationStore

EFFECTS = {"cloud_environment", "rest_catalog", "data_transfer", "cluster", "spark_workload"}
_KEYS = {
    "id",
    "entryId",
    "cloudEnvironmentId",
    "environmentId",
    "catalogId",
    "restCatalogId",
    "clusterId",
    "dataTransferId",
    "transferId",
    "applicationId",
    "jobId",
    "status",
    "progress",
    "resourceId",
    "operationType",
    "sparkClusterId",
    "trinoClusterId",
    "airflowClusterId",
    "clusterEntryId",
    "collectionId",
}


def _safe_id(value):
    return isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_.-]{1,256}", value) is not None


def _public_fields(value):
    return {
        k: v
        for k, v in (value or {}).items()
        if k in _KEYS and (_safe_id(v) or k == "progress" and type(v) in (int, float))
    }


def _summary(op, expected=None):
    if not _safe_id(op["id"]) or expected and expected != op["id"]:
        raise invalid("Unexpected Lakehouse operation identifier")
    if not op["done"] and ("error" in op or "response" in op) or "error" in op and "response" in op:
        raise invalid("Contradictory Lakehouse operation state")
    result = {
        "lakehouse_operation_id": op["id"],
        "done": op["done"],
        "created_at": op.get("createdAt"),
        "modified_at": op.get("modifiedAt"),
        "metadata": _public_fields(op["metadata"]),
        "response": _public_fields(op.get("response")),
        "error_code": (op.get("error") or {}).get("code"),
    }
    return result


def _public(summary, op):
    result = dict(summary)
    # Free-form service text never enters a receipt. Omit descriptions resembling credentials or links.
    desc = op.get("description", "")
    if desc and len(desc) <= 300 and not re.search(r"(?i)://|secret|token|bearer|password|private.?key|[\\\r\n]", desc):
        result["description"] = desc
    return result


def target(info, *names):
    """Only use matching DataLens identifiers. An operation ID is never a resource ID."""
    candidates = {info.get("resource_id")}
    for value in (info.get("metadata", {}), info.get("response", {})):
        candidates.update(value[name] for name in names if value.get(name))
    candidates.discard(None)
    if len(candidates) > 1:
        raise invalid("Conflicting resource identifiers in a Lakehouse operation")
    return next(iter(candidates), None)


def observe(runtime, info):
    if info["resource_type"] == "environment":
        from datalens_dev_mcp.objects import environments

        return environments.observe(runtime, info)
    if info["resource_type"] == "rest_catalog":
        from datalens_dev_mcp.objects import catalogs

        return catalogs.observe(runtime, info)
    if info["resource_type"] == "transfer":
        from datalens_dev_mcp.objects import data_transfers

        return data_transfers.observe(runtime, info)
    if info["resource_type"] == "cluster":
        from datalens_dev_mcp.objects import clusters

        return clusters.observe(runtime, info)
    if info["resource_type"] == "spark_workload":
        from datalens_dev_mcp.objects import spark

        return spark.observe(runtime, info)
    raise InputContractError("Unrecognized Platform resource type")


def _finish(runtime, record, summary):
    store = OperationStore()
    progress = {**record["progress"], **summary}
    if record["progress"].get("metadata"):
        previous = record["progress"]["metadata"]
        if any(
            key in previous and previous[key] != value
            for key, value in summary["metadata"].items()
            if key == "id" or key.endswith("Id")
        ):
            raise invalid("Lakehouse resource identity changed while the operation was running")
        progress["metadata"] = {**previous, **summary["metadata"]}
    advice = "Continue with dl_platform_operation and the original operation_id. Do not repeat the change"
    outcome = "running"
    record.pop("code", None)
    if summary["error_code"] is not None:
        outcome = "failed"
        record["code"] = "platform_operation_failed"
        advice = "The Lakehouse operation failed. Inspect the resource for any partial effects before a new review"
    elif summary["done"]:
        try:
            outcome, evidence = observe(runtime, progress)
            progress.update(evidence)
        except (DataLensApiError, InputContractError, DataLensSafetyError, TypeError, KeyError, ValueError):
            outcome = "inconclusive"
        if outcome == "completed":
            advice = None
        elif outcome == "failed":
            record["code"] = "resource_failed"
            advice = "The resource reports a failed state. Inspect the resource and dependent tasks before acting"
        elif outcome == "inconclusive":
            record["code"] = "platform_readback_unverified"
            advice = "Operation finished but resource identity, state or settings were not confirmed. Recheck without resubmitting"
    return store.finish_domain(
        record,
        progress,
        status=outcome,
        verified=outcome == "completed",
        next_action=advice,
        effect_outcome={"completed": "applied", "running": "accepted", "failed": "failed"}.get(outcome, "unknown"),
    )


def accepted(runtime, record, reply, **progress):
    try:
        summary = _summary(reply)
    except DataLensApiError as exc:
        raise UncertainWriteError("Invalid Lakehouse acknowledgement. Do not resubmit") from exc
    OperationStore().finish_domain(
        record,
        {**progress, **summary},
        status="accepted",
        effect_outcome="accepted",
        next_action="Read the original Lakehouse operation without resubmitting",
    )
    return _finish(runtime, record, summary)


def status(runtime, *, operation_id=None, lakehouse_operation_id=None, wait_seconds=0):
    record = None
    if operation_id:
        record = OperationStore().scoped(operation_id, runtime.config.scope_id())
        if record["effect"] not in EFFECTS:
            raise InputContractError("This operation has its own status contract outside DataLens Platform")
        lakehouse_operation_id = record.get("progress", {}).get("lakehouse_operation_id")
    if not _safe_id(lakehouse_operation_id):
        raise InputContractError(
            "No confirmed Lakehouse operation ID. Inspect the selected resource without repeating the change"
        )
    require(runtime, "getLakehouseOperation")
    end = time.monotonic() + wait_seconds
    for attempt in range(15):
        op = lakehouse(runtime).get({"operationId": lakehouse_operation_id})
        summary = _summary(op, lakehouse_operation_id)
        if summary["done"] or attempt == 14:
            break
        delay = min(5.0, 1.25 * 1.5**attempt)
        budget = current_budget.get()
        if time.monotonic() + delay >= end or budget and budget.check() <= delay + 0.25:
            break
        if budget:
            if budget.cancelled.wait(delay):
                break
        else:
            time.sleep(delay)
    if record:
        return _public(_finish(runtime, record, summary), op)
    if summary["error_code"] is not None:
        return {
            **summary,
            "ok": False,
            "readback_verified": False,
            "status": "failed",
            "code": "platform_operation_failed",
        }
    return _public(
        {
            **summary,
            "ok": True,
            "status": "operation_done" if summary["done"] else "running",
            "readback_verified": False,
        },
        op,
    )
