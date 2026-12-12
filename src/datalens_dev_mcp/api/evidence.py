"""Bounded evidence from the selected DataLens revision. No inference of visual acceptance."""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from datalens_dev_mcp.api.discovery import unavailable
from datalens_dev_mcp.api.errors import DataLensApiError, InputContractError, safe_diagnostic_id
from datalens_dev_mcp.api.schemas import OperationRegistry, resolve


def contracts_for(runtime: Any, method: str) -> OperationRegistry:
    capabilities = getattr(runtime, "capabilities", None)
    if capabilities is not None:
        capabilities.require(method)
        return capabilities.registry
    return OperationRegistry.load(getattr(getattr(runtime, "config", None), "installation", "yacloud"))


def private_result(data: bytes, extension: str, scope: str) -> dict:
    directory = Path(tempfile.mkdtemp(prefix="datalens-" + scope[:12] + "-"))
    output = directory / ("result." + extension)
    with os.fdopen(os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
        stream.write(data)
    return {"artifact_path": str(output), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def json_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def scoped_result(runtime: Any, value: Any, extension: str = "json") -> dict:
    return private_result(json_bytes(value), extension, runtime.config.scope_id())


def revision_fields(registry: OperationRegistry, method: str, branch: str | None, revision_id: str | None,
                    workbook_id: str | None = None) -> dict:
    if branch is not None and revision_id is not None:
        raise InputContractError("branch and revision_id are mutually exclusive")
    fields = {k: v for k, v in {"branch": branch, "revId": revision_id, "workbookId": workbook_id}.items()
              if v is not None}
    shape = resolve(registry.get(method)["request_schema"], registry.schemas)
    missing = set(fields) - set(shape.get("properties", {}))
    if missing:
        raise unavailable("schema_mismatch", f"{method} does not support {', '.join(sorted(missing))} here. "
                          "Omit the revision only if the provider default is acceptable.", method)
    return fields


def _invalid(method: str, reason: str) -> DataLensApiError:
    return DataLensApiError(f"{method}: {reason}", method=method, stage="response_validation",
                            remote_code="invalid_response", response_received=True)


def chart_data(runtime: Any, chart_id: str, branch: str | None = None, revision_id: str | None = None,
               params: dict | None = None, max_rows: int = 500) -> dict:
    method = "getChartData"
    registry = contracts_for(runtime, method)
    selection = revision_fields(registry, method, branch, revision_id)
    request = {"chartId": chart_id, **selection}
    if params is not None:
        request["params"] = params
    registry.validate(method, request)
    data = runtime.api.read(method, request)
    registry.validate(method, data, response=True)
    tables = data["results"]
    if len(tables) > 1000:
        raise _invalid(method, "too many result tables")
    totals = {"tables": len(tables), "rows": 0, "cells": 0, "columns": 0, "raw_bytes": 0}
    for result in tables:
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
    out = {"ok": True, "chart_id": chart_id, "branch": branch, "revision_id": revision_id,
           "chart_type": data["chartType"], "statistics": totals, "visual_verified": False,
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


def screenshot(runtime: Any, object_type: str, object_id: str, width: int = 1440, height: int = 900,
               full_page: bool = False, format: str = "png", query_params: dict | None = None,
               s3: bool = False, allow_upload: bool = False, inline_base64: bool = False) -> dict:
    if s3 and (not allow_upload or inline_base64):
        raise InputContractError("S3 delivery requires allow_upload and cannot be combined with inline_base64")
    method, key = {"chart": ("getChartScreenshot", "chartId"), "dashboard": ("getDashScreenshot", "dashId")}[object_type]
    request = {key: object_id, "width": width, "height": height, "type": format, "fullPage": full_page,
               "base64": not s3, "s3": s3, "queryParams": query_params or {}}
    registry = contracts_for(runtime, method)
    registry.validate(method, request)
    response = runtime.api.write(method, request) if s3 else runtime.api.read(method, request)
    registry.validate(method, response, response=True)
    if "status" in response or "data" not in response:
        return {"ok": False, "status": "render_failed", "provider_code": safe_diagnostic_id(response.get("code")),
                "provider_status": response.get("status"), "visual_verified": False}
    value = response["data"]
    out = {"ok": True, "object_id": object_id, "format": format, "visual_verified": False,
           "interactive_verified": False, "evidence": "provider_screenshot"}
    if s3:
        url = urlsplit(value)
        if url.scheme != "https" or not url.hostname or url.username:
            raise _invalid(method, "expected a secure temporary URL")
        return {**out, "temporary_url": value}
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
    return out


def entry_state_get(runtime: Any, entry_id: str, state_hash: str) -> dict:
    method = "getEntryState"
    registry = contracts_for(runtime, method)
    body = {"entryId": entry_id, "hash": state_hash}
    registry.validate(method, body)
    response = runtime.api.read(method, body)
    registry.validate(method, response, response=True)
    if any(response.get(k) != v for k, v in body.items()):
        raise _invalid(method, "state belongs to a different entry or hash")
    return {"ok": True, "entry_id": entry_id, "state_hash": state_hash, "data": response["data"],
            "created_at": response["createdAt"]}


def entry_state_create(runtime: Any, entry_id: str, data: dict) -> dict:
    method = "createEntryState"
    registry = contracts_for(runtime, method)
    contracts_for(runtime, "getEntryState")
    body = {"entryId": entry_id, "data": data}
    registry.validate(method, body)
    response = runtime.api.write(method, body)
    registry.validate(method, response, response=True)
    key = response["hash"]
    try:
        actual = entry_state_get(runtime, entry_id, key)
    except DataLensApiError:
        return {"ok": False, "status": "readback_inconclusive", "entry_id": entry_id, "state_hash": key,
                "next_action": "Call dl_entry_state_get with this hash. Do not create a second state."}
    same = actual["data"] == data
    return {**actual, "ok": same, "readback_verified": same, "status": "completed" if same else "state_mismatch"}
