from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from dataclasses import replace
from threading import RLock
from typing import Any

from datalens_dev_mcp.api.auth import refresh_iam_token_with_yc
from datalens_dev_mcp.api.client import DataLensApiClient, Transport
from datalens_dev_mcp.api.discovery import InstallationCapabilities, unavailable
from datalens_dev_mcp.api.enterprise import EnterpriseCredential
from datalens_dev_mcp.api.errors import CredentialRefreshError, DataLensApiError
from datalens_dev_mcp.api.sdk_adapter import SdkAdapter
from datalens_dev_mcp.config import DataLensConfig


class DataLensRuntime:
    """Own one coherent credential, API client, and SDK client set."""

    def __init__(
        self,
        config: DataLensConfig,
        *,
        api_transport: Transport | None = None,
        sdk_client: Any | None = None,
        credential_refresher: Callable[[], str] | None = None,
    ) -> None:
        self.config = config
        self.tenant_features: dict[str, Any] = {}
        self.entry_locks: dict[str, dict] = {}
        self.bucket_links: dict[str, dict] = {}
        self.bucket_lock = RLock()
        self._refresh_failure: DataLensApiError | None = None
        self._credential_refresher = credential_refresher
        self.capabilities = InstallationCapabilities(config, automatic=api_transport is None and sdk_client is None)
        guard = self.capabilities if self.capabilities.automatic or config.openapi_file else None
        self.credential = EnterpriseCredential(config, capabilities=guard) if config.service_account_key_file else None
        token_refresher = self._refresh_credentials if config.refresh_available or self.credential else None
        self.api = DataLensApiClient(config, transport=api_transport, token_refresher=token_refresher,
                                     credential=self.credential, capabilities=guard)
        self.sdk = SdkAdapter(config, client=sdk_client, token_refresher=token_refresher,
                              credential=self.credential, capabilities=guard, api=self.api)

    def _refresh_credentials(self, *, allow_browser: bool = False) -> str:
        if self.credential:
            return self.credential.token(refresh=True)
        if self.config.installation != "yacloud":
            raise unavailable("static_token_refresh_required", "Replace the configured Enterprise static token and reconnect.")
        if self._refresh_failure is not None:
            raise self._refresh_failure
        try:
            token = (self._credential_refresher() if self._credential_refresher else
                     refresh_iam_token_with_yc(yc_binary=self.config.yc_binary, yc_profile=self.config.yc_profile,
                                               impersonate_service_account_id=self.config.yc_impersonate_service_account_id,
                                               allow_browser=allow_browser)).strip()
            if not token or any(character.isspace() for character in token):
                raise CredentialRefreshError("credential_invalid")
        except DataLensApiError as exc:
            # Retain the safe diagnostic across object reads in this runtime.
            # Explicit recovery (or changed credential identity) permits a retry.
            self._refresh_failure = exc
            raise
        self.config.remember_refreshed_token(token)
        original = self.config._configured_token if self.config._configured_token is not None else self.config.iam_token
        self.config = replace(self.config, iam_token=token, credential_source="runtime_refresh", _configured_token=original)
        self.api.config = self.config
        self.sdk.replace_config(self.config)
        return token

    def probe_auth(self) -> dict[str, Any]:
        if not self.credential and not self.config.iam_token and self.config.refresh_available:
            self._refresh_credentials()
        return self.api.read("getWorkbooksList", {"pageSize": 1})

    def refresh_and_probe(self, *, allow_browser: bool = True) -> dict[str, Any]:
        self._refresh_failure = None
        if self.credential and self.api.capabilities:
            # A refresh includes a read probe. Check its contract before requesting a new token.
            self.api.capabilities.require("getWorkbooksList")
        self._refresh_credentials(allow_browser=allow_browser)
        try:
            return self.api.read("getWorkbooksList", {"pageSize": 1}, allow_auth_refresh=False)
        except DataLensApiError as exc:
            if exc.http_status == 401:
                self._refresh_failure = exc
            raise

    def close(self) -> None:
        self.entry_locks.clear()
        with self.bucket_lock:
            self.bucket_links.clear()
        self.tenant_features.clear()
        self.sdk.close()
        self.config.forget_token()
        if self.credential:
            self.credential.close()


class RuntimeRegistry:
    """Bounded process-local runtimes, isolated by credential and API identity."""

    def __init__(self, *, max_entries: int = 8) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be positive")
        self._max_entries = max_entries
        self._lock = RLock()
        self._entries: OrderedDict[tuple[object, ...], DataLensRuntime] = OrderedDict()

    @property
    def size(self) -> int:
        return len(self._entries)

    def peek(self, config: DataLensConfig) -> DataLensRuntime | None:
        with self._lock:
            active = self._entries.get(config.runtime_identity())
            if active is None and self._max_entries == 1 and self._entries:
                self.clear()
            return active

    def get(self, config: DataLensConfig) -> DataLensRuntime:
        with self._lock:
            return self._get(config)

    def _get(self, config: DataLensConfig) -> DataLensRuntime:
        key = config.runtime_identity()
        runtime = self._entries.get(key)
        if runtime is not None:
            self._entries.move_to_end(key)
            return runtime
        runtime = DataLensRuntime(config)
        self._entries[key] = runtime
        if len(self._entries) > self._max_entries:
            _, evicted = self._entries.popitem(last=False)
            evicted.close()
        return runtime

    def clear(self) -> None:
        with self._lock:
            for runtime in self._entries.values():
                runtime.close()
            self._entries.clear()


_RUNTIMES = RuntimeRegistry(max_entries=1)


def peek_runtime(config: DataLensConfig) -> DataLensRuntime | None:
    return _RUNTIMES.peek(config)


def get_runtime(config: DataLensConfig | None = None) -> DataLensRuntime:
    return _RUNTIMES.get(config or DataLensConfig.from_env())
