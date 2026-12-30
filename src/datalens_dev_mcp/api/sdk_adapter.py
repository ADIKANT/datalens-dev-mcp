from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Callable
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import asdict, is_dataclass, replace
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import datalens_sdk
import httpx
from datalens_sdk.errors import DataLensAPIError as SdkApiError
from datalens_sdk.errors import DataLensTransportError as SdkTransportError
from datalens_sdk.http import DEFAULT_RETRY_POLICY, DataLensHTTPClient

from datalens_dev_mcp.api.budget import check_dispatch, current_budget, read_budget
from datalens_dev_mcp.api.client import _data_failure, _retry_after
from datalens_dev_mcp.api.discovery import verified_enterprise_v3
from datalens_dev_mcp.api.errors import (
    DataLensApiError,
    InputContractError,
    UncertainWriteError,
    WritePreconditionError,
    response_diagnostics,
    safe_error_text,
)
from datalens_dev_mcp.api.legacy_documents import (
    PreparedDashboard,
    create_legacy,
    dashboard_payload,
    legacy_write_registry,
    remove_legacy,
    save_legacy,
)
from datalens_dev_mcp.authoring.validation import validate_entry_name, workbook_title
from datalens_dev_mcp.config import DataLensConfig
from datalens_dev_mcp.dashboard.references import dashboard_import
from datalens_dev_mcp.wizard.native import WIZARD_VISUALIZATIONS

SDK_VERSION = "3.4.0"

WIZARD_VARIANTS = WIZARD_VISUALIZATIONS


# The SDK drops the connector discriminator from the final wire patch. Only
# the just-read target can supply it, and only during that exact update.
_active_connector: ContextVar[tuple[str, str] | None] = ContextVar("active_datalens_connector", default=None)
_dataset_parents: ContextVar[dict[str, str | None] | None] = ContextVar("datalens_dataset_parents", default=None)


class _ConfiguredHTTPClient(DataLensHTTPClient):
    """Use the public SDK transport and its sole retry loop with configured limits."""

    def __init__(self, config: DataLensConfig, *, capabilities=None, **kwargs: Any) -> None:
        kwargs.setdefault("api_version", config.api_version)
        if config.ca_bundle and "transport" not in kwargs:
            kwargs["transport"] = httpx.HTTPTransport(verify=config.tls_context(), retries=0)
        super().__init__(**kwargs)
        self.config = config
        self.capabilities = capabilities

    def post_json(self, path, body, *, retry_policy=DEFAULT_RETRY_POLICY, accept_response=None):
        from datalens_dev_mcp.api.schemas import OperationRegistry

        method = path.rsplit("/", 1)[-1]
        registry = None
        if self.capabilities:
            operation = self.capabilities.require(method)
            registry = self.capabilities.registry
            readonly = operation["readonly"]
            if method == "getWorkbook":
                # Permissions are required by the response schema, but returned
                # only when explicitly requested. They are never synthesized.
                body = {**body, "includePermissionsInfo": True}
            connector = None
            if method == "updateConnection":
                binding = _active_connector.get()
                if not binding or body.get("connectionId") != binding[0]:
                    raise InputContractError("Connector update target differs from the verified connection")
                connector = binding[1]
            registry.validate(method, dict(body), connector_type=connector)
        else:
            try:
                readonly = OperationRegistry.load(self.config.installation, self.config.api_version).get(method)["readonly"]
            except KeyError:
                readonly = False
        budget = current_budget.get()
        seconds = budget.check() if budget else self.config.read_budget_sec
        policy = replace(retry_policy, total_timeout=seconds,
                         request_timeout=self.config.request_timeout_sec,
                         connect_timeout=self.config.request_timeout_sec,
                         max_attempts=self.config.read_retries + 1 if readonly else 1)
        try:
            result = super().post_json(path, body, retry_policy=policy, accept_response=accept_response)
            if method == "getDatasetData" and (failure := _data_failure(result, method, 200, {})):
                raise failure
            if registry:
                try:
                    registry.validate_response(method, result, request=dict(body))
                    if method == "getDataset" and verified_enterprise_v3(self.capabilities):
                        # The SDK can issue two HTTP reads to resolve a branch.
                        # Bind both replies to one parent before using either for a recheck.
                        parents = _dataset_parents.get()
                        parent = result.get("workbook_id")
                        if parents is not None and parents.setdefault(body["datasetId"], parent) != parent:
                            raise DataLensApiError("Dataset workbook changed while selecting its revision",
                                                   method=method, remote_code="identity_mismatch",
                                                   stage="response_validation", response_received=True,
                                                   dispatch_state="dispatched")
                except DataLensApiError as exc:
                    if readonly:
                        raise
                    raise UncertainWriteError("SDK received an invalid write acknowledgment. Reconcile before retrying.",
                                              method=method, response_received=True, stage="response_validation") from exc
            return result
        except (SdkTransportError, SdkApiError) as exc:
            exc._datalens_request_diagnostics = _request_diagnostics(body)
            # Classify at this RPC, not the outer SDK operation: a subsequent
            # read can fail to connect after a successful mutation. These HTTPX
            # phases precede request bytes and this mutation has just one attempt.
            if (not readonly and isinstance(exc, SdkTransportError) and exc.attempts == 1
                    and isinstance(exc.__cause__, (httpx.ConnectTimeout, httpx.ConnectError, httpx.PoolTimeout))):
                failure = _provider_error(exc, method)
                failure.dispatch_state = "not_dispatched"
                raise failure from exc
            raise


class _ProviderAuth(httpx.Auth):
    def __init__(self, provider: Any) -> None:
        self.provider = provider

    def auth_flow(self, request):
        request.headers.update(self.provider.get_headers())
        yield request


class _BudgetedStream(httpx.SyncByteStream):
    def __init__(self, response: httpx.Response, budget: Any) -> None:
        self.stream, self.budget = response.stream, budget
        self.method = response.request.url.path.rsplit("/", 1)[-1]
        self.http_status = response.status_code
        self.diagnostics = response_diagnostics(response.headers)

    def __iter__(self):
        for chunk in self.stream:
            try:
                self.budget.check()
            except DataLensApiError as exc:
                exc.dispatch_state = "dispatched"
                exc.response_received = True
                exc.http_status = self.http_status
                exc.stage = "response_read"
                exc.method = self.method
                exc.request_id = self.diagnostics["request_id"]
                exc.trace_id = self.diagnostics["trace_id"]
                raise
            yield chunk

    def close(self) -> None:
        self.stream.close()


class SdkAdapter:
    def __init__(
        self,
        config: DataLensConfig | None = None,
        *,
        client: Any | None = None,
        token_refresher: Callable[[], str] | None = None,
        credential: Any = None,
        capabilities: Any = None,
        api: Any = None,
    ) -> None:
        actual = getattr(datalens_sdk, "__version__", "")
        if actual != SDK_VERSION:
            raise RuntimeError(f"datalens-sdk version mismatch: expected {SDK_VERSION}, got {actual or '<unknown>'}")
        # SDK 3.4.0 logs raw provider message/details (including SQL or HTML).
        # Keep failures in our sanitized tool results; do not duplicate bodies on stderr.
        logging.getLogger("datalens_sdk.http").disabled = True
        self._config = config
        self._client = client
        self._http_client: _ConfiguredHTTPClient | None = None
        self._token_refresher = token_refresher
        self._credential = credential
        self.capabilities = capabilities
        self._api = api
        self._write_dispatches = 0
        self._responses = 0
        self._tracks_dispatch = False

    @property
    def config(self) -> DataLensConfig | None:
        return self._config

    def replace_config(self, config: DataLensConfig) -> None:
        budget = current_budget.get()
        if budget is not None:
            budget.sdk_targets.clear()
        self.close()
        self._config = config
        if self._api is not None:
            self._api.config = config
        self._client = None

    def _sdk_client(self) -> Any:
        if self._client is not None:
            return self._client
        if self._config is None:
            raise RuntimeError("DataLensConfig is required for SDK operations")
        self._config.require_auth()
        if self._config.installation == "enterprise":
            auth = self._credential or datalens_sdk.AuthorizationTokenAuthProvider(token=self._config.iam_token, token_type="Bearer")
            client_type = datalens_sdk.DataLensClientEnterprise
        else:
            auth = datalens_sdk.StaticYCIAMAuthProvider(org_id=self._config.org_id, token=self._config.iam_token)
            client_type = datalens_sdk.DataLensClientYC
        self._http_client = _ConfiguredHTTPClient(
            self._config, installation=self._config.installation, sdk_version=SDK_VERSION, capabilities=self.capabilities,
            auth=_ProviderAuth(auth), base_url=self._config.base_url,
            event_hooks={"request": [self._observe_dispatch], "response": [self._observe_response]},
        )
        self._client = client_type(http_client=self._http_client)
        self._tracks_dispatch = True
        return self._client

    def _observe_response(self, response: httpx.Response) -> None:
        self._responses += 1
        if self.capabilities:
            self.capabilities.observe(response.headers)
        if self._credential and response.status_code == 401:
            self._credential.close()
        self._observe_rate_limit(response)
        # The SDK reads response.content itself. Consume decoded HTTPX chunks
        # under the owned limit before its parser can materialize unbounded JSON.
        limit = self._config.max_response_bytes if self._config else 32 * 1024 * 1024
        content = bytearray()
        try:
            for chunk in response.iter_bytes(chunk_size=min(65536, limit + 1)):
                if len(content) + len(chunk) > limit:
                    raise DataLensApiError("SDK response exceeds configured decoded byte limit",
                                           method=response.request.url.path.rsplit("/", 1)[-1],
                                           remote_code="response_too_large", stage="response_read",
                                           http_status=response.status_code, response_received=True,
                                           dispatch_state="dispatched", **response_diagnostics(response.headers))
                content.extend(chunk)
            # HTTPX read() uses this same cache. Preserve the original response
            # and headers for the pinned SDK instead of decoding JSON twice.
            response._content = bytes(content)
        finally:
            response.close()

    @staticmethod
    def _observe_rate_limit(response: httpx.Response) -> None:
        # SDK 3.4.0 retries 429 before translation with a backoff that ignores
        # Retry-After. Surface it before that loop; do not add another retry owner.
        budget = current_budget.get()
        if budget is not None:
            response.stream = _BudgetedStream(response, budget)
        if response.status_code != 429:
            return
        method = response.request.url.path.rsplit("/", 1)[-1]
        failure = DataLensApiError(
            "DataLens request failed with HTTP 429", method=method, http_status=429,
            response_received=True, stage="provider_response",
            retry_after_sec=_retry_after(response.headers.get("Retry-After")),
            **response_diagnostics(response.headers),
        )
        response.close()
        raise failure

    def _observe_dispatch(self, request: httpx.Request) -> None:
        from datalens_dev_mcp.api.schemas import OperationRegistry

        method = request.url.path.rsplit("/", 1)[-1]
        if self.capabilities:
            self.capabilities.require(method)
            self.capabilities.admit(method)
        try:
            readonly = OperationRegistry.load(self.config.installation, self.config.api_version).get(method)["readonly"]
        except KeyError:
            readonly = False
        remaining = check_dispatch(readonly=readonly)
        if remaining is not None or self._config is not None:
            # HTTPX owns the actual request timeout; the hook also runs for SDK retries.
            timeout = request.extensions.get("timeout") or {}
            limit = self._config.request_timeout_sec if self._config else 30.0
            limit = min(limit, remaining) if remaining is not None else limit
            request.extensions["timeout"] = {key: min(value if value is not None else limit, limit)
                for key, value in {"connect": limit, "read": limit, "write": limit, "pool": limit, **timeout}.items()}
        if not readonly:
            # HTTPX calls request hooks after encoding/auth, just before send.
            self._write_dispatches += 1

    def _mutation_error(self, exc: Exception, method: str, *, effect_started: bool,
                        dispatch_before: int, direct: bool = False) -> Exception:
        count = self._write_dispatches - dispatch_before
        before_dispatch = not effect_started or (self._tracks_dispatch and count == 0 and not direct)
        if isinstance(exc, UncertainWriteError):
            return exc
        if direct and count == 0 and (isinstance(exc, InputContractError)
                                     or getattr(exc, "dispatch_state", None) == "not_dispatched"):
            return exc
        if before_dispatch:
            if isinstance(exc, (InputContractError, WritePreconditionError)):
                return exc
            if isinstance(exc, (ValueError, TypeError, KeyError)):
                return InputContractError(safe_error_text(exc))
            failure = _provider_error(exc, method)
            failure.dispatch_state = "not_dispatched"
            return failure
        if count > 1 or isinstance(exc, (httpx.TransportError, SdkTransportError, ValueError, TypeError)):
            failure = _provider_error(exc, method)
            return UncertainWriteError("SDK mutation may have applied; do not replay", method=failure.method or method,
                                       http_status=failure.http_status, remote_code=failure.remote_code,
                                       response_received=failure.response_received,
                                       retry_after_sec=failure.retry_after_sec,
                                       stage=failure.stage, request_id=failure.request_id, trace_id=failure.trace_id,
                                       provider_diagnostics=failure.provider_diagnostics)
        return _provider_error(exc, method)

    def get_object(
        self,
        object_type: str,
        object_id: str,
        *,
        branch: str = "saved",
        revision_id: str | None = None,
    ) -> dict[str, Any]:
        value = self._get_domain(object_type, object_id, branch=branch, revision_id=revision_id)
        budget = current_budget.get()
        if budget is not None and branch == "saved" and revision_id is None:
            budget.sdk_targets[(_canonical_object_type(object_type), object_id)] = value
        snapshot = _json_object(value)
        if _canonical_object_type(object_type) in {"chart", "wizard_chart", "editor_chart", "ql_chart"}:
            try:
                return _chart_entry(snapshot)
            except (ValueError, TypeError) as exc:
                raise DataLensApiError("Invalid chart response envelope", remote_code="invalid_response",
                                       stage="response_validation", response_received=True,
                                       dispatch_state="dispatched") from exc
        return snapshot

    def _get_domain(
        self,
        object_type: str,
        object_id: str,
        *,
        branch: str = "saved",
        revision_id: str | None = None,
    ) -> Any:
        # Include auth refresh and all SDK attempts in the same logical read.
        with read_budget(self._config.read_budget_sec if self._config else 60):
            token = _dataset_parents.set({}) if object_type == "dataset" else None
            try:
                return self._read_domain(object_type, object_id, branch=branch, revision_id=revision_id)
            finally:
                if token is not None:
                    _dataset_parents.reset(token)

    def _read_domain(self, object_type: str, object_id: str, *, branch: str,
                     revision_id: str | None) -> Any:
        object_type = _canonical_object_type(object_type)
        getter_name = object_type
        if branch not in {"saved", "published"}:
            raise ValueError("branch must be 'saved' or 'published'")
        kwargs: dict[str, Any] = {"by_id": object_id}
        if object_type not in {"workbook", "connection"} and not revision_id:
            kwargs["branch"] = branch
        if revision_id and object_type != "workbook":
            kwargs["rev_id"] = revision_id
        unscoped = None
        auth_refreshed = False
        while True:
            responses_before = self._responses
            try:
                value = getattr(self._sdk_client().get, getter_name)(**kwargs)
                if self.capabilities and object_type not in {"workbook", "connection"}:
                    from datalens_dev_mcp.api.revisions import selected_revision

                    snapshot = _json_object(value)
                    selected_revision(snapshot, branch=branch, object_id=object_id,
                                      revision_id=revision_id, dataset=object_type == "dataset")
                    if object_type == "dataset" and verified_enterprise_v3(self.capabilities):
                        from datalens_dev_mcp.dataset.observed import access_recheck, confirm_access_recheck

                        if unscoped is not None:
                            confirm_access_recheck(unscoped, snapshot)
                        elif scoped := access_recheck(snapshot, object_id, self.capabilities.registry):
                            # Reuse the existing SDK, authorization retry and enclosing read budget.
                            # A 401 on this request must not restart branch selection.
                            unscoped, kwargs = snapshot, scoped
                            continue
                return value
            except SdkApiError as exc:
                if exc.context.status_code == 401 and not auth_refreshed and self._token_refresher is not None:
                    token = self._token_refresher().strip()
                    if not token:
                        raise DataLensApiError(
                            "DataLens token refresh returned no credential",
                            method=f"get:{object_type}",
                        ) from exc
                    if not self._credential and self._config is not None and self._config.iam_token != token:
                        self.replace_config(replace(self._config, iam_token=token, credential_source="runtime_refresh"))
                    auth_refreshed = True
                    continue
                raise _provider_error(exc, f"get:{object_type}") from exc
            except (httpx.TransportError, SdkTransportError) as exc:
                raise _provider_error(exc, f"get:{object_type}") from exc
            except (ValueError, TypeError, KeyError) as exc:
                if self._responses > responses_before:
                    raise DataLensApiError("SDK could not decode the object response", method=f"get:{object_type}",
                                           remote_code="invalid_response", stage="response_validation",
                                           response_received=True, dispatch_state="dispatched") from exc
                raise InputContractError(safe_error_text(exc)) from exc

    def get_dataset_data(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Execute the bounded preview query through the installed v3 DTO."""
        with read_budget(self._config.read_budget_sec if self._config else 60):
            return self._read_dataset_data(payload)

    def _read_dataset_data(self, payload: dict[str, Any]) -> dict[str, Any]:
        auth_refreshed = False
        while True:
            responses_before = self._responses
            try:
                value = self._sdk_client().data.get_dataset_data(
                    dataset_id=payload["datasetId"], columns=payload["columns"],
                    filters=[datalens_sdk.DatasetDataFilter(field=item["guid"], operation=item["operation"].upper(),
                             values=tuple(item.get("values", []))) for item in payload.get("filters", [])],
                    params=[datalens_sdk.DatasetDataParameter(field=item["guid"], value=item["value"])
                            for item in payload.get("params", [])],
                    sort=[datalens_sdk.DatasetDataSort(field=item["guid"], direction=item["direction"])
                          for item in payload.get("sort", [])],
                    limit=payload["limit"], offset=payload.get("offset"),
                )
                return {"schema": [asdict(column) for column in value.schema], "rows": [list(row) for row in value.rows]}
            except SdkApiError as exc:
                if exc.context.status_code == 401 and not auth_refreshed and self._token_refresher is not None:
                    token = self._token_refresher().strip()
                    if not token:
                        raise DataLensApiError("DataLens token refresh returned no credential", method="getDatasetData") from exc
                    if not self._credential and self._config is not None and self._config.iam_token != token:
                        self.replace_config(replace(self._config, iam_token=token, credential_source="runtime_refresh"))
                    auth_refreshed = True
                    continue
                raise _provider_error(exc, "getDatasetData") from exc
            except (httpx.TransportError, SdkTransportError) as exc:
                raise _provider_error(exc, "getDatasetData") from exc
            except (ValueError, TypeError, KeyError) as exc:
                if self._responses > responses_before:
                    raise DataLensApiError("SDK could not decode the Dataset data response", method="getDatasetData",
                                           remote_code="invalid_response", stage="response_validation",
                                           response_received=True, dispatch_state="dispatched") from exc
                raise InputContractError(safe_error_text(exc)) from exc
            except Exception as exc:
                raise _provider_error(exc, "getDatasetData") from exc

    def validate_create_batch(self, drafts: list[dict[str, Any]], destination: dict[str, Any], *,
                              skip_indices: set[int] | None = None) -> list[tuple[int, Exception]]:
        """Check SDK drafts and native imports before any batch write, with scoped field reads.

        Pure validate_drafts remains offline. Here existing Dataset metadata can
        be read; pending Dataset GUIDs come from the batch's own declared fields.
        No build/save/publish is called, and write-time freshness checks still run.
        """
        from datalens_dev_mcp.wizard.authoring import prepare_wizard_create

        datasets: dict[str, Any] = {}
        errors: list[tuple[int, Exception]] = []
        for index, draft in enumerate(drafts):
            if errors and isinstance(errors[-1][1], DataLensApiError) and errors[-1][1].rate_limited:
                break
            if index in (skip_indices or set()):
                continue
            try:
                kind = draft.get("object_type")
                if kind == "dataset" and isinstance(draft.get("snapshot"), dict):
                    from datalens_dev_mcp.dataset.creation import check_create_policies

                    check_create_policies(draft["snapshot"].get("dataset"))
                if legacy_write_registry(self, kind, creating=True) and "snapshot" in draft:
                    raise InputContractError("Legacy creation requires a typed draft. Raw artifacts cannot be converted safely")
                if kind == "wizard_chart" and "wizard" not in draft and isinstance(draft.get("snapshot"), dict):
                    _validate_wizard_snapshot(_chart_entry(draft["snapshot"]), creating=True)
            except (DataLensApiError, InputContractError) as exc:
                errors.append((index, exc))
                continue
            if kind == "dashboard" and "dashboard" not in draft:
                try:
                    _draft_name(draft)
                    prepare_dashboard_import(draft.get("snapshot"), self._registry("createDashboard"),
                                             adaptive_layout=draft.get("adaptive_layout"))
                except (DataLensApiError, InputContractError) as exc:
                    errors.append((index, exc))
                except (ValueError, TypeError, KeyError, AttributeError):
                    errors.append((index, InputContractError("Invalid dashboard snapshot")))
                continue
            if draft.get("object_type") == "ql_chart" and "ql" in draft:
                try:
                    self._prepare_ql(draft, _entry_location(destination))
                except (DataLensApiError, InputContractError) as exc:
                    errors.append((index, exc))
                except (ValueError, TypeError, KeyError):
                    errors.append((index, InputContractError("Invalid QL chart configuration")))
                continue
            if draft.get("object_type") == "connection" and "connection" in draft:
                from datalens_dev_mcp.api.connections import prepare_connection

                try:
                    prepare_connection(draft, _draft_name(draft), _entry_location(destination),
                                       self._registry("createConnection"),
                                       installation=getattr(self._config, "installation", "yacloud"))
                except (DataLensApiError, InputContractError) as exc:
                    errors.append((index, exc))
                except (ValueError, TypeError, KeyError):
                    errors.append((index, InputContractError("Invalid connector configuration")))
                continue
            specification = draft.get("wizard")
            if not isinstance(specification, dict):
                continue
            dataset_ref = specification.get("dataset_id")
            try:
                if isinstance(dataset_ref, dict):
                    ref = dataset_ref["$object_ref"]
                    source = next(item for item in drafts if item.get("client_ref") == ref)
                    fields = (source.get("dataset") or {}).get("fields")
                    if not fields:
                        raise InputContractError("pending Wizard Dataset requires declared dataset.fields for preflight")
                    rows = [{**field, "type": str(field.get("kind") or field.get("type")).upper(),
                             "data_type": field.get("cast") or field.get("data_type")} for field in fields]
                    dataset = datalens_sdk.Dataset(id=ref, result_schema=tuple(rows))
                else:
                    if dataset_ref not in datasets:
                        datasets[dataset_ref] = self._get_domain("dataset", str(dataset_ref))
                    dataset = datasets[dataset_ref]
                prepare_wizard_create(self._sdk_client(), dataset, specification, name=_draft_name(draft),
                                      location=_entry_location(destination), capabilities=self.capabilities)
            except (ValueError, TypeError, KeyError, StopIteration) as exc:
                errors.append((index, InputContractError(f"wizard: {safe_error_text(exc)}")))
            except SdkApiError as exc:
                errors.append((index, _provider_error(exc, "getDataset")))
            except DataLensApiError as exc:
                errors.append((index, exc))
            except (httpx.TransportError, SdkTransportError) as exc:
                errors.append((index, _provider_error(exc, "getDataset")))

        return errors

    def _prepare_ql(self, draft, location):
        from datalens_dev_mcp.authoring.ql import prepare_ql

        if "snapshot" in draft:
            raise InputContractError("Use either ql or a compatible source snapshot")
        registry = self._registry("createQLChart")
        connection = self._get_domain("connection", draft["ql"]["connection_id"])
        return prepare_ql(self._sdk_client(), draft["ql"], name=_draft_name(draft), location=location,
                          registry=registry, connection=connection)

    def _direct_api(self):
        if self._api is None:
            from datalens_dev_mcp.api.client import DataLensApiClient

            if self._config is None:
                raise RuntimeError("DataLensConfig is required for API operations")
            self._api = DataLensApiClient(self._config, credential=self._credential,
                                          token_refresher=self._token_refresher, capabilities=self.capabilities)
        return self._api

    def _registry(self, method):
        from datalens_dev_mcp.api.schemas import OperationRegistry

        if self.capabilities:
            self.capabilities.require(method)
            return self.capabilities.registry
        return OperationRegistry.load(getattr(self._config, "installation", "yacloud"),
                                      "2" if getattr(self._config, "api_version", "3") == "2" else "3")

    def prepare_create(self, draft: dict[str, Any], destination: dict[str, Any]) -> dict[str, Any] | None:
        """Freeze a workbook dashboard's exact SDK payload before dispatch.

        The opaque marker is correlation evidence, not provider idempotency.
        Other object types and folder creates retain their existing contract.
        """
        if draft.get("object_type") != "dashboard" or not destination.get("workbook_id"):
            return None
        from uuid import uuid4

        from datalens_sdk.converter.dashboard import DashboardConverter
        from datalens_sdk.domain.specs.raw_resource import RawCreateSpec

        legacy = legacy_write_registry(self, "dashboard", creating=True)
        if legacy and not isinstance(draft.get("dashboard"), dict):
            raise InputContractError("Legacy dashboard creation requires a typed draft")
        if isinstance(draft.get("dashboard"), dict):
            _, payload = _dashboard_create(self._sdk_client(), draft, destination, registry=self._registry("createDashboard"))
        else:
            snapshot = draft.get("snapshot")
            if not isinstance(snapshot, dict):
                return None
            snapshot = prepare_dashboard_import(snapshot, self._registry("createDashboard"),
                                                adaptive_layout=draft.get("adaptive_layout"))
            payload = DashboardConverter.from_raw_create(RawCreateSpec(
                response_snapshot=snapshot, name=_draft_name(draft), location=_entry_location(destination),
            )).to_payload()
        entry = deepcopy(payload["entry"])
        marker = uuid4().hex
        # Imports get a fresh marker; never reuse the source object's identity.
        entry["meta"] = {**(entry.get("meta") or {}), "datalens_dev_mcp_create_id": marker}
        expected = {"entry": {key: deepcopy(entry[key]) for key in ("data", "meta", "annotation") if key in entry},
                    "name": _draft_name(draft)}
        prepared = {key: deepcopy(value) for key, value in draft.items()
                    if key not in {"dashboard", "adaptive_layout"}}
        if legacy:
            prepared["_prepared"] = PreparedDashboard({"entry": entry})
        else:
            entry["entryId"] = "typed-dashboard-template"
            entry["version"] = 2
            prepared["snapshot"] = {"entry": entry}
        return {"draft": prepared, "expected_readback": expected,
                "recovery": {"kind": "dashboard_meta_v1", "marker": marker,
                             "workbook_id": destination["workbook_id"]}}

    def create(self, draft: dict[str, Any], destination: dict[str, Any]) -> dict[str, Any]:
        """Execute one discriminated draft through the official SDK."""
        requested_type = str(draft.get("object_type") or "")
        if requested_type == "report":
            from datalens_dev_mcp.authoring.reports import create_report

            return create_report(self._direct_api(), self._registry("createReport"), draft,
                                 _draft_name(draft), destination)
        if requested_type == "html_page":
            return self._html_create(draft, destination)
        object_type = _canonical_object_type(requested_type)
        location = _entry_location(destination) if requested_type != "workbook" else None
        name = _draft_name(draft)
        if self._config is not None:
            validate_entry_name(name, object_type, installation=self._config.installation, base_url=self._config.base_url)
        legacy = legacy_write_registry(self, object_type, creating=True)
        if legacy:
            if object_type == "dashboard":
                if isinstance(draft.get("_prepared"), PreparedDashboard):
                    wire = draft["_prepared"].wire
                elif isinstance(draft.get("dashboard"), dict):
                    _, wire = _dashboard_create(self._sdk_client(), draft, destination, registry=legacy)
                else:
                    raise InputContractError("Legacy dashboard creation requires a typed draft")
            else:
                from datalens_dev_mcp.wizard.authoring import prepare_wizard_create

                specification = draft.get("wizard")
                if not isinstance(specification, dict):
                    raise InputContractError("Legacy Wizard creation requires a typed draft")
                dataset = self._get_domain("dataset", str(specification["dataset_id"]))
                _, wire = prepare_wizard_create(self._sdk_client(), dataset, specification, name=name,
                                                 location=location, registry=legacy)
            return create_legacy(self._direct_api(), legacy, object_type, wire)
        expected_readback = None
        direct = False
        effect_started = False
        dispatch_before = self._write_dispatches
        try:
            client = self._sdk_client()
            if requested_type == "workbook":
                collection = datalens_sdk.EntryLocation.collection(destination["collection_id"])
                builder = client.create.workbook(name=name, collection=collection)
                expected_readback = {"title": name, "collectionId": destination.get("collection_id")}
                if "description" in draft:
                    builder.description(draft["description"])
                    expected_readback["description"] = draft["description"]
                effect_started = True
                value = builder.build()
            elif object_type == "wizard_chart" and "wizard" in draft:
                from datalens_dev_mcp.wizard.authoring import prepare_wizard_create

                specification = draft["wizard"]
                if not isinstance(specification, dict):
                    raise ValueError("draft.wizard must be an object")
                dataset = self._get_domain("dataset", str(specification["dataset_id"]))
                client = self._sdk_client()
                builder, payload = prepare_wizard_create(client, dataset, specification, name=name,
                                                         location=location, capabilities=self.capabilities)
                expected_readback = {"data": payload["data"]}
                effect_started = True
                value = builder.build()
            elif object_type == "editor_chart" and isinstance(draft.get("tabs"), dict):
                builder = getattr(client.create.editor_chart, _editor_factory(str(draft.get("variant") or "")))(
                    name=name, location=location
                )
                from datalens_dev_mcp.editor.validation import TAB_FIELDS, allowed_editor_fields, validate_editor_source

                allowed = allowed_editor_fields(str(draft.get("variant") or ""), self._registry("createEditorChart"))
                issues = validate_editor_source(draft["tabs"], variant=str(draft.get("variant") or ""),
                                                activities="activities" in allowed, full=draft["tabs"])
                if issues:
                    raise InputContractError(f"{issues[0]['path']}: {issues[0]['message']}")
                expected_tabs = {}
                for filename, content in draft["tabs"].items():
                    tab = TAB_FIELDS.get(filename)
                    if tab not in allowed:
                        raise InputContractError(f"unsupported tab for selected Editor variant: {filename}")
                    method = getattr(builder, tab, None) if tab else None
                    if not callable(method):
                        raise InputContractError(
                            f"SDK 3.4.0 create carrier does not support {filename}; "
                            "the documented tab is retained in the draft, no create was dispatched")
                    if not isinstance(content, str):
                        raise ValueError(f"Editor tab must contain source text: {filename}")  # noqa: TRY004
                    method(content)
                    expected_tabs[tab] = content
                expected_readback = {"data": expected_tabs}
                effect_started = True
                value = builder.build()
            elif object_type == "ql_chart" and "ql" in draft:
                builder, wire = self._prepare_ql(draft, location)
                expected_readback = {key: val for key, val in wire.items() if key in {"data", "annotation", "name"}}
                effect_started = True
                value = builder.build()
            elif object_type == "connection" and "connection" in draft:
                from datalens_dev_mcp.api.connections import prepare_connection

                snapshot, wire = prepare_connection(draft, name, location, self._registry("createConnection"),
                                                    installation=getattr(self._config, "installation", "yacloud"))
                expected_readback = {key: val for key, val in wire.items() if key != "dir_path"}
                if snapshot is None:
                    direct = True
                    effect_started = True
                    value = self._direct_api().write("createConnection", wire)
                else:
                    builder = client.raw.create.connection(response_snapshot=snapshot, name=name, location=location)
                    effect_started = True
                    value = builder.build()
            elif object_type == "dataset" and isinstance(draft.get("dataset"), dict):
                from datalens_dev_mcp.authoring.typed_graph import dataset_builder

                specification = draft["dataset"]
                connection_id = specification.get("connection_id")
                if not isinstance(connection_id, str) or not connection_id:
                    raise ValueError("typed Dataset requires connection_id")
                connection = self._get_domain("connection", connection_id)
                client = self._sdk_client()
                from datalens_dev_mcp.dataset.creation import validated_dataset_builder

                request = dataset_builder(client, connection, specification, name=name, location=location,
                                          registry=self._registry("createDataset"))
                builder, expected_readback = validated_dataset_builder(
                    client, request, self._direct_api(), self._registry("validateDataset"), self._registry("createDataset"),
                    parameters=specification.get("parameters", []),
                )
                effect_started = True
                value = builder.build()
            elif object_type == "dashboard" and isinstance(draft.get("dashboard"), dict):
                builder, payload = _dashboard_create(client, draft, destination, registry=self._registry("createDashboard"))
                expected_readback = {"entry": {"data": payload["entry"]["data"]}}
                effect_started = True
                value = builder.build()
            else:
                snapshot = draft.get("snapshot")
                if object_type == "connection":
                    from datalens_dev_mcp.api.connections import clean_connection

                    if isinstance(snapshot, dict):
                        snapshot = clean_connection(snapshot)
                if not isinstance(snapshot, dict):
                    raise ValueError("draft.snapshot is required for this object type")
                if object_type == "dashboard":
                    snapshot = prepare_dashboard_import(snapshot, self._registry("createDashboard"),
                                                        adaptive_layout=draft.get("adaptive_layout"))
                    # The SDK uses the source identity to decode an import, but
                    # create assigns a new identity. Verify the fields actually
                    # forwarded by the raw-create converter, not the source ID.
                    entry = snapshot.get("entry", snapshot)
                    expected_readback = {key: entry[key] for key in ("data", "meta", "annotation") if key in entry}
                    expected_readback["name"] = name
                if object_type == "editor_chart":
                    _validate_editor_changes(_chart_entry(snapshot), {"data": {}}, self._registry("createEditorChart"),
                                             method="createEditorChart")
                if object_type == "wizard_chart":
                    _validate_wizard_snapshot(_chart_entry(snapshot), creating=True)
                factory = getattr(client.raw.create, object_type)
                builder = factory(response_snapshot=snapshot, name=name, location=location)
                if object_type == "dataset":
                    from datalens_sdk.converter.dataset import DatasetConverter
                    from datalens_sdk.domain.specs.raw_resource import RawCreateSpec

                    from datalens_dev_mcp.dataset.creation import check_create_policies

                    check_create_policies(snapshot.get("dataset"))
                    # The import identity/revisions decode the template only.
                    # Compare the content actually forwarded by the SDK; the
                    # provider's new target identity is verified separately.
                    payload = DatasetConverter.from_raw_create(
                        RawCreateSpec(response_snapshot=snapshot, name=name, location=location)
                    ).to_payload()
                    expected_readback = {"name": name, "dataset": payload["dataset"]}
                if object_type == "connection":
                    from datalens_sdk.converter.connection import ConnectionConverter
                    from datalens_sdk.domain.specs.raw_resource import RawCreateSpec

                    # Verify fields actually sent, not the import's source id/name.
                    expected_readback = ConnectionConverter.from_raw_create(
                        RawCreateSpec(response_snapshot=snapshot, name=name, location=location), overrides=None,
                        installation=self._config.installation if self._config else "yacloud",
                    ).to_payload()
                effect_started = True
                value = builder.build()
            result = {"object_id": _result_id(value), "object": _json_object(value),
                      "backend": "typed_http" if direct else "official_sdk"}
            if expected_readback is not None:
                result["expected_readback"] = expected_readback
            return result
        except Exception as exc:
            raise self._mutation_error(exc, f"create:{object_type}", effect_started=effect_started, direct=direct,
                                       dispatch_before=dispatch_before) from exc

    def update(self, object_type: str, object_id: str, snapshot: dict[str, Any], *,
               mode: str = "save", expected_connection: dict | None = None) -> dict[str, Any]:
        if mode not in {"save", "publish"} or mode == "publish" and object_type != "dataset":
            raise InputContractError("content publish is supported only for Dataset; other types publish a saved revision")
        if object_type == "report":
            from datalens_dev_mcp.authoring.reports import save_report

            return save_report(self._direct_api(), object_id, snapshot, publish=False)
        if object_type == "html_page":
            return self._html_update(object_id, snapshot, publish=False)
        if object_type == "workbook":
            effect_started = False
            dispatch_before = self._write_dispatches
            try:
                target = self._get_domain("workbook", object_id)
                builder = target.update
                changed = False
                for field in ("name", "description"):
                    if field in snapshot:
                        getattr(builder, field)(snapshot[field])
                        changed = True
                if not changed:
                    raise InputContractError("workbook update supports name and description")
                effect_started = True
                value = builder.execute()
                return {"object_id": object_id, "object": _json_object(value), "backend": "official_sdk"}
            except Exception as exc:
                raise self._mutation_error(exc, "update:workbook", effect_started=effect_started,
                                           dispatch_before=dispatch_before) from exc
        return self._replace(object_type, object_id, snapshot, publish=mode == "publish",
                             expected_connection=expected_connection)

    def publish(self, object_type: str, object_id: str, saved: dict[str, Any]) -> dict[str, Any]:
        if object_type == "report":
            from datalens_dev_mcp.authoring.reports import save_report

            return save_report(self._direct_api(), object_id, saved.get("object") or saved, publish=True)
        if object_type == "html_page":
            return self._html_update(object_id, saved.get("object") or saved, publish=True)
        snapshot = saved.get("object") if isinstance(saved.get("object"), dict) else saved
        return self._replace(object_type, object_id, snapshot, publish=True)

    def delete(self, object_type: str, object_id: str) -> dict[str, Any]:
        legacy = legacy_write_registry(self, object_type, deleting=True)
        if legacy:
            return remove_legacy(self._direct_api(), legacy, object_type, object_id)
        if object_type == "datalens_skill":
            return self._direct_api().write("deleteSkill", {"entryId": object_id})
        if object_type == "report":
            return self._direct_api().write("deleteReport", {"entryId": object_id})
        if object_type == "html_page":
            if self._config is None:
                raise RuntimeError("DataLensConfig is required for HTML operations")
            return self._direct_api().write("deleteHtmlPage", {"entryId": object_id})
        effect_started = False
        dispatch_before = self._write_dispatches
        try:
            budget = current_budget.get()
            target = budget.sdk_targets.pop((_canonical_object_type(object_type), object_id), None) if budget else None
            if target is None:
                target = self._get_domain(_canonical_object_type(object_type), object_id, branch="saved")
            effect_started = True
            target.delete()
            return {"object_id": object_id, "deleted": True, "backend": "official_sdk"}
        except Exception as exc:
            raise self._mutation_error(exc, f"delete:{object_type}", effect_started=effect_started,
                                       dispatch_before=dispatch_before) from exc

    def change_container(self, action: str, body: dict, observed: dict | None) -> dict:
        """Use SDK builders for singular collection and workbook operations with full response snapshots."""
        if action == "create_workbook":
            draft = {"object_type": "workbook", "name": body["title"]}
            if "description" in body:
                draft["description"] = body["description"]
            return self.create(draft, {"collection_id": body["collectionId"]})["object"]
        if action == "update_workbook":
            patch = {"name" if key == "title" else key: body[key] for key in ("title", "description") if key in body}
            return self.update("workbook", body["workbookId"], patch)["object"]
        if action == "delete_workbook":
            self.delete("workbook", body["workbookId"])
            return {"workbookId": body["workbookId"]}
        client = self._sdk_client()
        started = False
        before = self._write_dispatches
        try:
            parent_id = body.get("parentId") if action.endswith("_collection") else body.get("collectionId")
            parent = datalens_sdk.EntryLocation.collection(parent_id) if parent_id else None
            if action == "create_collection":
                builder = client.create.collection(name=body["title"], parent=parent)
                if "description" in body:
                    builder.description(body["description"])
                started = True
                return _json_object(builder.build())
            if action not in {"move_collection", "move_workbook", "update_collection"}:
                raise InputContractError("Unsupported singular container action")
            target = (client.get.workbook(by_id=body["workbookId"]) if action == "move_workbook"
                      else client.get.collection(by_id=body["collectionId"]))
            latest = _json_object(target)
            if any(observed.get(key) != latest.get(key)
                   for key in ("collectionId", "workbookId", "parentId", "title", "updatedAt")):
                raise WritePreconditionError("Container changed since preview")
            if action == "update_collection":
                builder = target.update
                if "title" in body:
                    builder.name(body["title"])
                if "description" in body:
                    builder.description(body["description"])
                started = True
                return _json_object(builder.execute())
            started = True
            return _json_object(target.move(parent, name=body.get("title")))
        except Exception as exc:
            raise self._mutation_error(exc, action, effect_started=started, dispatch_before=before) from exc

    def _html_create(self, draft: dict[str, Any], destination: dict[str, Any]) -> dict[str, Any]:
        from datalens_dev_mcp.maintenance import validate_html_content

        if ("allowedEntryIds" in draft or "links" in draft or
                {"allowedEntryIds", "allowed_entry_ids", "links"} & set(draft.get("snapshot") or {})):
            raise InputContractError("Set HTML dataset access explicitly with draft.allowed_entry_ids only")
        content = draft.get("content", (draft.get("snapshot") or {}).get("content"))
        if not validate_html_content(content)["ok"]:
            raise InputContractError("HTML Page requires bounded UTF-8 content")
        if "allowed_entry_ids" in draft:
            from datalens_dev_mcp.authoring.html_page import create_with_links

            _entry_location(destination)
            return create_with_links(self._direct_api(), self._registry("createHtmlPage"), draft, destination,
                                     _draft_name(draft), content)
        effect_started = False
        dispatch_before = self._write_dispatches
        try:
            builder = self._sdk_client().create.html_page(name=_draft_name(draft), location=_entry_location(destination))
            builder.content(content)
            if "description" in draft:
                builder.description(draft["description"])
            effect_started = True
            value = builder.build()
            return {"object_id": _result_id(value), "object": _json_object(value), "backend": "official_sdk",
                    "provider_warnings": getattr(value, "warnings", ()),
                    "expected_readback": {"content": content, **({"annotation": {"description": draft["description"]}}
                                          if "description" in draft else {})}}
        except Exception as exc:
            raise self._mutation_error(exc, "create:html_page", effect_started=effect_started,
                                       dispatch_before=dispatch_before) from exc

    def html_preview(self, object_id: str, *, branch: str | None = None, revision_id: str | None = None,
                     lang: str | None = None, theme: str | None = None) -> str:
        from datalens_dev_mcp.api.private import secure_delivery_url

        if self.capabilities:
            self.capabilities.require("getHtmlPagePreviewUrl")
        elif self._config and self._config.api_version == "2":
            raise InputContractError("HTML preview URLs are unavailable in the archived v2 contract")
        try:
            options = {"rev_id": revision_id, "branch": branch, "lang": lang, "theme": theme}
            url = self._sdk_client().get.html_page_preview_url(
                by_id=object_id, **{key: value for key, value in options.items() if value is not None})
            if not secure_delivery_url(url):
                raise ValueError("untrusted preview URL")
        except (SdkApiError, SdkTransportError) as exc:
            raise _provider_error(exc, "getHtmlPagePreviewUrl") from exc
        except (ValueError, TypeError) as exc:
            raise DataLensApiError("HTML preview URL is unavailable in this installation", stage="html_preview") from exc
        return url

    def html_content(self, object_id: str, revision_id: str) -> str:
        from datalens_dev_mcp.maintenance import read_html_preview

        url = self.html_preview(object_id, revision_id=revision_id)
        if self._config and self._config.ca_bundle:
            return read_html_preview(url, verify=self._config.tls_context())
        return read_html_preview(url)

    def _html_update(self, object_id: str, snapshot: dict[str, Any], *, publish: bool) -> dict[str, Any]:
        if self._config is None:
            raise RuntimeError("DataLensConfig is required for HTML operations")
        revision = _saved_revision(snapshot)
        if not revision:
            raise WritePreconditionError("HTML Page publication requires the observed saved revision")
        api = self._direct_api()
        from datalens_dev_mcp.authoring.html_page import linked_ids, require_links

        registry = self._registry("updateHtmlPage")
        request = {"entryId": object_id, "branch": "saved"}
        if not publish and "allowedEntryIds" in snapshot:
            require_links(registry, "updateHtmlPage", snapshot["allowedEntryIds"])
            request["includeLinks"] = True
        try:
            latest = api.read("getHtmlPage", request)
        except DataLensApiError as exc:
            exc.dispatch_state = "not_dispatched"
            raise
        if latest.get("entryId") != object_id or _saved_revision(latest) != revision:
            raise WritePreconditionError("HTML Page saved identity/revision changed; re-read before publishing")
        if latest.get("branch", "saved") != "saved":
            raise WritePreconditionError("HTML Page target is not the saved branch")
        if publish:
            payload = {"entryId": object_id, "mode": "publish", "revId": revision}
        else:
            from datalens_dev_mcp.maintenance import validate_html_content

            content = snapshot.get("content")
            if not validate_html_content(content)["ok"]:
                raise InputContractError("HTML Page requires bounded UTF-8 content")
            payload = {"entryId": object_id, "mode": "save", "content": content}
            if "allowedEntryIds" in snapshot:
                if linked_ids(latest) is None or linked_ids(latest) != linked_ids(snapshot):
                    raise WritePreconditionError("HTML page dataset links changed. Re-read the saved page.")
                payload["allowedEntryIds"] = snapshot["allowedEntryIds"]
            if "description" in snapshot:
                payload["annotation"] = {"description": snapshot["description"]}
            elif isinstance(snapshot.get("annotation"), dict) and "description" in snapshot["annotation"]:
                payload["annotation"] = {"description": snapshot["annotation"]["description"]}
        registry.validate("updateHtmlPage", payload)
        result = api.write("updateHtmlPage", payload)
        entry = result.get("entry") if isinstance(result.get("entry"), dict) else result
        return {"object_id": object_id, "object": entry, "backend": "public_api_adapter",
                "provider_warnings": result.get("warnings", []),
                "publication_semantics": "existing_revision" if publish else "new_content_revision"}

    def _replace(self, object_type: str, object_id: str, snapshot: dict[str, Any], *, publish: bool,
                 expected_connection: dict | None = None) -> dict[str, Any]:
        canonical = _canonical_object_type(object_type)
        legacy = legacy_write_registry(self, canonical)
        if legacy:
            return save_legacy(self._direct_api(), legacy, canonical, object_id, snapshot, publish=publish)
        if publish and canonical in {"connection", "workbook"}:
            raise ValueError(f"{canonical} has no publish branch")
        effect_started = False
        direct = False
        dispatch_before = self._write_dispatches
        try:
            target = self._get_domain(canonical, object_id, branch="saved")
            client = self._sdk_client()
            latest = _json_object(target)
            if canonical in {"wizard_chart", "editor_chart", "ql_chart"}:
                latest = _chart_entry(latest)
            # This is a second read after the service merged its patch. Never
            # attach that older snapshot to a newly observed revision. This
            # preflight is not an atomic provider-side CAS guarantee.
            expected_revision = _saved_revision(snapshot)
            if expected_revision:
                observed_revision = _saved_revision(latest)
                if observed_revision != expected_revision:
                    raise WritePreconditionError("saved revision changed during SDK target fetch; re-read before retry")
            from datalens_dev_mcp.objects.relations import object_identity

            for state in (latest, snapshot):
                observed_id, _ = object_identity(state)
                entry = state.get("entry") if isinstance(state.get("entry"), dict) else state
                if observed_id and observed_id != object_id:
                    raise WritePreconditionError("SDK target identity changed; re-read the exact target")
                if canonical not in {"connection", "workbook"} and entry.get("branch", "saved") != "saved":
                    raise WritePreconditionError("SDK target branch changed; re-read the saved target")
            if canonical == "connection":
                from datalens_dev_mcp.api.connections import clean_connection, connection_update_fields

                snapshot = clean_connection(snapshot, current=latest)
                latest = clean_connection(latest, reading=True)
                if expected_connection is not None and latest != expected_connection:
                    raise WritePreconditionError("Connection settings changed. Read the full current connection.")
                fields_to_write = connection_update_fields(latest, snapshot, self._registry("updateConnection"))
            if canonical == "editor_chart":
                _validate_editor_changes(snapshot, latest, self._registry("updateEditorChart"))
            if canonical == "wizard_chart":
                _validate_wizard_snapshot(snapshot)
                if not publish:
                    from datalens_dev_mcp.api.schemas import OperationRegistry
                    from datalens_dev_mcp.wizard.native import validate_native_change

                    if self.capabilities:
                        self.capabilities.require("updateWizardChart")
                    registry = (self.capabilities.registry if self.capabilities else
                                OperationRegistry.load(getattr(self._config, "installation", "yacloud")))

                    def load_fields(dataset_id):
                        dataset = self._get_domain("dataset", dataset_id)
                        return {field["guid"]: field for field in dataset.result_schema}

                    validate_native_change(latest, snapshot, registry, load_fields=load_fields)
            if canonical == "dashboard":
                _validate_dashboard_snapshot(snapshot)
            if publish and canonical in {"dashboard", "wizard_chart", "editor_chart"}:
                if not expected_revision:
                    raise WritePreconditionError("Publish requires an observed saved revision")
                effect_started = True
                value = target.publish_revision(rev_id=expected_revision)
                return {"object_id": object_id, "object": _json_object(value), "backend": "official_sdk",
                        "publication_semantics": "existing_revision"}
            rename_to = None
            if not publish and "name" in snapshot and snapshot["name"] != latest.get("name"):
                old_content = {key: value for key, value in latest.items() if key != "name"}
                new_content = {key: value for key, value in snapshot.items() if key != "name"}
                if not isinstance(snapshot["name"], str) or not snapshot["name"]:
                    raise ValueError("object name must be a nonempty string")
                if self._config is not None:
                    validate_entry_name(snapshot["name"], canonical,
                                        installation=self._config.installation, base_url=self._config.base_url)
                if old_content == new_content:
                    effect_started = True
                    value = target.rename(snapshot["name"])
                    return {"object_id": object_id, "object": _json_object(value), "backend": "official_sdk"}
                rename_to = snapshot["name"]
            if canonical == "connection":
                # SDK derives the connector from this snapshot and strips id
                # and type. Do not copy masks or unrelated provider defaults.
                identity = {key: latest[key] for key in ("name", "key", "type") if key in latest}
                snapshot = {"id": object_id, **identity, **fields_to_write}
            if canonical == "dataset":
                from datalens_dev_mcp.dataset.contracts import dataset_request_content, dataset_workbook_context
                from datalens_dev_mcp.dataset.observed import source_warnings

                if self.capabilities and source_warnings(latest, self.capabilities.registry.schemas):
                    raise WritePreconditionError("Dataset replacement would overwrite an unverified source type")
                # SDK 3.4.0 raw replacement still strips dataset.revision_id.
                # Keep one narrow full-state API v3 adapter with both revision
                # guards; see docs/testing/sdk-v3-compatibility.md.
                content = snapshot.get("dataset")
                observed = latest.get("dataset")
                revision = content.get("revision_id") if isinstance(content, dict) else None
                if (not isinstance(content, dict) or "revision_id" not in content
                        or (revision is not None and (not isinstance(revision, str) or not revision))):
                    raise WritePreconditionError("Dataset update requires the observed dataset.revision_id")
                if (not isinstance(observed, dict) or "revision_id" not in observed
                        or observed["revision_id"] != revision):
                    raise WritePreconditionError("Dataset revision changed during target fetch; re-read before retry")
                # API v3 can explicitly return null for the inner revision.
                # Preserve it, but require the independently checked outer revision;
                # an absent inner field is not equivalent to an observed null.
                if revision is None and not expected_revision:
                    raise WritePreconditionError("Dataset update with null inner revision requires the saved revision")
                if self._config is None:
                    raise RuntimeError("DataLensConfig is required for Dataset update")
                api = self._direct_api()
                if latest.get("workbook_id") != snapshot.get("workbook_id"):
                    raise WritePreconditionError("Dataset workbook changed during target fetch. Read the current Dataset.")
                context = dataset_workbook_context(self._registry("updateDataset"), "updateDataset",
                                                   latest.get("workbook_id"))
                wire = dataset_request_content(api, "updateDataset", content, observed=observed)
                effect_started = True
                direct = True
                value = api.write("updateDataset", {"datasetId": object_id, **context, "data": {
                    "dataset": deepcopy(wire), "mode": "publish" if publish else "save",
                }})
            elif canonical == "connection" and "mode" not in fields_to_write:
                # The public SDK patch builder accepts installed connector
                # types not yet known to the raw-import converter. It reserves
                # mode for publication, so connector mode uses the raw DTO.
                builder = target.update
                for key, new_value in fields_to_write.items():
                    builder.set(key, new_value)
            else:
                builder = getattr(client.raw.replace, canonical)(target=target, response_snapshot=snapshot)
            if canonical == "dataset":
                pass
            elif canonical == "dashboard":
                effect_started = True
                value = builder.execute(publish=publish)
            elif canonical in {"wizard_chart", "editor_chart", "ql_chart"}:
                builder = builder.mode("publish" if publish else "save")
                effect_started = True
                value = builder.execute()
            elif canonical == "connection":
                token = _active_connector.set((object_id, latest["type"]))
                try:
                    effect_started = True
                    value = builder.execute()
                finally:
                    _active_connector.reset(token)
            else:
                effect_started = True
                value = builder.execute()
            if rename_to is not None:
                try:
                    rename_target = value if callable(getattr(value, "rename", None)) else target
                    value = rename_target.rename(rename_to)
                except Exception as exc:
                    # The save already returned. Even a definite rename rejection
                    # is a partial object update, never a safe-to-replay failure.
                    raise UncertainWriteError(
                        "content saved; rename not confirmed; preserve the operation and do not replay", method=f"rename:{canonical}"
                    ) from exc
            return {
                "object_id": _result_id(value) or object_id,
                "object": _json_object(value),
                "backend": "public_api_adapter" if canonical == "dataset" else "official_sdk",
            }
        except Exception as exc:
            raise self._mutation_error(exc, f"replace:{canonical}", effect_started=effect_started,
                                       dispatch_before=dispatch_before, direct=direct) from exc

    def close(self) -> None:
        if self._client is not None and hasattr(self._client, "close"):
            self._client.close()
        if self._http_client is not None:
            self._http_client.close()
            self._http_client = None


def _chart_entry(snapshot: dict[str, Any]) -> dict[str, Any]:
    if "entry" in snapshot:
        if not isinstance(snapshot["entry"], dict):
            raise InputContractError("chart snapshot.entry must be an object")
        entry = dict(snapshot["entry"])
    else:
        entry = dict(snapshot)
    key = entry.get("key")
    if not entry.get("name") and isinstance(key, str) and key.rsplit("/", 1)[-1]:
        entry["name"] = key.rsplit("/", 1)[-1]
    return entry


def _saved_revision(snapshot: dict[str, Any]) -> str | None:
    containers = [snapshot]
    entry = snapshot.get("entry")
    if isinstance(entry, dict):
        containers.append(entry)
    for container in containers:
        for key in ("revId", "rev_id", "savedId", "saved_id"):
            value = container.get(key)
            if isinstance(value, str) and value:
                return value
    return None


def _dashboard_create(client: Any, draft: dict[str, Any], destination: dict[str, Any], *, registry=None) -> tuple[Any, dict[str, Any]]:
    from datalens_sdk.converter.dashboard import DashboardConverter

    from datalens_dev_mcp.authoring.typed_graph import dashboard_builder

    builder = dashboard_builder(client, draft["dashboard"], name=_draft_name(draft), location=_entry_location(destination),
                                registry=registry, adaptive_layout=draft.get("adaptive_layout"))
    payload = getattr(builder, "response_snapshot", None)
    if payload is None:
        payload = DashboardConverter.from_domain_create(builder.to_spec()).to_payload()
    else:
        from datalens_sdk.domain.specs.raw_resource import RawCreateSpec

        raw = RawCreateSpec(response_snapshot=payload, name=_draft_name(draft), location=_entry_location(destination))
        payload = DashboardConverter.from_raw_create(raw).to_payload()
    if registry:
        if registry.get("createDashboard").get("legacy_format"):
            return None, dashboard_payload(payload, registry)
        registry.validate("createDashboard", payload)
    return builder, payload


def prepare_wizard_wire(draft: dict[str, Any], destination: dict[str, Any], *, installation: str, registry=None) -> bytes:
    """Project a concrete v3 Wizard draft from supplied field metadata, without dispatch."""
    from datalens_dev_mcp.api.schemas import OperationRegistry
    from datalens_dev_mcp.wizard.authoring import prepare_wizard_create

    if getattr(datalens_sdk, "__version__", "") != SDK_VERSION:
        raise InputContractError("Installed SDK differs from the supported pin")
    if installation not in {"yacloud", "enterprise"}:
        raise InputContractError("wire preparation requires yacloud or enterprise installation")
    spec = draft["wizard"]
    fields = draft.get("dataset_fields") or (draft.get("bindings") or {}).get("dataset_fields")
    if not fields or not isinstance(spec.get("dataset_id"), str):
        raise InputContractError("Wizard wire preparation requires dataset_fields and a concrete dataset_id")
    registry = registry or OperationRegistry.load(installation)
    if registry.get("createWizardChart").get("legacy_format"):
        raise InputContractError("Wizard wire preview requires a verified v3 contract")
    client_type = datalens_sdk.DataLensClientEnterprise if installation == "enterprise" else datalens_sdk.DataLensClientYC
    with client_type(http_client=object()) as client:
        dataset = datalens_sdk.Dataset(id=spec["dataset_id"], result_schema=tuple(fields))
        _, payload = prepare_wizard_create(
            client, dataset, spec, name=_draft_name(draft),
            location=datalens_sdk.EntryLocation.workbook(destination["workbook_id"]), registry=registry,
        )
    registry.validate("createWizardChart", payload)
    return httpx.Request("POST", "https://example.invalid", json=payload).content


def prepare_dashboard_wire(draft: dict[str, Any], destination: dict[str, Any], *, installation: str, registry=None) -> bytes:
    """Use the create converter and HTTPX JSON encoder, with no transport available."""
    if getattr(datalens_sdk, "__version__", "") != SDK_VERSION:
        raise InputContractError("Installed SDK differs from the supported pin")
    imported = isinstance(draft.get("snapshot"), dict) and draft.get("adaptive_layout") is not None
    if draft.get("object_type") != "dashboard" or not (isinstance(draft.get("dashboard"), dict) or imported):
        raise InputContractError("wire preparation supports concrete typed dashboard drafts only")
    if installation not in {"yacloud", "enterprise"}:
        raise InputContractError("wire preparation requires yacloud or enterprise installation")
    client_type = datalens_sdk.DataLensClientEnterprise if installation == "enterprise" else datalens_sdk.DataLensClientYC
    # Builders and converters cannot dispatch through this sentinel.
    client = client_type(http_client=object())
    from datalens_dev_mcp.api.schemas import OperationRegistry

    registry = registry or OperationRegistry.load(installation)
    if imported and "dashboard" not in draft:
        from datalens_sdk.converter.dashboard import DashboardConverter
        from datalens_sdk.domain.specs.raw_resource import RawCreateSpec

        snapshot = prepare_dashboard_import(draft["snapshot"], registry, adaptive_layout=draft["adaptive_layout"])
        payload = DashboardConverter.from_raw_create(RawCreateSpec(
            response_snapshot=snapshot, name=_draft_name(draft), location=_entry_location(destination),
        )).to_payload()
    else:
        _, payload = _dashboard_create(client, draft, destination, registry=registry)
    return httpx.Request("POST", "https://example.invalid", json=payload).content


def _request_diagnostics(body: Any) -> dict[str, Any]:
    wire = httpx.Request("POST", "https://example.invalid", json=body).content
    return _wire_diagnostics(wire)


def _wire_diagnostics(wire: bytes) -> dict[str, Any]:
    from datalens_dev_mcp import __version__

    return {"request_sha256": hashlib.sha256(wire).hexdigest(), "request_bytes": len(wire),
            "runtime_version": __version__, "sdk_version": SDK_VERSION,
            "observed_at": datetime.now(UTC).isoformat()}


def _allowed_provider_code(value: Any) -> str | None:
    # Known codes only: an identifier-shaped arbitrary value may still be a secret.
    known = {"VALIDATION_ERROR", "INVALID_ARGUMENT", "BAD_REQUEST", "NOT_FOUND", "CONFLICT",
             "INTERNAL_ERROR", "INTERNAL_SERVER_ERROR", "UNAUTHORIZED", "FORBIDDEN", "ENTRY_TYPE_MISMATCH",
             "ERR.DS_API.DB.CH.READONLY_USER", "ERR.DS_API.DB.INDEX_NOT_USED", "ERR.DS_API.DB.EST_EXEC_TOO_LONG"}
    return value if isinstance(value, str) and value in known else None


def _body_diagnostics(response: httpx.Response | None, *, method: str = "") -> dict[str, Any]:
    result: dict[str, Any] = {"body_available": False, "body_status": "unavailable", "redacted": True,
                              "reason": None, "field_path": None}
    if response is None or not response.is_stream_consumed:
        return result
    body = response.content
    content_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
    result.update(body_available=True, body_bytes=len(body), body_sha256=hashlib.sha256(body).hexdigest(),
                  content_type=content_type if content_type in {"application/json", "text/html", "text/plain"} else "other",
                  truncated=len(body) > 65536, body_status="unusable")
    try:
        result.update(_wire_diagnostics(response.request.content))
    except (ValueError, httpx.RequestNotRead):
        pass
    if len(body) > 65536 or content_type != "application/json":
        return result
    try:
        value = json.loads(body)
    except (ValueError, RecursionError):
        return result
    if not isinstance(value, dict):
        return result
    result["body_status"] = "structured_redacted"
    if (method == "getDatasetData" and response.status_code in {400, 422}
            and (failure := _data_failure(value, method, response.status_code, {}))):
        result.update(failure.provider_diagnostics or {})
        result["code"] = failure.remote_code
        return result
    # Only documented-style error envelopes; never recurse into arbitrary details.
    for _ in range(3):
        if isinstance(value.get("error"), dict):
            value = value["error"]
        else:
            break
    code = _allowed_provider_code(value.get("code"))
    result["code"] = code
    result["reason"] = {"VALIDATION_ERROR": "validation", "INVALID_ARGUMENT": "validation",
                        "BAD_REQUEST": "validation", "CONFLICT": "conflict", "NOT_FOUND": "not_found",
                        "UNAUTHORIZED": "authentication", "FORBIDDEN": "permission",
                        "INTERNAL_ERROR": "internal", "INTERNAL_SERVER_ERROR": "internal"}.get(code)
    path = value.get("path")
    allowed = {"entry", "data", "tabs", "items", "layout", "source", "fieldType", "elementType", "fieldName",
               "defaultValue", "required", "meta", "name", "workbookId", "group", "defaults", "id", "type",
               "settings", "connections", "aliases", "params", "mode", "x", "y", "w", "h", "i"}
    if isinstance(path, str) and len(path) <= 240:
        tokens = re.split(r"[./\[\]]+", path)
        if any(tokens) and all(token in allowed or bool(re.fullmatch(r"[0-9]{1,6}", token)) for token in tokens if token):
            result["field_path"] = path
    return result


def _provider_error(exc: Exception, method: str) -> DataLensApiError:
    if isinstance(exc, DataLensApiError):
        return exc
    if isinstance(exc, (httpx.TransportError, SdkTransportError)):
        # SDK 3.4.0 chains the actual HTTPX transport error. Its reason/URL can
        # contain private content: retain only a known class and the RPC basename.
        cause = exc.__cause__ if isinstance(exc, SdkTransportError) else exc
        transport_codes = {
            httpx.ConnectTimeout: ("connect_timeout", "transport_connect"),
            httpx.ReadTimeout: ("read_timeout", "transport_read"),
            httpx.WriteTimeout: ("write_timeout", "transport_write"),
            httpx.PoolTimeout: ("pool_timeout", "transport_pool"),
            httpx.ConnectError: ("connect_error", "transport_connect"),
            httpx.ReadError: ("read_error", "transport_read"),
            httpx.WriteError: ("write_error", "transport_write"),
            httpx.CloseError: ("close_error", "transport_close"),
            httpx.LocalProtocolError: ("local_protocol_error", "transport_protocol"),
            httpx.RemoteProtocolError: ("remote_protocol_error", "transport_protocol"),
            httpx.ProxyError: ("proxy_error", "transport_proxy"),
            httpx.UnsupportedProtocol: ("unsupported_protocol", "transport_protocol"),
        }
        code, stage = transport_codes.get(type(cause), ("transport_error", "transport"))
        if isinstance(exc, SdkTransportError):
            method = urlsplit(exc.url).path.rsplit("/", 1)[-1] or method
        budget = current_budget.get()
        if budget is not None:
            try:
                budget.check()
            except DataLensApiError as stopped:
                return DataLensApiError(str(stopped), method=method, remote_code=stopped.remote_code,
                                        dispatch_state="dispatched", stage=stage,
                                        response_received=False if stage in {"transport_connect", "transport_pool"} else None)
        return DataLensApiError("SDK request failed during transport", method=method,
                               remote_code=code, stage=stage,
                               provider_diagnostics=getattr(exc, "_datalens_request_diagnostics", None),
                               response_received=False if stage in {"transport_connect", "transport_pool"} else None)
    if isinstance(exc, SdkApiError):
        # The SDK message/details can contain SQL, data or an entire HTML body.
        # SDK 3.4.0 chains the HTTPStatusError; context itself has no headers.
        # Read bounded structured diagnostics from the actual response only.
        # Messages, details and business values are never returned.
        cause = exc.__cause__
        headers = (cause.response.headers if isinstance(cause, httpx.HTTPStatusError)
                   and cause.response.status_code == exc.context.status_code else None)
        diagnostics = response_diagnostics(headers)
        body_diagnostics = _body_diagnostics(cause.response if headers is not None else None, method=method)
        body_diagnostics.update(getattr(exc, "_datalens_request_diagnostics", {}))
        provider_method = urlsplit(exc.context.request_url or "").path.rsplit("/", 1)[-1] or method
        return DataLensApiError(
            f"DataLens request failed with HTTP {exc.context.status_code}",
            method=provider_method,
            http_status=exc.context.status_code,
            response_received=True,
            remote_code=body_diagnostics.pop("code", None) or _allowed_provider_code(exc.context.code) or "",
            provider_diagnostics=body_diagnostics,
            stage="provider_response",
            request_id=diagnostics["request_id"] or exc.context.request_id,
            trace_id=diagnostics["trace_id"],
            retry_after_sec=_retry_after(headers.get("Retry-After") if headers is not None else None),
        )
    return DataLensApiError("SDK operation failed without a classified provider response", method=method,
                           response_received=None, stage="sdk_operation")


def _json_object(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    snapshot = getattr(value, "response_snapshot", None)
    if isinstance(snapshot, dict) and snapshot:
        return dict(snapshot)
    raw = getattr(value, "raw", None)
    if isinstance(raw, dict) and raw:
        return dict(raw)
    # A successful updateConnection may acknowledge with {}. This contains
    # no state to compare. Do not deepcopy the SDK operations/client graph.
    if isinstance(snapshot, dict) or isinstance(raw, dict):
        return {}
    if is_dataclass(value):
        from dataclasses import fields

        return {
            field.name: deepcopy(getattr(value, field.name))
            for field in fields(value) if not field.name.startswith("_")
        }
    raise DataLensApiError("SDK returned an unsupported object representation", remote_code="invalid_response",
                           stage="response_validation", response_received=True, dispatch_state="dispatched")


def _canonical_object_type(value: str) -> str:
    from datalens_dev_mcp.objects.relations import canonical_object_type

    canonical = canonical_object_type(value)
    if canonical == "html_page":
        raise InputContractError("html_page reads use the typed API route")
    return canonical


def _entry_location(destination: dict[str, Any]) -> Any:
    values = [
        ("workbook", destination.get("workbook_id")),
        ("collection", destination.get("collection_id")),
        ("path", destination.get("path")),
    ]
    selected = [(kind, str(value)) for kind, value in values if value]
    if len(selected) != 1:
        raise InputContractError("destination must contain exactly one of workbook_id, collection_id or path")
    kind, value = selected[0]
    try:
        return getattr(datalens_sdk.EntryLocation, kind)(value)
    except (ValueError, TypeError) as exc:
        raise InputContractError(safe_error_text(exc)) from exc


def _draft_name(draft: dict[str, Any]) -> str:
    if draft.get("object_type") == "workbook":
        return workbook_title(draft)
    name = str(draft.get("name") or "")
    if not name:
        contract = draft.get("visual_contract") or draft.get("config") or {}
        name = str(((contract.get("object_name") or {}).get("value")) or "") if isinstance(contract, dict) else ""
    if not name:
        raise InputContractError("draft.name or visual_contract.object_name.value is required")
    return name


def _editor_factory(variant: str) -> str:
    mapping = {
        "advanced-chart_node": "advanced_chart",
        "advanced_chart": "advanced_chart",
        "d3_node": "gravity_charts",
        "gravity_charts": "gravity_charts",
        "markdown_node": "markdown",
        "markdown": "markdown",
        "control_node": "selector",
        "selector": "selector",
        "table_node": "table",
        "table": "table",
    }
    if variant not in mapping:
        raise InputContractError(f"unsupported editor variant: {variant}")
    return mapping[variant]


def _result_id(value: Any) -> str:
    direct = getattr(value, "id", None)
    if direct:
        return str(direct)
    raw = _json_object(value)
    return str(raw.get("id") or raw.get("entryId") or raw.get("entry_id") or "")


def _validate_editor_changes(snapshot: dict[str, Any], latest: dict[str, Any], registry=None, *,
                             method="updateEditorChart") -> None:
    """Raw SDK replacement preserves unknown state but does not validate tabs."""
    from datalens_sdk._generated import dto
    from pydantic import TypeAdapter, ValidationError

    from datalens_dev_mcp.editor.validation import allowed_editor_fields

    carriers = {
        "table_node": "TableNodeNodeUpdateDataDTO",
        "d3_node": "D3NodeNodeUpdateDataDTO",
        "markdown_node": "MarkdownNodeNodeUpdateDataDTO",
        "advanced-chart_node": "AdvancedChartNodeNodeUpdateDataDTO",
        "control_node": "ControlNodeNodeUpdateDataDTO",
    }
    carrier = getattr(dto, carriers.get(str(snapshot.get("type")), ""), None)
    if carrier is None:
        raise InputContractError("Unsupported Editor renderer in SDK 3.4.0 installation contract")
    allowed = {field.alias or name: field for name, field in carrier.model_fields.items()}
    documented = allowed_editor_fields(str(snapshot.get("type")), registry, method=method)
    data, previous = snapshot.get("data") or {}, latest.get("data") or {}
    changed_source = {}
    for key, value in data.items():
        if key in previous and previous[key] == value:
            continue
        if key not in documented or (key not in allowed and key != "activities"):
            raise InputContractError(f"Unsupported Editor tab or UI-managed field: {key}; no public SDK setter")
        changed_source[key] = value
        try:
            # Only use the string carrier when the installation advertises
            # activities and the pinned DTO does not declare a setter.
            TypeAdapter(allowed[key].rebuild_annotation() if key in allowed else str).validate_python(value)
        except ValidationError as exc:
            raise InputContractError(f"Editor tab {key} has an invalid value type for its SDK carrier") from exc

    from datalens_dev_mcp.editor.validation import validate_editor_source

    if "activities" in changed_source and not changed_source["activities"] and "prepare" in data:
        changed_source["prepare"] = data["prepare"]
    issues = validate_editor_source({key + ".js": val for key, val in changed_source.items() if key != "meta"},
                                    variant=str(snapshot["type"]), activities="activities" in documented, full=data)
    if issues:
        raise InputContractError(f"{issues[0]['path']}: {issues[0]['message']}")


def prepare_dashboard_import(snapshot: dict, registry, *, adaptive_layout=None) -> dict:
    from datalens_sdk.converter.dashboard import DashboardConverter
    from datalens_sdk.domain.specs.raw_resource import RawCreateSpec

    from datalens_dev_mcp.dashboard.composition import bind_object_references, object_references

    if not isinstance(snapshot, dict):
        raise InputContractError("Dashboard creation requires a typed draft or a complete snapshot")
    if registry.get("createDashboard").get("legacy_format"):
        raise InputContractError("Legacy dashboard creation requires a typed draft")
    _validate_dashboard_snapshot(snapshot, from_artifact=True)
    normalized = dashboard_import(snapshot, registry)
    if adaptive_layout is not None:
        from datalens_dev_mcp.dashboard.adaptive import adapt_dashboard

        adapt_dashboard(normalized.get("entry", normalized)["data"], adaptive_layout, registry)
    # Validate the native document before any earlier draft can be created. Placeholders
    # stand in for pending batch IDs only in this local check and never enter a write.
    raw = RawCreateSpec(
        response_snapshot=normalized, name="Preview", location=datalens_sdk.EntryLocation.workbook("preview")
    )
    payload = DashboardConverter.from_raw_create(raw).to_payload()
    pending = {ref: "pending-" + ref for ref in object_references(payload)}
    registry.validate("createDashboard", bind_object_references(payload, pending) if pending else payload)
    return normalized


def _validate_dashboard_snapshot(snapshot: dict[str, Any], *, from_artifact: bool = False) -> None:
    entry = snapshot.get("entry") if isinstance(snapshot.get("entry"), dict) else snapshot
    version = entry.get("version")
    if (version is not None and version != 2) or (from_artifact and version != 2):
        raise InputContractError(
            "Dashboard snapshot requires document version 2 (36-column layout). "
            "Re-export through API v3 or explicitly migrate the legacy artifact; coordinates are never guessed or scaled."
        )
    from datalens_dev_mcp.dashboard.composition import manual_input_field_types

    for _, path in manual_input_field_types(snapshot):
        raise InputContractError(
            f"{path}: fieldType is not supported for sourceType=manual, elementType=input by SDK 3.4.0; "
            'omit fieldType, e.g. source={"elementType":"input","fieldName":"rate","defaultValue":"50"}'
        )
    data = entry.get("data") or {}
    tabs = data.get("tabs")
    if not isinstance(tabs, list) or not tabs:
        raise InputContractError("Dashboard requires at least one tab")
    for tab in tabs:
        for item in tab.get("layout", []):
            x, width = item.get("x"), item.get("w")
            if type(x) not in (int, float) or type(width) not in (int, float) or x < 0 or width < 1 or x + width > 36:
                raise InputContractError("Dashboard V2 layout must fit its existing 36-column grid")


def _validate_wizard_snapshot(snapshot: dict[str, Any], *, creating: bool = False) -> None:
    data = snapshot.get("data") or {}
    if not isinstance(data, dict):
        raise InputContractError("Wizard snapshot data must be an object")
    if snapshot.get("version", 1) != 1 or "datasetsPartialFields" in data or "datasetsIds" in data:
        raise InputContractError(
            "Legacy Wizard V2 artifact is incompatible with SDK 3.4.0 document V1. "
            "Re-export through API v3 or rebuild with the typed Wizard recipe using exact Dataset GUIDs."
        )
    if creating:
        from datalens_dev_mcp.wizard.roundtrip import validate_layer_ids

        validate_layer_ids(data.get("visualization", {}))
