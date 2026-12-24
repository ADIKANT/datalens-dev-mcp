from __future__ import annotations

import hashlib
import json
import os
import re
import ssl
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

# Process-local credentials only. The configured credential is part of the key:
# changing account, endpoint, or the token on disk invalidates the override.
_RUNTIME_TOKENS: dict[tuple[str, ...], str] = {}


def _fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _default_env_file(process: Mapping[str, str]) -> Path | None:
    base = Path(process["XDG_CONFIG_HOME"]).expanduser() if process.get("XDG_CONFIG_HOME") else Path.home() / ".config"
    candidate = base / "datalens-dev-mcp/credentials.env"
    return candidate if candidate.is_file() else None


def _read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


@dataclass(frozen=True)
class DataLensConfig:
    installation: str = "yacloud"
    base_url: str = "https://api.datalens.tech"
    org_id: str = ""
    api_version: str = "3"
    product_version: str | None = None
    schema_url: str = field(default="", repr=False)
    openapi_file: str = field(default="", repr=False)
    ca_bundle: str = field(default="", repr=False)
    service_account_key_file: str = field(default="", repr=False)
    configuration_id: str = field(default="", repr=False)
    principal_id: str = field(default="", repr=False)
    tenant_id: str = field(default="", repr=False)
    secret_dir: str = field(default="", repr=False)
    sql_timeout_sec: float = 120.0
    iam_token: str = field(default="", repr=False)
    request_timeout_sec: float = 30.0
    read_retries: int = 2
    read_budget_sec: float = 60.0
    operation_budget_sec: float = 120.0
    max_response_bytes: int = 32 * 1024 * 1024
    yc_binary: str = "yc"
    yc_profile: str = ""
    yc_impersonate_service_account_id: str = field(default="", repr=False)
    setting_sources: dict[str, str] = field(default_factory=dict, compare=False)
    credential_source: str = "explicit"
    refresh_available: bool = False
    _configured_token: str | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        import math

        if (not math.isfinite(self.request_timeout_sec) or not 0 < self.request_timeout_sec <= 300
                or not math.isfinite(self.read_budget_sec) or not 0 < self.read_budget_sec <= 300
                or not math.isfinite(self.operation_budget_sec) or not 0 < self.operation_budget_sec <= 180
                or not 0 <= self.read_retries <= 5
                or not 1024 <= self.max_response_bytes <= 256 * 1024 * 1024):
            raise ValueError("Invalid bounded read timeout, retries, budget or response limit")
        if self.installation not in {"yacloud", "enterprise"}:
            raise ValueError("DATALENS_INSTALLATION must be yacloud or enterprise")
        url = urlsplit(self.base_url)
        loopback = url.scheme == "http" and url.hostname in {"127.0.0.1", "::1", "localhost"}
        if ((url.scheme != "https" and not loopback) or not url.hostname or url.username is not None or url.password is not None
                or url.query or url.fragment or "\\" in self.base_url or ".." in url.path.split("/")
                or any(c.isspace() for c in self.base_url)):
            raise ValueError("DATALENS_API_BASE_URL requires an absolute HTTPS endpoint without credentials or query")
        base = urlunsplit((url.scheme, url.netloc.lower().removesuffix(":443"), url.path.rstrip("/"), "", ""))
        object.__setattr__(self, "base_url", base)
        if not re.fullmatch(r"[1-9][0-9]?", self.api_version):
            raise ValueError("DATALENS_API_VERSION must be a positive numeric version")
        if self.product_version and not re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", self.product_version):
            raise ValueError("DATALENS_ENTERPRISE_VERSION must be a product version")
        if self.openapi_file and self.schema_url:
            raise ValueError("Use only one of DATALENS_SCHEMA_URL and DATALENS_OPENAPI_FILE")
        if self.schema_url:
            schema = urlsplit(self.schema_url)
            if (schema.scheme != url.scheme or schema.netloc.lower() != url.netloc.lower()
                    or schema.query or schema.fragment or schema.username is not None or "\\" in self.schema_url):
                raise ValueError("DATALENS_SCHEMA_URL must be on the active installation's HTTPS origin")
        if not 1 <= self.sql_timeout_sec <= 1800:
            raise ValueError("Invalid SQL timeout")
        if self.installation == "enterprise" and url.hostname == "api.datalens.tech":
            raise ValueError("Enterprise requires its explicit API endpoint; cloud fallback is disabled")
        if self.installation == "enterprise":
            if self.refresh_available and not self.service_account_key_file:
                raise ValueError("YC IAM refresh is unavailable for Enterprise; configure its deployment credential")
            if self.service_account_key_file and self.iam_token:
                raise ValueError("Enterprise requires exactly one of DATALENS_TOKEN and DATALENS_SERVICE_ACCOUNT_KEY_FILE")
        elif self.service_account_key_file:
            raise ValueError("Enterprise service account keys cannot authenticate Cloud")

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        env_file: str | Path | None = None,
    ) -> DataLensConfig:
        process = dict(os.environ if env is None else env)
        configured_file = env_file or process.get("DATALENS_ENV_FILE")
        if not configured_file and (env is None or "XDG_CONFIG_HOME" in process):
            configured_file = _default_env_file(process)
        try:
            file_values = _read_env_file(Path(configured_file).expanduser()) if configured_file else {}
        except (OSError, UnicodeError):
            raise ValueError("Cannot read DATALENS_ENV_FILE") from None
        # An explicitly selected connection file is an isolation boundary.
        if configured_file and "DATALENS_INSTALLATION" in file_values:
            process = {k: v for k, v in process.items() if not k.startswith(("DATALENS_", "YC_IAM_TOKEN"))}
        elif "DATALENS_INSTALLATION" in process and process["DATALENS_INSTALLATION"] != "yacloud" and not (
            env_file or process.get("DATALENS_ENV_FILE")
        ):
            file_values = {}
        values = {**process, **file_values}
        installation = values.get("DATALENS_INSTALLATION", "yacloud").strip().lower()
        token = (values.get("DATALENS_TOKEN") or "") if installation == "enterprise" else (
            values.get("DATALENS_IAM_TOKEN") or values.get("YC_IAM_TOKEN") or ""
        )
        token_key = "DATALENS_TOKEN" if installation == "enterprise" else (
            "DATALENS_IAM_TOKEN" if values.get("DATALENS_IAM_TOKEN") else "YC_IAM_TOKEN")
        def source_of(key: str) -> str:
            return "env_file" if key in file_values else "process_env" if key in process else "none"
        source = source_of(token_key) if token else "none"
        profile = values.get("DATALENS_YC_PROFILE", "").strip()
        impersonate = values.get("DATALENS_YC_IMPERSONATE_SERVICE_ACCOUNT_ID", "").strip()
        refresh = values.get("DATALENS_ENABLE_TOKEN_REFRESH_ON_401", "").strip().lower() in {"1", "true", "yes"}
        base_url = (values.get("DATALENS_API_BASE_URL") or "https://api.datalens.tech").rstrip("/")
        org_id = values.get("DATALENS_ORG_ID", "").strip()
        configured_token = token.strip()
        key_file = values.get("DATALENS_SERVICE_ACCOUNT_KEY_FILE", "").strip()
        if installation == "enterprise":
            if bool(key_file) == bool(configured_token):
                raise ValueError("Enterprise requires exactly one of DATALENS_TOKEN and DATALENS_SERVICE_ACCOUNT_KEY_FILE")
            if key_file:
                source = source_of("DATALENS_SERVICE_ACCOUNT_KEY_FILE")
            org_id = profile = impersonate = ""
            refresh = bool(key_file)
        version = values.get("DATALENS_API_VERSION", "3").strip()
        # Older auto-discovered credentials.env files included an ignored v1 setting.
        # These releases always sent v3. Never override an explicitly selected file or version.
        legacy_version = (installation == "yacloud" and version == "1" and not env_file
                          and not (env or os.environ).get("DATALENS_ENV_FILE")
                          and not (env or os.environ).get("DATALENS_API_VERSION")
                          and file_values.get("DATALENS_API_VERSION") == "1")
        if legacy_version:
            version = "3"
        configuration_id = _fingerprint(str(Path(configured_file).expanduser().resolve()) if configured_file else "env")
        config = cls(
            installation=installation,
            base_url=base_url,
            org_id=org_id,
            iam_token=configured_token,
            api_version=version,
            product_version=values.get("DATALENS_ENTERPRISE_VERSION") if installation == "enterprise" else None,
            service_account_key_file=key_file,
            configuration_id=configuration_id,
            ca_bundle=values.get("DATALENS_CA_BUNDLE", "").strip(),
            schema_url=values.get("DATALENS_SCHEMA_URL", "").strip(),
            openapi_file=values.get("DATALENS_OPENAPI_FILE", "").strip(),
            principal_id=values.get("DATALENS_PRINCIPAL_ID", "").strip(),
            tenant_id=values.get("DATALENS_TENANT_ID", "").strip(),
            secret_dir=values.get("DATALENS_SECRET_DIR", "").strip(),
            sql_timeout_sec=float(values.get("DATALENS_SQL_TIMEOUT_SEC", "120")),
            request_timeout_sec=float(values.get("DATALENS_REQUEST_TIMEOUT_SEC", "30")),
            read_retries=int(values.get("DATALENS_READ_RETRIES", "2")),
            read_budget_sec=float(values.get("DATALENS_READ_BUDGET_SEC", "60")),
            operation_budget_sec=float(values.get("DATALENS_OPERATION_BUDGET_SEC", "120")),
            max_response_bytes=int(values.get("DATALENS_MAX_RESPONSE_BYTES", str(32 * 1024 * 1024))),
            yc_binary=values.get("DATALENS_YC_BINARY", "yc").strip() or "yc",
            yc_profile=profile,
            yc_impersonate_service_account_id=impersonate,
            setting_sources={"token": source, "api_version": "legacy_cloud_default" if legacy_version else source_of("DATALENS_API_VERSION"),
                             "profile": source_of("DATALENS_YC_PROFILE"),
                             "organization": source_of("DATALENS_ORG_ID"),
                             "impersonation": source_of("DATALENS_YC_IMPERSONATE_SERVICE_ACCOUNT_ID")},
            credential_source=source,
            refresh_available=refresh,
            _configured_token=configured_token,
        )

        fresh = _RUNTIME_TOKENS.get(config._token_key())
        if fresh and fresh != configured_token:
            return replace(config, iam_token=fresh, credential_source="runtime_refresh")
        return config

    def _token_key(self) -> tuple[str, ...]:
        original = self._configured_token if self._configured_token is not None else self.iam_token
        return (self.installation, self.base_url, self.org_id, self.tenant_id, self.yc_profile,
                self.yc_impersonate_service_account_id, _fingerprint(self.principal_id),
                _fingerprint(original), self.api_version, self.configuration_id)

    def remember_refreshed_token(self, token: str) -> None:
        if not token or any(character.isspace() for character in token):
            raise ValueError("refresh returned an invalid credential")
        _RUNTIME_TOKENS[self._token_key()] = token

    def runtime_identity(self) -> tuple[object, ...]:
        configured = self._configured_token if self._configured_token is not None else self.iam_token
        return (
            *self.provider_identity(), _fingerprint(configured), self.openapi_file, self.schema_url, self.ca_bundle,
            self.product_version, self.service_account_key_file, self.secret_dir, self.sql_timeout_sec,
            self.request_timeout_sec,
            self.read_budget_sec,
            self.operation_budget_sec,
            self.max_response_bytes,
            self.read_retries,
            self.yc_binary,
            self.yc_profile,
            self.yc_impersonate_service_account_id,
            self.refresh_available,
        )

    def provider_identity(self) -> tuple[str, ...]:
        original = self._configured_token if self._configured_token is not None else self.iam_token
        principal = self.principal_id or self.yc_impersonate_service_account_id
        if self.service_account_key_file:
            principal = self.service_credentials()["service_account_id"]
        if not principal:
            principal = self.yc_profile if self.refresh_available and self.yc_profile else _fingerprint(original)
        return (self.installation, self.base_url, self.org_id, self.tenant_id, self.api_version,
                self.configuration_id, _fingerprint(principal))

    def scope_id(self) -> str:
        return _fingerprint(json.dumps(self.provider_identity(), separators=(",", ":"), ensure_ascii=False))

    def service_credentials(self) -> dict[str, str]:
        try:
            key = json.loads(Path(self.service_account_key_file).expanduser().read_bytes())
            required = ("id", "service_account_id", "private_key")
            if not isinstance(key, dict) or not all(isinstance(key.get(k), str) and key[k].strip() for k in required):
                raise ValueError
            return {k: key[k] for k in required}
        except (OSError, ValueError, UnicodeError):
            raise ValueError("Enterprise key must be readable JSON with id, service_account_id and private_key") from None

    def schema_endpoint(self, version: str | None = None, *, latest: bool = False) -> str:
        if self.schema_url and version is None and not latest:
            return self.schema_url
        prefix = "/api/docs/swagger" if self.installation == "enterprise" else ""
        path = "" if latest else "/" + (version or self.api_version)
        return self.base_url + prefix + path + "/json/"

    def tls_context(self) -> ssl.SSLContext:
        try:
            context = ssl.create_default_context()
            if self.ca_bundle:
                context.load_verify_locations(cafile=str(Path(self.ca_bundle).expanduser()))
            return context
        except (OSError, ValueError):
            raise ValueError("Cannot load DATALENS_CA_BUNDLE for TLS verification") from None

    def forget_token(self) -> None:
        _RUNTIME_TOKENS.pop(self._token_key(), None)

    def require_auth(self) -> None:
        if (not self.iam_token and not self.service_account_key_file) or (self.installation == "yacloud" and not self.org_id):
            from datalens_dev_mcp.api.errors import DataLensApiError

            raise DataLensApiError("DataLens credentials are incomplete; configure token and organization id")

    @property
    def authentication(self) -> str:
        if self.service_account_key_file:
            return "service_account"
        if self.installation == "enterprise":
            return "static_token"
        return "yc_cli" if self.refresh_available else "iam_token"

    def credential_report(self) -> dict[str, object]:
        return {
            "installation": self.installation,
            "api_version": self.api_version,
            "authentication": self.authentication,
            "base_url": self.base_url,
            "org_id_set": bool(self.org_id),
            "credential_source": self.credential_source,
            "token_present": bool(self.iam_token),
            "refresh_available": self.refresh_available,
            "profile_attribution": "explicit" if self.yc_profile else "ambient_unknown",
            "impersonation_configured": bool(self.yc_impersonate_service_account_id),
            "setting_sources": dict(self.setting_sources),
        }
