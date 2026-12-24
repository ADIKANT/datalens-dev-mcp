"""Read-only Enterprise v3 operator check. Never serialize a provider response or exception."""
from __future__ import annotations

import json
import os
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path

from datalens_dev_mcp import __version__
from datalens_dev_mcp.api.budget import read_budget
from datalens_dev_mcp.api.errors import (
    CHART_FETCH_ACTION,
    CHART_FETCH_ERROR,
    CHART_QUERY_RESTRICTIONS,
    SOURCE_ACTIONS,
    DataLensApiError,
    chart_fetch_rejection,
    error_response,
    safe_diagnostic_id,
)
from datalens_dev_mcp.api.evidence import chart_data
from datalens_dev_mcp.api.runtime import DataLensRuntime
from datalens_dev_mcp.config import DataLensConfig
from datalens_dev_mcp.dataset.contracts import validate_provider_dataset
from datalens_dev_mcp.objects.inventory import permission
from datalens_dev_mcp.objects.read import ObjectReadService
from datalens_dev_mcp.objects.relations import EDITOR_SUBTYPES, canonical_object_type
from datalens_dev_mcp.objects.shared import binding_index

_CHARTS = {"editor_chart", "wizard_chart", *EDITOR_SUBTYPES}
_FAMILIES = _CHARTS | {"dataset", "dashboard"}
_REVISIONS = {"expected_saved_revision", "expected_published_revision"}
_SAFE_ERRORS = {
    "authentication_failed", "permission_denied", "credential_invalid", "account_disabled", "key_revoked",
    "license_required", "clock_skew", "token_exchange_failed", "read_budget_exhausted", "invalid_response",
    "identity_mismatch", "schema_mismatch", "not_available_in_installation", "provider_mcp_disabled",
    "chart_request_timeout", "data_limit_exceeded", "source_error", "chart_data_unsupported", "rate_limited",
}


def _distinct(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def _targets(path: str | None, validate: bool, timing: bool) -> dict:
    if path is None and not (validate or timing):
        return {}
    if not path or not Path(path).is_file():
        raise ValueError
    with Path(path).open("rb") as stream:
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_distinct)
    if (not isinstance(data, dict) or data.keys() - {"workbook_id", "shared_connection_id", "objects"}
            or not safe_diagnostic_id(data.get("workbook_id")) or not isinstance(data.get("objects"), list)
            or len(data["objects"]) > 200):
        raise ValueError
    if "shared_connection_id" in data and not safe_diagnostic_id(data["shared_connection_id"]):
        raise ValueError
    if data.get("shared_connection_id") == data["workbook_id"]:
        raise ValueError
    seen, kinds = {data["workbook_id"], data.get("shared_connection_id")}, set()
    for item in data["objects"]:
        if (not isinstance(item, dict) or item.keys() - {"object_id", "object_type"} - _REVISIONS
                or item.get("object_type") not in _FAMILIES or not safe_diagnostic_id(item.get("object_id"))
                or item["object_id"] in seen or any(not safe_diagnostic_id(item[key]) for key in _REVISIONS & item.keys())):
            raise ValueError
        kinds.add(item["object_type"])
        seen.add(item["object_id"])
    if (validate and "dataset" not in kinds) or (timing and not kinds.intersection(_CHARTS)):
        raise ValueError
    return data


def _inspect(reader, workbook, item, entry):
    kind, oid = item["object_type"], item["object_id"]
    saved = None
    for branch in ("saved", "published"):
        result = reader.object_get(kind, oid, branch=branch)
        payload = result["object"]
        row = payload.get("entry", payload)
        revision = result["identity"]["revision_id"]
        if (not result["ok"] or result.get("full_state") is False or not revision
                or row.get("hidden", False) is not False
                or row.get("workbookId", row.get("workbook_id")) != workbook
                or (kind in EDITOR_SUBTYPES and row.get("type") != kind)
                or row.get("revId") != revision or revision != entry[branch + "_revision_id"]):
            raise ValueError
        for key in ("saved", "published"):
            if row.get(key + "Id") != entry[key + "_revision_id"]:
                raise ValueError
        if branch == "saved":
            saved = result
    return saved


def _workbook(runtime, report, manifest, validate, timing):
    reader = ObjectReadService(api=runtime.api, sdk=runtime.sdk)
    workbook = manifest["workbook_id"]
    report["stage"] = "workbook"
    book = reader.object_get("workbook", workbook)
    permission(book["object"], "view", api=runtime.api)
    inventory = reader.workbook_entries(workbook, page_size=200)
    if not inventory["ok"] or not inventory["complete"]:
        raise ValueError
    entries = {row["id"]: row for row in inventory["objects"]}
    for index, item in enumerate(manifest["objects"], 1):
        report.update(stage="membership", index=index)
        entry = entries.get(item["object_id"])
        if (not entry or entry.get("hidden") is not False or entry.get("workbook_id") != workbook
                or entry["object_type"] != canonical_object_type(item["object_type"])):
            raise ValueError
        for branch in ("saved", "published"):
            rev = entry.get(branch + "_revision_id")
            if not rev or item.get("expected_" + branch + "_revision", rev) != rev:
                raise ValueError
    report.pop("index", None)
    if source := manifest.get("shared_connection_id"):
        report["stage"] = "binding"
        bindings = binding_index(runtime, source, workbook, "workbook")
        if bindings.get(workbook) != ("workbook", False):
            raise ValueError
        report["binding_checked"] = True
        report["delegation"] = False

    results = report["objects"] = []
    for index, item in enumerate(manifest["objects"], 1):
        report.update(stage="revisions", index=index)
        entry = entries[item["object_id"]]
        saved = _inspect(reader, workbook, item, entry)
        row = {"index": index, "object_type": item["object_type"], "revisions_checked": True,
               "saved_matches_published": entry["saved_revision_id"] == entry["published_revision_id"]}
        results.append(row)
        if validate and item["object_type"] == "dataset":
            report["stage"] = "validation"
            validation = validate_provider_dataset(runtime.api, saved)
            row["validation"] = validation["validation"]["status"]
            row["ok"] = validation["ok"]
        elif timing and item["object_type"] in _CHARTS:
            report["stage"] = "timing"
            measured = chart_data(runtime, item["object_id"], timing_only=True)
            row.update(ok=measured["ok"], revision_selection="provider_default",
                       visual_verified=False, values_verified=False)
            for key in ("has_params", "sql_query_count_verified"):
                if type(measured.get(key)) is bool:
                    row[key] = measured[key]
            if measured["ok"]:
                row["elapsed_ms"] = measured["elapsed_ms"]
            else:
                row["code"] = _safe_code(measured)
                if row["code"] == "chart_data_unsupported" and measured.get("provider_code") in CHART_QUERY_RESTRICTIONS:
                    row.update(provider_code=measured["provider_code"], next_action="Check dashboard rendering in a browser.")
                elif row["code"] == "source_error":
                    if chart_fetch_rejection(measured.get("method"), measured.get("http_status"), measured.get("provider_code")):
                        row.update(http_status=427, provider_code=CHART_FETCH_ERROR, next_action=CHART_FETCH_ACTION)
                    if (issue := measured.get("source_issue")) in SOURCE_ACTIONS:
                        row.update(source_issue=issue, next_action=SOURCE_ACTIONS[issue])
        else:
            row["ok"] = True
    report.pop("index", None)
    return all(row["ok"] for row in results)


def _safe_code(detail):
    return detail["code"] if detail.get("code") in _SAFE_ERRORS else "check_failed"


def _probe(report, path, validate, timing):
    manifest = _targets(path, validate, timing)
    report["stage"] = "configuration"
    config = DataLensConfig.from_env()
    if (config.installation != "enterprise" or config.api_version != "3" or config.openapi_file
            or config.authentication != "service_account"):
        raise ValueError
    with closing(DataLensRuntime(config)) as runtime, read_budget(config.read_budget_sec):
        report["stage"] = "schema"
        caps = runtime.capabilities
        caps.refresh(force=True)
        report.update(caps.compatibility_summary())
        if caps.status != "verified" or caps.source != "installation" or caps.incompatible:
            return False
        caps.check_credential_exchange()
        report["stage"] = "authentication"
        runtime.probe_auth()
        report.update(auth_checked=True, stage="refresh")
        runtime.refresh_and_probe(allow_browser=False)
        report["refresh_checked"] = True
        passed = not manifest or _workbook(runtime, report, manifest, validate, timing)
        report["stage"] = "complete" if passed else "incomplete"
    return passed


def check_enterprise(path: str | None, validate: bool, timing: bool) -> int:
    report = {"version": __version__, "ok": False, "stage": "targets"}
    try:
        # Provider text, SDK warnings and exception messages are outside the output contract.
        with open(os.devnull, "w") as sink, redirect_stdout(sink), redirect_stderr(sink):
            report["ok"] = _probe(report, path, validate, timing)
    except DataLensApiError as exc:
        report["code"] = _safe_code(error_response(exc))
        if isinstance(exc.http_status, int) and 100 <= exc.http_status <= 599:
            report["http_status"] = exc.http_status
    except Exception:  # noqa: BLE001 - the CLI must not expose SDK, local profile or provider error text
        report["code"] = "check_failed"
    print(json.dumps(report, indent=2))
    if report["stage"] in {"targets", "configuration"}:
        return 2
    return 0 if report["ok"] else 1
