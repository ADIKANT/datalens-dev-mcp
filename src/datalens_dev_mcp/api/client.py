from __future__ import annotations

import json
import math
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import replace
from email.utils import parsedate_to_datetime
from typing import Any, Protocol
from urllib import error, request

from datalens_dev_mcp.api.budget import check_dispatch, current_budget
from datalens_dev_mcp.api.discovery import InstallationCapabilities, unavailable
from datalens_dev_mcp.api.enterprise import EnterpriseCredential
from datalens_dev_mcp.api.errors import (
    CHART_FETCH_ERROR,
    CHART_QUERY_RESTRICTIONS,
    CONNECTION_LIMIT,
    DATA_LIMIT_CODES,
    DataLensApiError,
    InputContractError,
    UncertainWriteError,
    chart_fetch_rejection,
    data_source_issue,
    dataset_error_code,
    public_source_code,
    response_diagnostics,
    system_error_codes,
)
from datalens_dev_mcp.api.policy import BLOCKED_JOB_METHODS, STRICT_METHODS
from datalens_dev_mcp.api.schemas import OperationRegistry, resolve
from datalens_dev_mcp.config import DataLensConfig


def _timeout(exc: BaseException) -> bool:
    return isinstance(exc, TimeoutError) or (isinstance(exc, error.URLError) and isinstance(exc.reason, TimeoutError))


def _chart_timeout(*, response_received: bool = False, **diagnostics: Any) -> DataLensApiError:
    return DataLensApiError(
        "getChartData exceeded the client request timeout", method="getChartData",
        remote_code="chart_request_timeout", response_received=response_received,
        stage="response_read" if response_received else "transport", **diagnostics,
    )


class Transport(Protocol):
    def call(self, method: str, payload: dict[str, Any], headers: Mapping[str, str]) -> dict | list | None: ...


def _retry_after(value: str | None) -> float | None:
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    try:
        if re.fullmatch(r"[0-9]+", value):
            seconds = float(value)
        else:
            seconds = parsedate_to_datetime(value).timestamp() - time.time()
    except (ValueError, TypeError, OverflowError):
        return None
    return max(0.0, seconds) if math.isfinite(seconds) else None


def _connection_limit(item: dict, sources: list, header: float | None) -> tuple[bool, float | None]:
    blocked = [v for v in (item, *sources) if isinstance(v, dict) and v.get("code") == CONNECTION_LIMIT]
    delays = []
    for entry in blocked:
        for obj in (entry, entry.get("details")):
            seconds = obj.get("retry_after") if isinstance(obj, dict) else None
            if isinstance(seconds, str) and re.fullmatch(r"[0-9]{1,10}", seconds):
                seconds = int(seconds)
            if type(seconds) in (int, float) and 0 <= seconds <= 10**10:
                delays.append(seconds)
    if header is not None:
        delays.append(header)
    return bool(blocked), max(delays, default=None)


def _data_failure(value: Any, method: str, status: int, diagnostics: dict,
                  retry_after: float | None = None) -> DataLensApiError | None:
    """Retain positions and machine codes only. Source messages may contain SQL and credentials."""
    if method not in {"getChartData", "getDatasetData"} or not isinstance(value, dict) or "results" in value:
        return None
    if (status in {400, 422, 427, 429} and not value.get("code") and "details" not in value
            and isinstance(value.get("error"), dict)):
        value = value["error"]
    raw_code = value.get("code")
    fetch_failed = chart_fetch_rejection(method, status, raw_code)
    if status == 427 and ("results" in value or not fetch_failed):
        return None
    details = value.get("details")
    reported = details.get("sources", []) if isinstance(details, dict) else []
    sources = reported if isinstance(reported, list) else []
    if not fetch_failed:
        blocked, delay = _connection_limit(value, sources, retry_after)
        if blocked:
            return DataLensApiError("Connection request quota exhausted", method=method, http_status=status,
                                    response_received=True, dispatch_state="dispatched", remote_code=CONNECTION_LIMIT,
                                    retry_after_sec=delay, stage="provider_response", **diagnostics)
    if status == 429:
        return None

    code = CHART_FETCH_ERROR if fetch_failed else public_source_code(raw_code)
    if method == "getChartData" and status == 422 and code in CHART_QUERY_RESTRICTIONS and reported == []:
        return DataLensApiError(CHART_QUERY_RESTRICTIONS[code], method=method, http_status=status,
                                response_received=True, dispatch_state="dispatched", remote_code=code,
                                stage="provider_response", **diagnostics)
    # A generic chart fetch failure identifies no underlying source. Keep explicit nested evidence.
    issue = None if fetch_failed else data_source_issue(value)
    if not sources and status in {400, 422} and raw_code in ("BAD_REQUEST", "INVALID_ARGUMENT", "VALIDATION_ERROR"):
        return None
    if not sources and not (isinstance(raw_code, str) and raw_code) and not (issue and status in {400, 422}):
        return None
    limited = code in DATA_LIMIT_CODES
    issues = {issue} if issue else set()
    safe = []
    for position, source in enumerate(sources[:32]):
        if not isinstance(source, dict):
            continue
        http = source.get("status")
        http = http if type(http) is int and 100 <= http <= 599 else None
        issues.add(data_source_issue(source, http))
        message = {401: "Требуется авторизация источника.", 403: "Нет доступа к источнику.",
                   404: "Проверьте наличие и видимость источника.", 422: "Проверьте параметры и объем выборки.",
                   429: "Превышена частота запросов."}.get(http, "Ошибка при выполнении запроса к источнику.")
        safe.append({"index": position, "code": public_source_code(source.get("code")), "status": http, "message": message})
    public = {"code": code, "sources": safe, "additional_sources": max(0, len(sources) - 32)}
    if (not limited and len(issues) == 1 and None not in issues
            and isinstance(reported, list) and len(safe) == len(reported)):
        public["source_issue"] = issues.pop()
    return DataLensApiError(
        "Provider data limit exceeded" if limited else "Provider data query failed", method=method, http_status=status,
        response_received=True, dispatch_state="dispatched",
        remote_code="data_limit_exceeded" if limited else "source_error", provider_diagnostics=public,
        stage="provider_response", **diagnostics,
    )


class HttpJsonTransport:
    def __init__(self, base_url: str, timeout_sec: float = 30.0, *, max_response_bytes: int = 32 * 1024 * 1024,
                 config: DataLensConfig | None = None, capabilities: InstallationCapabilities | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_sec = timeout_sec
        self.sql_timeout_sec = config.sql_timeout_sec if config else timeout_sec
        self.max_response_bytes = max_response_bytes
        self.capabilities = capabilities
        self.registry = OperationRegistry.load(config.installation if config else "yacloud",
                                               "2" if config and config.api_version == "2" else "3")
        self.context = config.tls_context() if config and config.ca_bundle else None

    def call(self, method: str, payload: dict[str, Any], headers: Mapping[str, str],
             *, deadline: float | None = None) -> dict | list | None:
        try:
            body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
            req = request.Request(f"{self.base_url}/rpc/{method}", data=body, method="POST")
            for key, value in headers.items():
                req.add_unredirected_header(key, value)
        except (ValueError, TypeError, UnicodeError) as exc:
            raise InputContractError("Request could not be encoded before dispatch") from exc
        timeout = self.sql_timeout_sec if method in {"runSqlQuery", "runRawSqlQuery"} else self.timeout_sec
        deadline = deadline if deadline is not None else time.monotonic() + timeout
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise DataLensApiError("Read budget expired before dispatch", method=method,
                                   remote_code="read_budget_exhausted", dispatch_state="not_dispatched")
        response_received, http_status = None, None
        diagnostics = {"request_id": None, "trace_id": None}
        try:
            try:
                registry = self.capabilities.registry if self.capabilities else self.registry
                operation = registry.get(method)
                readonly = operation["readonly"] and not payload.get("s3")
            except KeyError:
                readonly = False
            operation_remaining = check_dispatch(readonly=readonly)
            if operation_remaining is not None:
                remaining = min(remaining, operation_remaining)
                deadline = min(deadline, time.monotonic() + operation_remaining)
            if self.capabilities:
                self.capabilities.admit(method)
            kwargs = {"context": self.context} if self.context is not None else {}
            with request.urlopen(req, timeout=min(timeout, remaining), **kwargs) as response:
                if self.capabilities:
                    self.capabilities.observe(getattr(response, "headers", None))
                if hasattr(response, "geturl") and response.geturl() != req.full_url:
                    raise DataLensApiError("Unexpected API redirect", method=method, remote_code="invalid_response",
                                           stage="response_validation", response_received=True)
                response_received, http_status = True, getattr(response, "status", None)
                diagnostics = response_diagnostics(getattr(response, "headers", None))
                chunks = []
                size = 0
                read = getattr(response, "read1", response.read)
                while True:
                    budget = current_budget.get()
                    if budget is not None:
                        try:
                            budget.check()
                        except DataLensApiError as exc:
                            # This request already crossed dispatch, even if cancellation
                            # prevents consuming its response. A write remains unknown.
                            exc.dispatch_state = "dispatched"
                            exc.response_received = True
                            exc.http_status = getattr(response, "status", None)
                            exc.stage = "response_read"
                            exc.method = method
                            exc.request_id = diagnostics["request_id"]
                            exc.trace_id = diagnostics["trace_id"]
                            raise
                    if time.monotonic() >= deadline:
                        raise DataLensApiError("Response read budget expired", method=method,
                                               remote_code="read_budget_exhausted", response_received=True,
                                               stage="response_read", **diagnostics)
                    chunk = read(min(65536, self.max_response_bytes + 1 - size))
                    size += len(chunk)
                    if size > self.max_response_bytes:
                        raise DataLensApiError(f"{method} response exceeds {self.max_response_bytes} bytes; no state returned",
                                               method=method, remote_code="response_too_large", response_received=True,
                                               stage="response_read", **diagnostics)
                    if not chunk:
                        break
                    chunks.append(chunk)
                raw = b"".join(chunks)
        except error.HTTPError as exc:
            # Read only bounded data-query or validation rejections, never authentication bodies.
            retry_after = _retry_after(exc.headers.get("Retry-After") if exc.headers else None)
            diagnostics = response_diagnostics(exc.headers)
            code = None
            if ((method in {"getChartData", "getDatasetData", "validateDataset"} and exc.code in {400, 422})
                    or (method in {"getChartData", "getDatasetData"} and exc.code == 429)
                    or (method == "getChartData" and exc.code == 427)):
                try:
                    limit = min(65536, self.max_response_bytes)
                    body = exc.read(limit + 1)
                    document = json.loads(body) if len(body) <= limit else None
                    if method == "validateDataset" and isinstance(document, dict):
                        code = dataset_error_code(document.get("code"))
                        if code == "ERR.DS_API.VALIDATION.ERROR" and (reasons := system_error_codes(document)):
                            diagnostics["provider_diagnostics"] = {"system_error_codes": reasons}
                    elif failure := _data_failure(document, method, exc.code, diagnostics, retry_after):
                        raise failure from None
                except (ValueError, TypeError, OSError, RecursionError):
                    pass
                finally:
                    exc.close()
            else:
                exc.close()
            raise DataLensApiError(f"{method} failed with HTTP {exc.code}", method=method, http_status=exc.code,
                                   response_received=True, retry_after_sec=retry_after, remote_code=code or "",
                                   stage="provider_response", **diagnostics) from exc
        except (TimeoutError, ConnectionError, error.URLError) as exc:
            budget = current_budget.get()
            if budget is not None:
                try:
                    budget.check()
                except DataLensApiError as stopped:
                    # A timeout caused by the operation deadline is still a
                    # dispatched request, not a fresh read to retry.
                    raise DataLensApiError(str(stopped), method=method, remote_code=stopped.remote_code,
                                           dispatch_state="dispatched", response_received=response_received,
                                           http_status=http_status,
                                           stage="response_read" if response_received else "transport",
                                           **diagnostics) from exc
            if method == "getChartData" and _timeout(exc):
                raise _chart_timeout(response_received=bool(response_received), http_status=http_status,
                                     **diagnostics) from exc
            raise
        try:
            result = None if not raw.strip() and method in {"deleteDataset", "deleteConnection", "updateConnection"} else json.loads(raw)
        except (ValueError, UnicodeError, RecursionError) as exc:
            raise DataLensApiError(f"{method} returned invalid JSON", method=method, remote_code="invalid_json",
                                   response_received=True, stage="response_decode", **diagnostics) from exc
        if failure := _data_failure(result, method, 200, diagnostics):
            raise failure
        try:
            shape = resolve(registry.get(method)["response_schema"], registry.schemas)
        except KeyError:
            shape = {"type": "object"}
        allowed = shape.get("type")
        if "oneOf" in shape or "anyOf" in shape or "allOf" in shape:
            registry.validate_response(method, result, request=payload)
        elif not ((allowed == "array" and isinstance(result, list))
                  or (allowed == "object" and isinstance(result, dict))
                  or (allowed == "null" and result is None)
                  or (not shape and (isinstance(result, dict) or (result is None and method != "getQLChart")))):
            raise DataLensApiError(f"{method} returned an invalid response shape", method=method,
                                   remote_code="invalid_response", response_received=True,
                                   stage="response_validation", **diagnostics)
        return result


class DataLensApiClient:
    def __init__(self, config: DataLensConfig, *, transport: Transport | None = None,
                 token_refresher: Callable[[], str] | None = None,
                 credential: EnterpriseCredential | None = None,
                 capabilities: InstallationCapabilities | None = None) -> None:
        self.config = config
        self.credential = credential
        self.capabilities = capabilities
        self.transport = transport or HttpJsonTransport(config.base_url, config.request_timeout_sec, config=config,
                                                        capabilities=capabilities, max_response_bytes=config.max_response_bytes)
        self.token_refresher = token_refresher
        self.operation_registry = OperationRegistry.load(config.installation, "2" if config.api_version == "2" else "3")

    def _headers(self, method: str) -> dict[str, str]:
        if self.capabilities:
            self.capabilities.require(method)
        self.config.require_auth()
        token = self.credential.token() if self.credential else self.config.iam_token
        if not token:
            raise DataLensApiError("Access token unavailable", dispatch_state="not_dispatched")
        api_version = self.config.api_version
        headers = {"accept": "application/json", "content-type": "application/json",
                   "authorization": f"Bearer {token}", "x-dl-api-version": api_version}
        if self.config.installation == "yacloud":
            headers["x-dl-org-id"] = self.config.org_id
        return headers

    def _contract(self, method: str, payload: dict, *, readonly: bool) -> OperationRegistry | None:
        if method in BLOCKED_JOB_METHODS:
            raise unavailable("provider_mcp_disabled", "The provider disables these Lakehouse Jobs for MCP.", method)
        # A connected installation must validate all transport envelopes, including
        # older domains whose unit-level stubs supply their own partial responses.
        if not self.capabilities and method not in STRICT_METHODS:
            return None
        if self.capabilities:
            self.capabilities.require(method)
        registry = self.capabilities.registry if self.capabilities else self.operation_registry
        try:
            op = registry.get(method)
        except KeyError:
            raise InputContractError(f"{method} is unavailable in this edition") from None
        # Both screenshots are provider reads unless an S3 upload was explicitly
        # requested. Upload dispatch must use the single-attempt write path.
        upload = "s3_upload" in op["conditional_effects"] and payload.get("s3") is True
        if not op["implemented"] or readonly != (op["readonly"] and not upload):
            raise InputContractError(f"{method} is unavailable for this version or effect")
        registry.validate(method, payload)
        return registry

    def read(self, method: str, payload: dict[str, Any] | None = None, *, allow_auth_refresh: bool = True,
             audit_mode: bool = False) -> dict | list:
        if self.capabilities and method == "getWorkbook":
            payload = {**(payload or {}), "includePermissionsInfo": True}
        contract = self._contract(method, dict(payload or {}), readonly=True)
        audit = {}
        if audit_mode:
            from datalens_dev_mcp.api.audit import audit_header

            if self.capabilities:
                self.capabilities.require(method)
            contract = self.capabilities.registry if self.capabilities else self.operation_registry
            audit = audit_header(contract, method, dict(payload or {}))
        auth_refreshed = False
        transient_attempts = 0
        deadline = time.monotonic() + self.config.read_budget_sec
        budget = current_budget.get()
        if budget is not None:
            deadline = min(deadline, budget.deadline)
        while True:
            if budget is not None:
                budget.check()
            if time.monotonic() >= deadline:
                raise DataLensApiError(f"{method} exhausted its safe read budget", method=method,
                                       remote_code="read_budget_exhausted")
            try:
                headers = {**self._headers(method), **audit}
                if isinstance(self.transport, HttpJsonTransport):
                    result = self.transport.call(method, dict(payload or {}), headers, deadline=deadline)
                else:
                    result = self.transport.call(method, dict(payload or {}), headers)
                if contract:
                    contract.validate_response(method, result, request=payload)
                return result
            except DataLensApiError as exc:
                if (exc.http_status == 401 and allow_auth_refresh and not auth_refreshed
                        and self.token_refresher is not None):
                    token = self.token_refresher().strip()
                    if not token:
                        raise DataLensApiError("DataLens token refresh returned no credential", method=method) from exc
                    if not self.credential and self.config.iam_token != token:
                        self.config = replace(self.config, iam_token=token, credential_source="refreshed")
                    auth_refreshed = True
                    continue
                # A gateway timeout may leave the original chart computation running.
                # Keep its request ID and HTTP status rather than starting it again.
                if exc.remote_code == CONNECTION_LIMIT or method == "getChartData" and exc.http_status == 504:
                    raise
                if exc.dispatch_state == "not_dispatched" or exc.http_status not in {429, 500, 502, 503, 504}:
                    raise
                failure = exc
            except (TimeoutError, ConnectionError, error.URLError) as exc:
                if method == "getChartData" and _timeout(exc):
                    raise _chart_timeout() from exc
                failure = DataLensApiError(f"{method} failed before an HTTP response", method=method,
                                           response_received=False, stage="transport")
                failure.__cause__ = exc
            if transient_attempts >= self.config.read_retries:
                raise failure
            delay = max(min(0.25 * 2 ** transient_attempts, 2.0), failure.retry_after_sec or 0.0)
            # Do not shorten a provider's Retry-After or wait indefinitely.
            if delay > 5.0 or delay >= deadline - time.monotonic():
                raise failure
            time.sleep(delay)
            transient_attempts += 1

    def write(self, method: str, payload: dict[str, Any] | None = None) -> dict | list | None:
        try:
            request_payload = dict(payload or {})
            contract = self._contract(method, request_payload, readonly=False)
            headers = self._headers(method)
        except DataLensApiError as exc:
            exc.dispatch_state = "not_dispatched"
            raise
        except (ValueError, TypeError) as exc:
            raise InputContractError("Invalid request before dispatch") from exc
        try:
            result = self.transport.call(method, request_payload, headers)
            if contract:
                try:
                    contract.validate_response(method, result, request=payload)
                except DataLensApiError as exc:
                    raise UncertainWriteError("Provider accepted the request but returned an unexpected response",
                                              method=method, response_received=True, stage="response_validation") from exc
            return result
        except DataLensApiError as exc:
            if exc.http_status == 401 and self.credential:
                self.credential.close()
            raise
        except InputContractError:
            raise
        except (TimeoutError, ConnectionError, OSError, ValueError, TypeError) as exc:
            raise UncertainWriteError(f"{method} outcome is unknown; preserve the operation and do not replay",
                                       method=method, response_received=False, stage="transport") from exc

    def rpc_readonly(self, method: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.read(method, payload)

    def rpc(self, method: str, payload: dict[str, Any] | None = None, *, readonly: bool = False) -> dict[str, Any]:
        return self.read(method, payload) if readonly else self.write(method, payload)
