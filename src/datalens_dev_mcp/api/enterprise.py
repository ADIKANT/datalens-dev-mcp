"""A single short-lived Enterprise credential shared by direct and SDK calls."""
from __future__ import annotations

import hashlib
import json
import math
import threading
import time
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import httpx
import jwt
from datalens_sdk.auth import EnterpriseServiceAccountCredentialsAuthProvider
from datalens_sdk.errors import DataLensConfigurationError

from datalens_dev_mcp.api.discovery import InstallationCapabilities
from datalens_dev_mcp.api.errors import DataLensApiError
from datalens_dev_mcp.config import DataLensConfig


def _failure(code: str, reason: str) -> DataLensApiError:
    return DataLensApiError(reason, method="exchangeServiceAccountToken", remote_code=code,
                            dispatch_state="not_dispatched", stage="enterprise_auth")


class EnterpriseCredential:
    def __init__(self, config: DataLensConfig, *, capabilities: InstallationCapabilities | None = None) -> None:
        self.config = config
        self.capabilities = capabilities
        self.lock = threading.Lock()
        self._token = ""
        self._expiry = 0.0
        self._key_digest = ""
        self._principal = config.service_credentials()["service_account_id"]

    def close(self) -> None:
        with self.lock:
            self._expiry, self._token, self._key_digest = 0.0, "", ""

    def get_headers(self) -> dict[str, str]:
        return {"Authorization": "Bearer " + self.token()}

    def token(self, *, refresh: bool = False) -> str:
        # Collapse a concurrent burst of 401 responses into one exchange.
        previous = self._token
        with self.lock:
            key = self.config.service_credentials()
            if self._principal != key["service_account_id"]:
                raise _failure("scope_mismatch", "Service account changed. Reconnect DataLens before continuing.")
            signature = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()
            now = int(time.time())
            if (self._token and now < self._expiry - 60 and self._key_digest == signature
                    and (not refresh or previous != self._token)):
                return self._token
            # Older releases document bootstrap separately. If the installation
            # declares the operation, its contract also governs refresh and SDK auth.
            if self.capabilities and self.config.api_version == "3":
                self.capabilities.refresh()
                method = "exchangeServiceAccountToken"
                if self.capabilities.state(method) != "not_available_in_installation":
                    self.capabilities.require(method)
            try:
                token = self._exchange(key, now)
                if not isinstance(token, str) or not token or any(c.isspace() for c in token):
                    raise ValueError
                # Expiry only shortens the documented lifetime. Claims never authorize a call.
                expiry = now + 900
                if token.count(".") == 2:
                    claims = jwt.decode(token, options={"verify_signature": False, "verify_exp": False,
                                                       "verify_aud": False})
                    exp = claims.get("exp", expiry)
                    if isinstance(exp, bool) or not isinstance(exp, (int, float)) or not math.isfinite(exp):
                        raise ValueError
                    expiry = min(expiry, exp)
                if expiry <= time.time() + 60:
                    raise _failure("clock_skew", "Access token already expires. Check server and client clocks.")
            except httpx.HTTPStatusError as exc:
                response = exc.response
                try:
                    if abs(parsedate_to_datetime(response.headers.get("date", "")).timestamp() - now) > 120:
                        raise _failure("clock_skew", "Synchronize the Enterprise and client clocks.") from None
                except (ValueError, TypeError, OverflowError):
                    pass
                try:
                    code = str(response.json().get("code", "")).upper()
                except (ValueError, AttributeError):
                    code = ""
                for token_code, reason in {
                    "REVOKED": "key_revoked", "DISABLED": "account_disabled", "EXPIRED": "jwt_expired",
                    "LICENSE": "license_required", "WORKPLACE": "license_required", "SEAT": "license_required",
                }.items():
                    if token_code in code:
                        raise _failure(reason, "Enterprise rejected the service credential. Check " + reason) from None
                reason = {403: "permission_denied", 401: "authentication_failed", 404: "api_unavailable"}.get(
                    response.status_code, "token_exchange_failed")
                raise _failure(reason, f"Enterprise token exchange failed (HTTP {response.status_code}).") from None
            except DataLensApiError:
                raise
            except httpx.HTTPError:
                raise _failure("token_exchange_failed", "Enterprise token exchange unavailable. Check TLS and endpoint.") from None
            except (ValueError, KeyError, TypeError, DataLensConfigurationError, jwt.PyJWTError):
                raise _failure("credential_invalid", "Check the Enterprise RSA key, clocks and token format.") from None
            self._token, self._expiry, self._key_digest = token, expiry, signature
            return token

    def _exchange(self, key: dict[str, str], now: int) -> str:
        cfg = self.config
        if (not urlsplit(cfg.base_url).path and not cfg.ca_bundle and cfg.api_version == "3"
                and cfg.request_timeout_sec == 30):
            provider = EnterpriseServiceAccountCredentialsAuthProvider(
                key_id=key["id"], service_account_id=key["service_account_id"], private_key=key["private_key"],
                base_url=cfg.base_url, jwt_lifetime_seconds=300, token_expiry_margin_seconds=60)
            return provider.get_headers()["Authorization"].removeprefix("Bearer ")
        signed = jwt.encode({"iss": key["service_account_id"], "iat": now, "exp": now + 300}, key["private_key"],
                            algorithm="PS256", headers={"kid": key["id"], "typ": "JWT"})
        response = httpx.post(cfg.base_url + "/rpc/exchangeServiceAccountToken", json={"saToken": signed},
                              headers={"x-dl-api-version": cfg.api_version}, verify=cfg.tls_context(),
                              follow_redirects=False, timeout=cfg.request_timeout_sec)
        response.raise_for_status()
        return response.json()["accessToken"]
