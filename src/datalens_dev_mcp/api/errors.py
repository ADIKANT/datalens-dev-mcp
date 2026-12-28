from __future__ import annotations

import math
import re
import uuid
from typing import Any

ERROR_DIAGNOSTIC_FIELDS = ("stage", "method", "http_status", "provider_code", "request_id", "trace_id", "retry_after_sec",
                           "response_received", "provider_diagnostics", "compatibility", "source_issue")


REFERENCED_ENTRY_DENIED = "ERR.DS_API.REFERENCED_ENTRY_ACCESS_DENIED"

CHART_FETCH_ERROR = "ERR.CHARTS.DATA_FETCHING_ERROR"
CONNECTION_LIMIT = "CONNECTION_REQUEST_LIMIT_EXCEEDED"
SYSTEM_ERRORS = {
    "ERR.DS_API.SOURCE_CONFIG.PARAMETER_VALUE_INVALID.SYSTEM_PARAMETER_NOT_SETTABLE":
        "Remove overrides. DataLens supplies the system parameter from the active session.",
    "ERR.DS_API.SOURCE_CONFIG.UNKNOWN_SYSTEM_PARAMETER_TYPE":
        "Check the system parameter name and availability on this installation.",
}


def system_error_codes(document: dict) -> list[str]:
    """Dataset validation can wrap machine errors inside per-field entries."""
    queue = [document]
    found = set()
    while queue:
        value = queue.pop()
        if isinstance(value, dict):
            code = value.get("code")
            if isinstance(code, str) and code in SYSTEM_ERRORS:
                found.add(code)
            queue.extend(value.values())
        elif isinstance(value, list):
            queue.extend(value)
    return sorted(found)


CHART_FETCH_ACTION = (
    "Open the chart's error details in DataLens for the same revision and parameters. "
    "Match the request or trace ID when available. This fetch error alone gives no underlying cause. "
    "For ClickHouse, check authorized logs for ExceptionBeforeStart as well as execution failures. "
    "A parse failure can have no tables or query kind. Keep SQL, parameter values and raw details private."
)

CHART_QUERY_RESTRICTIONS = {
    "CHART_RAW_DATA_REQUIRED": "This Editor chart does not provide the Editor.setRawData output required by getChartData.",
    "UNSUPPORTED_CHART_DATA_VISUALIZATION": "getChartData cannot query this visualization, including a pivot table.",
}


def chart_fetch_rejection(method: str | None, status: int | None, code: Any) -> bool:
    return method == "getChartData" and status == 427 and code == CHART_FETCH_ERROR


# Only these local categories and fixed actions can enter timing-only output.
SOURCE_ACTIONS = {
    "connection": (
        "Ask the authorized operator to check source settings, DNS resolution and network reachability from DataLens. "
        "A connection failure alone does not establish a DNS fault or a SQL timeout. Do not probe infrastructure."
    ),
    "authentication": (
        "The source rejected authentication (for example, a nested 401). Check the connection identity with its owner. "
        "Keep the DataLens API profile unchanged."
    ),
    "permission": (
        "The source denied access (for example, a nested 403). Verify the target, binding and source rights with the "
        "owner. Do not grant access or refresh the API credential."
    ),
    "query_timeout": (
        "The source reported a query execution timeout. Check the SQL workload, filters and range with the owner. "
        "Avoid replaying the unchanged query."
    ),
    "query_estimate": (
        "The execution estimate exceeds the source limit. Inspect the plan before retrying. "
        "The estimate does not measure elapsed time."
    ),
    "query_size_limit": (
        "ClickHouse rejected the SQL text before execution. Compare the full generated SQL byte length with "
        "max_query_size. Check repeated sources and grouping expressions in the affected chart. "
        "Shorten the SQL and verify the same filters and totals before retrying."
    ),
    "memory_limit": (
        "The source reported a memory limit. The cause is unconfirmed. Ask the source owner to compare the query's "
        "peak memory and plan with concurrent requests and background work at the same time. "
        "Keep server limits unchanged and investigate before retrying."
    ),
    "join_using_unsupported": (
        "ClickHouse rejected multiple JOIN clauses with USING in one SELECT. Review explicit ON conditions "
        "and verify the keys, row counts and totals before retrying."
    ),
    "invalid_sql": "Check the SQL dialect and field references with the source owner. Keep SQL and values private.",
    "backend_timeout": "Check the DataLens backend request deadline separately from source execution and client time.",
    "processing_timeout": "Check chart response processing separately from source execution and client time.",
}

_SOURCE_CODES = {
    "ERR.DS_API.DB.SOURCE_CONNECT_ERROR": "connection",
    "ERR.DS_API.DB.AUTHENTICATION_FAILED": "authentication",
    "ERR.DS_API.DB.CHYT.AUTH_FAILED": "authentication",
    "ERR.DS_API.DB.CHYT.TABLE_ACCESS_DENIED": "permission",
    "ERR.DS_API.DB.CHYT.CLIQUE.ACCESS_DENIED": "permission",
    "ERR.DS_API.DB.SOURCE_ERROR.TIMEOUT": "query_timeout",
    "ERR.DS_API.DB.EST_EXEC_TOO_LONG": "query_estimate",
    "ERR.DS_API.DB.MEMORY_LIMIT_EXCEEDED": "memory_limit",
    "ERR.DS_API.DB.INVALID_QUERY": "invalid_sql",
    "ERR.DS_API.DB.CHYT.INVALID_SQL": "invalid_sql",
    "ERR.DS_API.REQUEST_TIMEOUT": "backend_timeout",
    "ERR.CHARTS.RUNTIME_TIMEOUT": "processing_timeout",
}


DATA_LIMIT_CODES = frozenset({
    "CHART_DATA_LIMIT_EXCEEDED", "DATA_LIMIT_EXCEEDED", "ERR.DS_API.ROW_COUNT_LIMIT",
    "ERR.CHARTS.REQUEST_SIZE_LIMIT_EXCEEDED", "ERR.DS_API.DB.CHYT.SUBQ_WEIGHT_LIMIT_EXCEEDED",
})
_PUBLIC_SOURCE_CODES = DATA_LIMIT_CODES.union(_SOURCE_CODES, CHART_QUERY_RESTRICTIONS, {
    "ERR.DB.PERMISSION", "ERR.DS_API.DB.INDEX_NOT_USED", "ERR.DS_API.DB.CH.READONLY_USER",
})


def public_source_code(value: Any) -> str | None:
    return value if isinstance(value, str) and value in _PUBLIC_SOURCE_CODES else None


_QUERY_LIMIT = "Code: 62. DB::Exception: Max query size exceeded"
_MULTIPLE_USING = "Code: 48. DB::Exception: Multiple USING statements are not supported"


def _clickhouse_issue(text: Any) -> str | None:
    # Codes 62 and 48 cover several different failures. Only match a specific
    # signature and never forward the rejected SQL or the query suffix.
    if not isinstance(text, str):
        return None
    if text == _QUERY_LIMIT or text.startswith(_QUERY_LIMIT + " (can be increased with the `max_query_size` setting)"):
        return "query_size_limit"
    if text.startswith("Code: 241. DB::Exception: ") and re.search(
        r"\(MEMORY_LIMIT_EXCEEDED\)(?: \(version [^()\n]+\))?\s*$", text
    ):
        return "memory_limit"
    if text.startswith("Code: 497. DB::Exception: ") and re.search(
        r"\(ACCESS_DENIED\)(?: \(version [^()\n]+\))?\s*$", text
    ):
        return "permission"
    if text == _MULTIPLE_USING or text.startswith(
        (_MULTIPLE_USING + ": While processing ", _MULTIPLE_USING + " (NOT_IMPLEMENTED)")
    ):
        return "join_using_unsupported"
    return None


def data_source_issue(item: dict, status: int | None = None) -> str | None:
    if status in {401, 403}:
        return "authentication" if status == 401 else "permission"
    code = item.get("code")
    issue = _SOURCE_CODES.get(code) if isinstance(code, str) else None
    if issue and code != "ERR.DS_API.DB.INVALID_QUERY":
        return issue
    hints = {_clickhouse_issue(item.get(field)) for field in ("exception", "message")}
    hints.discard(None)
    if item.get("message") == "Data source refused connection":
        hints.add("connection")
    if len(hints) != 1:
        return issue
    hint = hints.pop()
    # Only the explicit size rejection refines a generic syntax error.
    return hint if not issue or hint == "query_size_limit" else issue


def safe_diagnostic_id(value: Any) -> str | None:
    """Only short identifier-shaped provider metadata, never arbitrary response text."""
    return value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", value) else None


def dataset_error_code(value: Any) -> str | None:
    """Validation codes are machine identifiers. Messages, details and arbitrary strings stay private."""
    if isinstance(value, str) and len(value) <= 96 and (
        value == "TITLE_CONFLICT" or re.fullmatch(r"(?:ERR|WARN)\.(?:DS_API|DL_API)(?:\.[A-Z][A-Z0-9_]*)+", value)
    ):
        return value
    return None


def response_diagnostics(headers: Any) -> dict[str, str | None]:
    # Read this allowlist only; do not copy response headers or parse login/error bodies.
    return {"request_id": safe_diagnostic_id(headers.get("x-request-id")) if headers else None,
            "trace_id": safe_diagnostic_id(headers.get("x-trace-id")) if headers else None}


def safe_error_text(error: BaseException) -> str:
    text = str(error) or type(error).__name__
    if re.search(r"(?i)<(?:!doctype\s+html|html|body)\b", text):
        return "Provider returned an HTML response; inspect the configured API endpoint and authentication."
    text = re.sub(r"(?i)bearer\s+[^\s,;\"']+", "Bearer <redacted>", text)
    text = re.sub(
        r"(?i)(DATALENS_IAM_TOKEN|DATALENS_TOKEN|YC_IAM_TOKEN|private_key|privateKey|saToken|accessToken|lockToken|Authorization|x-dl-org-id)\s*[:=]\s*[^\s,;]+",
        r"\1=<redacted>",
        text,
    )
    return text[:600]


class DataLensApiError(RuntimeError):
    """A secret-safe provider or transport error."""

    def __init__(
        self,
        message: str,
        *,
        method: str = "",
        http_status: int | None = None,
        response_received: bool | None = None,
        remote_code: str = "",
        dispatch_state: str | None = None,
        retry_after_sec: float | None = None,
        stage: str = "provider_request",
        request_id: str | None = None,
        trace_id: str | None = None,
        provider_diagnostics: dict[str, Any] | None = None,
        compatibility: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.operation_id: str | None = None
        self.method = safe_diagnostic_id(method)
        self.http_status = http_status
        self.response_received = response_received
        self.remote_code = safe_diagnostic_id(remote_code) or ""
        self.dispatch_state = dispatch_state
        self.retry_after_sec = (
            float(retry_after_sec)
            if isinstance(retry_after_sec, (int, float)) and not isinstance(retry_after_sec, bool)
            and math.isfinite(retry_after_sec) and retry_after_sec >= 0 else None
        )
        self.stage = safe_diagnostic_id(stage)
        self.request_id = safe_diagnostic_id(request_id)
        self.trace_id = safe_diagnostic_id(trace_id)
        self.provider_diagnostics = provider_diagnostics
        self.compatibility = compatibility

    @property
    def rate_limited(self) -> bool:
        """Both cases stop a batch, but only the provider can return an HTTP status."""
        return self.http_status == 429 or self.stage == "local_rate_limit"


class UnsupportedRevisionSelector(DataLensApiError):
    """Data queries can lack selectors available to metadata reads."""

    def __init__(self, method: str, field: str) -> None:
        selector = {"branch": "branch", "revId": "revision_id (revId)"}[field]
        super().__init__(
            f"{method} does not support {selector} on this installation.",
            method=method, remote_code="schema_mismatch", stage="compatibility",
            dispatch_state="not_dispatched",
            compatibility={"reason": "unsupported_revision_selector", "path": "/request_schema/properties/" + field},
        )


class UncertainWriteError(DataLensApiError):
    """A mutation may have applied, including a partial composite effect."""


class ReceiptPersistenceError(UncertainWriteError):
    """Known response evidence retained in memory when its durable write fails."""

    def __init__(self, receipt: dict[str, Any]) -> None:
        super().__init__("Operation receipt could not be persisted; retain this response and reconcile without replay",
                         stage="receipt_storage")
        self.receipt = receipt


class ResponseIdentityError(DataLensApiError):
    """Allowlisted requested/observed identities, never the response payload."""

    def __init__(self, field: str, requested: dict[str, Any], observed: dict[str, Any]) -> None:
        super().__init__(f"Provider response {field} mismatch; re-read the exact target and revision",
                         remote_code="identity_mismatch", stage="response_validation",
                         response_received=True, dispatch_state="dispatched")
        self.identity_evidence = {
            side: {key: safe_diagnostic_id(value) for key, value in identity.items()}
            for side, identity in (("requested", requested), ("observed", observed))
        }


class CredentialRefreshError(DataLensApiError):
    """Allowlisted helper diagnostics, never captured credential output."""

    def __init__(self, code: str, *, exit_status: int | None = None,
                 stage: str = "credential_helper", elapsed_sec: float | None = None) -> None:
        super().__init__(f"Credential refresh: {code}")
        self.code = code
        self.exit_status = exit_status
        self.stage = stage
        self.elapsed_sec = elapsed_sec
        self.diagnostic_id = uuid.uuid4().hex


class DataLensSafetyError(RuntimeError):
    """The requested effect cannot be performed safely with the available evidence."""


class WritePreconditionError(ValueError):
    """An adapter rejected stale or missing revision evidence before transport."""


class InputContractError(ValueError):
    """Invalid input rejected by an owner before any external effect is possible."""


def is_confirmed_rejection(error: BaseException) -> bool:
    """Only explicit request rejection proves that an attempted write was not applied."""
    return (
        isinstance(error, DataLensApiError)
        and not isinstance(error, UncertainWriteError)
        and error.response_received is True
        and error.http_status in {400, 401, 403, 404, 405, 409, 412, 413, 415, 422, 423, 429}
    )


CHART_READ_DEADLINE = (
    "The local DATALENS_READ_BUDGET_SEC for getChartData expired. Wait for the worker to finish. "
    "Verify the revision, parameters and Editor.setRawData. Compare a smaller meaningful selection. "
    "For a measured diagnostic read, allow time for one request plus authentication and response handling. "
    "Changing this deadline cannot fix a gateway timeout."
)


def error_response(error: BaseException, *, effect_possible: bool = False) -> dict[str, Any]:
    """Describe an error by effect evidence, never by exception class alone."""
    status = getattr(error, "http_status", None)
    not_dispatched = (isinstance(error, (InputContractError, DataLensSafetyError, WritePreconditionError))
                      or getattr(error, "dispatch_state", None) == "not_dispatched")
    effect_possible = effect_possible and not not_dispatched
    if not_dispatched and isinstance(error, DataLensApiError) and error.stage in {"compatibility", "enterprise_auth"}:
        code = error.remote_code or "unverified"
        if isinstance(error, UnsupportedRevisionSelector):
            subject = "chart" if error.method == "getChartData" else "Dataset"
            action = (f"{error} No {subject} query was sent. Check savedId and publishedId with dl_object_get. "
                      "Omit the selector only for a separate query of the provider default. "
                      "That query cannot establish a specific revision.")
        elif code == "provider_mcp_disabled" and error.method == "exchangeServiceAccountToken":
            action = ("Token exchange is reserved for the configured Enterprise credential provider. "
                      "Use dl_auth_check to test the profile. Direct invocation is disabled.")
        elif code == "provider_mcp_disabled":
            action = ("The provider disables this MCP command. The blocked operation was not sent. "
                      "Check dl_capabilities for the permitted operations in this installation.")
        elif error.compatibility:
            action = ("Refresh dl_capabilities for this method and check the reported Swagger path. "
                      "The call stopped before dispatch. No permissions were tested by this call.")
        else:
            action = "Check the active connection, credential and selected API contract before continuing."
    elif isinstance(error, InputContractError):
        code = "input_error"
        action = "Correct the stated input contract; the request was rejected before provider dispatch."
    elif isinstance(error, DataLensSafetyError):
        code, action = "safety_precondition_failed", "Resolve the stated local safety precondition before dispatch."
    elif isinstance(error, WritePreconditionError):
        code = "revision_conflict"
        action = "Read the current full target and recompute the patch with fresh revisions before writing."
    elif isinstance(error, UncertainWriteError) or (effect_possible and not is_confirmed_rejection(error)):
        code = "write_outcome_unknown"
        action = "Inspect the existing operation_id and reconcile exact target readback; do not replay the write."
    elif isinstance(error, CredentialRefreshError):
        code = error.code
        action = {
            "credential_helper_launch_failed": "Check the configured helper launch permissions; do not change account.",
            "credential_helper_unavailable": "Check the configured yc executable and its launch permissions, then call dl_auth_refresh.",
            "interactive_login_required": "Use dl_auth_refresh for the existing yc profile's external-browser sign-in and API verification; the user handles any required password or MFA. If yc still requires profile setup, follow its supported same-account login.",
            "credential_refresh_timeout": (
                "The browser-enabled yc attempt timed out. Check whether external-browser sign-in or MFA is pending, and bounded helper/network evidence; do not repeat an unchanged failure."
                if error.stage == "browser_credential_helper" else
                "The noninteractive yc attempt timed out; this alone does not establish a network failure or login requirement. For authorized sign-in use dl_auth_refresh once with its default external-browser recovery."
            ),
            "credential_refresh_failed": "The helper failed without confirmed login evidence. Check its safe exit status and local diagnostics, then call dl_auth_refresh.",
            "credential_invalid": "The helper returned no valid credential. Check the configured helper, then call dl_auth_refresh.",
        }[code]
    elif (isinstance(error, DataLensApiError) and error.method == "getDataset"
          and error.remote_code == REFERENCED_ENTRY_DENIED):
        code = "permission_denied"
        action = ("Verify the Dataset workbook, shared connection binding and effective access. "
                  "Do not save a Dataset with an unresolved source denial.")
    elif (isinstance(error, DataLensApiError) and error.method in ("getChartData", "getDatasetData")
          and error.remote_code == CONNECTION_LIMIT):
        code = "connection_request_limit"
        wait = (f"Wait at least {error.retry_after_sec:g} seconds." if error.retry_after_sec is not None
                else "Check the longest retry_after for this connection and user before retrying.")
        action = ("DataLens rejected a source request against the connection quota. It was not queued. "
                  + wait + " Check concurrent charts, selector lists and previews. Do not change limits automatically.")
    elif (isinstance(error, DataLensApiError) and error.method == "getChartData" and status == 422
          and error.remote_code in CHART_QUERY_RESTRICTIONS):
        code = "chart_data_unsupported"
        action = (CHART_QUERY_RESTRICTIONS[error.remote_code] + " Check the widget in the dashboard in a browser. "
                  "Verify values separately. The source status is unknown.")
    elif (isinstance(error, DataLensApiError) and error.method == "getChartData"
          and error.remote_code in {"chart_request_timeout", "read_budget_exhausted"}):
        code = error.remote_code
        action = CHART_READ_DEADLINE if code == "read_budget_exhausted" else (
            "The local DATALENS_REQUEST_TIMEOUT_SEC expired. A chart query may still be running. "
            "Check the revision and parameters. Avoid replaying an unchanged slow query. "
            "A diagnostic request must fit within DATALENS_READ_BUDGET_SEC."
        )
    elif isinstance(error, DataLensApiError) and status == 504 and error.method == "getChartData":
        code = "provider_error"
        action = (
            "getChartData timed out at the gateway. Keep any available request or trace ID. Verify the selected revision, "
            "parameters and Editor.setRawData output. Try a narrower range only if it answers the question. "
            "Use dl_dataset_preview or a matching native table to check source data separately. "
            "This does not verify the Editor result. Avoid repeating the unchanged query."
        )
    elif isinstance(error, DataLensApiError):
        code = ("rate_limited" if error.rate_limited else
                "identity_mismatch" if error.remote_code == "ENTRY_TYPE_MISMATCH" else
                {401: "authentication_failed", 403: "permission_denied", 404: "not_found",
                 409: "revision_conflict", 412: "revision_conflict", 423: "object_locked"}.get(status))
        code = code or (error.remote_code if error.remote_code in {"identity_mismatch", "response_too_large", "data_limit_exceeded", "source_error", "sensitive_result", "invalid_json", "invalid_response", "read_budget_exhausted", "operation_cancelled", "operation_budget_exhausted", "incomplete_relations"}
                        else "provider_rejected" if is_confirmed_rejection(error) else "provider_error")
        action = {
            "authentication_failed": "The API rejected the credential. Use dl_auth_check and the configured authentication recovery; verify API access before resuming the original read.",
            "permission_denied": "The API denied this scope. Check access to the exact target; a 403 alone does not require login or credential refresh.",
            "not_found": "Check the exact object, branch and visibility. A 404 alone does not prove absence.",
            "object_locked": "Read the latest revision and wait for the owning editor. Do not release another user's lock.",
            "revision_conflict": "Read the current full target, preserve manual changes, then recompute the patch.",
            "provider_rejected": "Correct the rejected request using its reference contract before a new attempt.",
            "rate_limited": (
                "Keep the payload unchanged and reduce request intensity. "
                + (f"Wait at least {error.retry_after_sec:g} seconds before continuing. "
                   if error.retry_after_sec is not None else
                   "Retry-After is unavailable or invalid; this does not mean zero delay. Avoid an immediate retry. ")
                + "Resume only the same safe read within the remaining bounded budget; "
                "if the wait or attempts exceed that budget, defer the read without polling or shortening the wait. "
                "Do not stack retry loops or automatically replay a write; inspect its operation receipt and effect outcome."
            ),
            "provider_error": "Retry the scoped read when the provider is available.",
            "data_limit_exceeded": "Narrow the query or use supported chart pagination. The response is not an empty table.",
            "sensitive_result": "Select only non-secret fields. Do not repeat the unchanged query.",
            "source_error": ("Check each affected source separately. Distinguish connectivity, source access and "
                             "SQL execution before interpreting values."),
            "response_too_large": "Use a smaller page or bounded query. For a required full object, configure a reviewed larger response limit; no truncated state is usable for writes.",
            "invalid_json": "Check the selected API endpoint and response contract; no response body is echoed.",
            "invalid_response": "Check the exact endpoint response contract; incomplete state cannot prove absence.",
            "identity_mismatch": "Compare requested and observed identities; read the exact type, ID, branch and revision before continuing.",
            "read_budget_exhausted": "The bounded read budget expired; resume the exact safe read when the provider is available.",
            "operation_cancelled": "No further dispatch is admitted. Reconcile any previously admitted write by operation_id; cancellation does not prove non-application.",
            "operation_budget_exhausted": "Inspect completed and remaining reads. Incomplete preview cannot authorize deletion; do not automatically repeat the full scan.",
            "incomplete_relations": "Resolve the incomplete API-visible dependency evidence; this preview cannot authorize deletion.",
        }[code]
    elif isinstance(error, (ValueError, TypeError)):
        code, action = "input_error", "Correct the indicated argument using tools/list inputSchema; no provider call is needed."
    else:
        code, action = "internal_error", "Inspect the local failure before continuing."
    result: dict[str, Any] = {"ok": False, "status": code, "code": code,
                              "error": safe_error_text(error), "next_action": action}
    if not_dispatched:
        result.update(dispatch_state="not_dispatched", effect_outcome="not_applied")
    elif effect_possible or isinstance(error, UncertainWriteError):
        result.update(dispatch_state="dispatched", effect_outcome="not_applied" if is_confirmed_rejection(error) else "unknown")
    elif getattr(error, "dispatch_state", None) == "dispatched":
        # A read can cross dispatch too. Preserve that evidence without
        # inventing a mutation outcome for a read-only request.
        result["dispatch_state"] = "dispatched"
    if status is not None:
        result["http_status"] = status
    if isinstance(error, DataLensApiError):
        if safe_diagnostic_id(error.operation_id):
            result["operation_id"] = error.operation_id
        result.update(response_received=error.response_received, stage=error.stage, method=error.method, provider_code=error.remote_code or None,
                      request_id=error.request_id, trace_id=error.trace_id)
        if "SqlQuery" in (error.method or "") and not not_dispatched:
            # Database error messages can include a query, parameter values and source credentials.
            result["error"] = "SQL request failed. Use the status and provider code to check the source."
            result["provider_code"] = safe_diagnostic_id(error.remote_code)
        elif error.provider_diagnostics is not None:
            result["provider_diagnostics"] = error.provider_diagnostics
            if error.method == "validateDataset" and (reasons := error.provider_diagnostics.get("system_error_codes")):
                result["next_action"] = " ".join(SYSTEM_ERRORS[key] for key in reasons if key in SYSTEM_ERRORS)
            if code == "source_error" and error.method in {"getChartData", "getDatasetData"}:
                if chart_fetch_rejection(error.method, status, error.provider_diagnostics.get("code")):
                    result.update(provider_code=CHART_FETCH_ERROR, next_action=CHART_FETCH_ACTION,
                                  visual_verified=False, values_verified=False)
                issue = error.provider_diagnostics.get("source_issue")
                if isinstance(issue, str) and issue in SOURCE_ACTIONS:
                    result.update(source_issue=issue, next_action=SOURCE_ACTIONS[issue])
        if error.compatibility:
            result["compatibility"] = error.compatibility
        if error.retry_after_sec is not None:
            result["retry_after_sec"] = error.retry_after_sec
        guidance = {
            "ERR.DS_API.DB.CH.READONLY_USER":
                "Inspect the connection's readonly contract with its owner. Do not change database settings or permissions automatically.",
            "ERR.DS_API.DB.INDEX_NOT_USED":
                "Inspect predicates and the documented index requirement; narrow the intended query without changing its semantics. Do not disable the database guard.",
            "ERR.DS_API.DB.EST_EXEC_TOO_LONG":
                "Inspect the query plan, active Sources and requested range; reduce unnecessary work with equivalent results. Do not repeat the unchanged expensive query.",
        }.get(error.remote_code)
        if guidance:
            result["provider_guidance"] = guidance
    if code in ("chart_data_unsupported", "connection_request_limit"):
        result.update(visual_verified=False, values_verified=False)
    if isinstance(error, CredentialRefreshError):
        result["diagnostic_id"] = error.diagnostic_id
        result["helper_exit_status"] = error.exit_status
        result["stage"] = error.stage
        result["elapsed_sec"] = error.elapsed_sec
    if isinstance(error, ResponseIdentityError):
        result["identity_evidence"] = error.identity_evidence
    if isinstance(error, ReceiptPersistenceError):
        from datalens_dev_mcp.operation_store import compact_operation
        result.update(compact_operation(error.receipt))
        result.update(ok=False, status="receipt_storage_failed", code="receipt_storage_failed", receipt_persisted=False,
                      next_action="Retain this response's IDs and ACK evidence; durable state is older. Reconcile without replay.")
    return result
