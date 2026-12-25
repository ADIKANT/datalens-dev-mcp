"""Bounded evidence from the selected DataLens revision. No inference of visual acceptance."""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from time import perf_counter_ns
from typing import Any

from datalens_dev_mcp.api.discovery import query_fields, unavailable
from datalens_dev_mcp.api.errors import (
    DataLensApiError,
    DataLensSafetyError,
    InputContractError,
    UnsupportedRevisionSelector,
    chart_fetch_rejection,
    error_response,
    safe_diagnostic_id,
)
from datalens_dev_mcp.api.private import check_portable, check_query_output, create_private, secure_delivery_url
from datalens_dev_mcp.api.schemas import OperationRegistry
from datalens_dev_mcp.dataset.system_parameters import check_inputs
from datalens_dev_mcp.operation_store import OperationStore


def contracts_for(runtime: Any, method: str) -> OperationRegistry:
    capabilities = getattr(runtime, "capabilities", None)
    if capabilities is not None:
        capabilities.require(method)
        return capabilities.registry
    return OperationRegistry.load(getattr(getattr(runtime, "config", None), "installation", "yacloud"))


def private_result(data: bytes, extension: str, scope: str) -> dict:
    directory = Path(tempfile.mkdtemp(prefix="datalens-" + scope[:12] + "-"))
    output = directory / ("result." + extension)
    with os.fdopen(create_private(output), "wb") as stream:
        stream.write(data)
    return {"artifact_path": str(output), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def json_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def scoped_result(runtime: Any, value: Any, extension: str = "json") -> dict:
    return private_result(json_bytes(value), extension, runtime.config.scope_id())


def query_options(registry: OperationRegistry, method: str) -> dict:
    """Expose public selector names from the same request fields checked at dispatch."""
    fields = query_fields(registry, method)
    options = {"revision_selectors": [name for name, key in (("branch", "branch"), ("revision_id", "revId"))
                                      if key in fields],
               "without_selector": "provider_default"}
    if method == "getDatasetData":
        options["workbook_id_supported"] = "workbookId" in fields
    return options


def revision_selection(branch: str | None, revision_id: str | None) -> str:
    if branch is not None:
        return "branch"
    return "revision_id" if revision_id is not None else "provider_default"


def revision_fields(registry: OperationRegistry, method: str, branch: str | None, revision_id: str | None,
                    workbook_id: str | None = None) -> dict:
    if branch is not None and revision_id is not None:
        raise InputContractError("branch and revision_id are mutually exclusive")
    fields = {k: v for k, v in {"branch": branch, "revId": revision_id, "workbookId": workbook_id}.items()
              if v is not None}
    missing = fields.keys() - query_fields(registry, method).keys()
    if method in {"getChartData", "getDatasetData"} and missing.intersection({"branch", "revId"}):
        raise UnsupportedRevisionSelector(method, "branch" if "branch" in missing else "revId")
    if missing:
        raise unavailable("schema_mismatch", f"{method} does not support {', '.join(sorted(missing))} here. "
                          "Verify the supported workbook context before querying.", method)
    return fields


def _invalid(method: str, reason: str) -> DataLensApiError:
    return DataLensApiError(f"{method}: {reason}", method=method, stage="response_validation",
                            remote_code="invalid_response", response_received=True)


def chart_timing_failure(exc: Exception) -> dict:
    # A query error can contain response values, source text or filter parameters.
    failure = error_response(exc)
    fields = ("ok", "status", "code", "next_action", "dispatch_state", "response_received",
              "http_status", "retry_after_sec", "request_id", "trace_id", "source_issue")
    if isinstance(exc, UnsupportedRevisionSelector):
        fields += ("method", "compatibility")
    if failure["code"] in ("chart_data_unsupported", "connection_request_limit") or (
        failure["code"] == "source_error" and chart_fetch_rejection(
            failure.get("method"), failure.get("http_status"), failure.get("provider_code")
        )
    ):
        fields += ("method", "provider_code", "visual_verified", "values_verified")
    return {key: failure[key] for key in fields if key in failure}


def chart_data(runtime: Any, chart_id: str, branch: str | None = None, revision_id: str | None = None,
               params: dict | None = None, max_rows: int = 500, timing_only: bool = False) -> dict:
    method = "getChartData"
    check_inputs(method, {"params": params})
    registry = contracts_for(runtime, method)
    selection = revision_fields(registry, method, branch, revision_id)
    request = {"chartId": chart_id, **selection}
    if params is not None:
        request["params"] = params
    registry.validate(method, request)
    # One getChartData request can run multiple queries, even with one result table.
    # Expose only whether the caller supplied overrides, never their keys or values.
    context = ({"has_params": bool(params), "sql_query_count_verified": False}
               if timing_only and registry.enterprise_chart_timing else {})
    start = perf_counter_ns() if timing_only else 0
    try:
        data = runtime.api.read(method, request)
    except DataLensApiError as exc:
        if (not timing_only or exc.method != method or exc.dispatch_state == "not_dispatched"
                or not (exc.response_received or exc.remote_code == "chart_request_timeout")):
            raise
        # Measure the same client call as a successful read. Keep the wait out
        # of successful latency samples even when an HTTP response arrived.
        waited = perf_counter_ns() - start
        return {**chart_timing_failure(exc), **context, "failed_after_ms": round(waited / 1_000_000, 3)}
    elapsed = perf_counter_ns() - start if timing_only else 0
    registry.validate(method, data, response=True)
    tables = data["results"]
    if len(tables) > 1000:
        raise _invalid(method, "too many result tables")
    totals = {"tables": len(tables), "rows": 0, "cells": 0, "columns": 0, "raw_bytes": 0}
    for result in tables:
        check_query_output(method, result)
        if "rawData" in result:
            size = len(json_bytes(result["rawData"]["data"]))
            if size > 262144:
                raise _invalid(method, "rawData exceeds 262144 UTF-8 bytes")
            totals["raw_bytes"] += size
            continue
        columns, rows = len(result["schema"]), result["rows"]
        if columns > 800 or any(len(row) != columns for row in rows):
            raise _invalid(method, "rows do not match the table schema or column limit")
        totals["rows"] += len(rows)
        totals["cells"] += len(rows) * columns
        totals["columns"] += columns
        if max(totals[key] for key in ("rows", "cells", "columns")) > 100000:
            raise _invalid(method, "provider row, column or cell limit exceeded")
    selected = {"revision_selection": revision_selection(branch, revision_id)}
    if timing_only:
        # Keep the normal validation boundary, then discard all provider data
        # before sampling, serializing a response or creating a private file.
        return {"ok": True, "chart_id": chart_id, "branch": branch, "revision_id": revision_id,
                **selected, **context, "evidence": "chart_request_timing", "elapsed_ms": round(elapsed / 1_000_000, 3),
                "visual_verified": False, "values_verified": False}
    out = {"ok": True, "chart_id": chart_id, "branch": branch, "revision_id": revision_id,
           **selected, "chart_type": data["chartType"], "statistics": totals, "visual_verified": False,
           "evidence": "chart_query", "pagination": "chart_parameters", "complete": True}
    if totals["rows"] > max_rows or len(json_bytes(data)) > 131072:
        out.update(complete=False, truncated=True, artifact=scoped_result(runtime, data),
                   next_action="Inspect the private artifact for the complete response. Use chart parameters for another page.")
        remaining = max_rows
        sample = []
        for table in tables:
            if not remaining or "rawData" in table:
                break
            page = {**table, "rows": table["rows"][:remaining]}
            if len(json_bytes([*sample, page])) > 65536:
                break
            sample.append(page)
            remaining -= len(page["rows"])
        out["results"] = sample
    else:
        out["results"] = tables
    return out


def _check_parameters(value: dict) -> None:
    try:
        check_portable(value)
    except DataLensSafetyError:
        raise DataLensSafetyError("Remove credentials and signed URLs before transferring parameters") from None


def _render_error(response: dict) -> dict:
    return {"status": "render_failed", "ok": False, "provider_code": safe_diagnostic_id(response.get("code")),
            "provider_status": response.get("status"), "visual_verified": False, "interactive_verified": False}


def _upload_screenshot(runtime: Any, registry: OperationRegistry, method: str, request: dict,
                       operation_id: str | None, summary: dict) -> dict:
    store = OperationStore()
    with store.domain_claim(runtime.config.scope_id(), operation_id, "screenshot_upload", request) as (record, prior):
        if prior:
            return prior
        response = runtime.api.write(method, request)
        registry.validate(method, response, response=True)
        if "status" in response or "data" not in response:
            error = _render_error(response)
            rejected = error["provider_status"] in {400, 401, 403, 404, 409, 422, 429}
            return store.finish_domain(
                record, {**summary, "render_status": "render_failed", "provider_code": error["provider_code"],
                         "provider_status": error["provider_status"]},
                status="render_failed" if rejected else "uncertain",
                effect_outcome="not_applied" if rejected else "unknown",
                next_action="Review provider diagnostics. Do not repeat an unconfirmed upload.",
            )

        value = response["data"]
        if not secure_delivery_url(value):
            raise _invalid(method, "expected a secure temporary URL")
        # Return the temporary capability once. Neither the signed URL nor the query goes into a receipt.
        result = store.finish_domain(record, {**summary, "delivery": "s3", "url_retained": False})
        return {**result, "temporary_url": value}


def screenshot(runtime: Any, object_type: str, object_id: str, width: int = 1440, height: int = 900,
               full_page: bool = False, format: str = "png", query_params: dict | None = None,
               s3: bool = False, allow_upload: bool = False, inline_base64: bool = False,
               operation_id: str | None = None) -> dict:
    if operation_id is not None and not s3:
        raise InputContractError("Only a requested S3 delivery accepts operation_id")
    if s3 and (not allow_upload or inline_base64):
        raise InputContractError("S3 delivery requires allow_upload and cannot be combined with inline_base64")
    method, key = {"chart": ("getChartScreenshot", "chartId"), "dashboard": ("getDashScreenshot", "dashId")}[object_type]
    request = {key: object_id, "width": width, "height": height, "type": format, "fullPage": full_page,
               "base64": not s3, "s3": s3, "queryParams": query_params or {}}
    check_inputs(method, request)
    registry = contracts_for(runtime, method)
    registry.validate(method, request)
    out = {"object_id": object_id, "format": format, "visual_verified": False,
           "interactive_verified": False, "evidence": "provider_screenshot"}
    if s3:
        _check_parameters(request["queryParams"])
        return _upload_screenshot(runtime, registry, method, request, operation_id, out)
    response = runtime.api.read(method, request)
    registry.validate(method, response, response=True)
    if "status" in response or "data" not in response:
        return _render_error(response)
    value = response["data"]
    try:
        encoded = value.split(",", 1)[-1] if value.startswith("data:image/") else value
        binary = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise _invalid(method, "invalid base64 image") from None
    if not binary.startswith(b"\x89PNG\r\n\x1a\n" if format == "png" else b"\xff\xd8\xff"):
        raise _invalid(method, "image signature does not match the requested format")
    out["artifact"] = private_result(binary, format, runtime.config.scope_id())
    if inline_base64:
        out["base64"] = encoded
    return {"ok": True, **out}


def entry_state_get(runtime: Any, entry_id: str, state_hash: str) -> dict:
    method = "getEntryState"
    registry = contracts_for(runtime, method)
    body = {"entryId": entry_id, "hash": state_hash}
    registry.validate(method, body)
    response = runtime.api.read(method, body)
    registry.validate(method, response, response=True)
    if any(response.get(k) != v for k, v in body.items()):
        raise _invalid(method, "state belongs to a different entry or hash")
    check_query_output(method, response)
    return {"ok": True, "entry_id": entry_id, "state_hash": state_hash, "data": response["data"],
            "created_at": response["createdAt"], "visual_verified": False, "interactive_verified": False}


def _check_state(runtime: Any, store: OperationStore, record: dict, *, return_data: bool = False) -> dict:
    progress = record["progress"]
    try:
        actual = entry_state_get(runtime, progress["entry_id"], progress["state_hash"])
        digest = store.intent_digest({"entryId": actual["entry_id"], "data": actual["data"]})
    except (DataLensApiError, InputContractError):
        return store.finish_domain(
            record, progress, status="readback_inconclusive",
            next_action="Reconcile this operation when reads are available. Do not create a second state.",
        )
    # Python considers True == 1. Compare canonical JSON, preserving types and array order.
    same = digest == record["request_digest"]
    result = store.finish_domain(
        record, progress,
        status="completed" if same else "state_mismatch", verified=same,
        next_action=None if same else "Inspect this hash and entry before using the state.",
    )
    return {**actual, **result} if return_data and same else result


def reconcile_state(runtime: Any, operation_id: str) -> dict:
    """Only a received hash can identify the state. A missing reply cannot justify a POST."""
    store = OperationStore()
    with store.mutation_lease(operation_id) as owned:
        record = store.scoped(operation_id, runtime.config.scope_id(), effect="state_create")
        if (not owned or not record.get("progress", {}).get("state_hash")
                or record.get("status") not in {"accepted", "readback_inconclusive", "state_mismatch"}):
            return store.domain_result(record, reused=True)
        return _check_state(runtime, store, record)


def entry_state_create(runtime: Any, entry_id: str, data: dict, operation_id: str | None = None) -> dict:
    method = "createEntryState"
    registry = contracts_for(runtime, method)
    contracts_for(runtime, "getEntryState")
    _check_parameters(data)
    body = {"entryId": entry_id, "data": data}
    registry.validate(method, body)
    store = OperationStore()
    with store.domain_claim(runtime.config.scope_id(), operation_id, "state_create", body) as (record, prior):
        if prior:
            return prior
        response = runtime.api.write(method, body)
        registry.validate(method, response, response=True)
        key = response["hash"]
        if not key.strip() or "://" in key or re.search(r"[\x00-\x1f\x7f]", key):
            raise _invalid(method, "invalid state hash")
        store.finish_domain(
            record, {"entry_id": entry_id, "state_hash": key}, status="accepted",
            next_action="Verify the state using dl_operation_reconcile.",
        )
        return _check_state(runtime, store, record, return_data=True)
