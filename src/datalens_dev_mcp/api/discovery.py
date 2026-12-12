"""Per-runtime Swagger inspection, without speculative writes or dynamic RPC admission."""
from __future__ import annotations

import json
import re
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

import httpx

from datalens_dev_mcp.api.contracts import compare, dependencies, digest, normalize
from datalens_dev_mcp.api.errors import DataLensApiError
from datalens_dev_mcp.api.schemas import OperationRegistry, resolve
from datalens_dev_mcp.config import DataLensConfig

MAX_SPEC_SIZE = 16 * 1024 * 1024

# Reviewed adapter shapes only. They are not in the Enterprise SDK inventory,
# and an absent, inaccessible or mismatched Swagger never enables them.
_ENTERPRISE_ASYNC_SQL = frozenset({
    "runAsyncSqlQuery", "runAsyncRawSqlQuery", "getAsyncSqlQueryStatus",
    "getAsyncSqlQueryResult", "cancelAsyncSqlQuery",
})


def unavailable(code: str, message: str, method: str = "") -> DataLensApiError:
    return DataLensApiError(message, remote_code=code, method=method, stage="compatibility",
                            dispatch_state="not_dispatched")


def _method_shape(op: dict, schemas: dict) -> str:
    # Version headers, tenant credentials and audit headers are reviewed separately.
    kinds = [op["request_schema"], op["response_schema"]]
    return digest([kinds, dependencies(kinds, schemas)])


def _feature_keys(value: Any) -> set[str]:
    keys = set()
    if isinstance(value, list):
        for child in value:
            keys.update(_feature_keys(child))
    elif isinstance(value, dict):
        if isinstance(value.get("properties"), dict):
            keys.update(value["properties"])
        for item in value.values():
            keys.update(_feature_keys(item))
    return keys


def feature_keys(registry: OperationRegistry, method: str) -> set[str]:
    schema = registry.get(method)["request_schema"]
    return _feature_keys([schema, dependencies(schema, registry.schemas)])


def feature_summary(registry: OperationRegistry) -> dict:
    schemas = registry.schemas
    connectors = schemas.get("ConnectionCreate", {}).get("discriminator", {}).get("mapping", {})
    source_types = schemas.get("DataSourceStrict", {}).get("discriminator", {}).get("mapping", {})
    features = {}
    for method, names in {
        "createWizardChart": {"metricComparison", "legendPosition", "shapes", "overlap", "totals", "interpolation"},
        "createQLChart": {"legendPosition", "overlap", "totals"},
        "createEditorChart": {"prepare", "sources", "controls", "config", "activities", "params", "meta"},
        "createDashboard": {"widgetTabIds", "tabs", "aliases", "backgroundSettings", "textSettings"},
    }.items():
        if method in registry.catalog()["operations"]:
            features[method] = sorted(feature_keys(registry, method) & names)
    return {"connection_types": sorted(connectors), "source_types": sorted(source_types), "features": features}


class InstallationCapabilities:
    def __init__(self, config: DataLensConfig, *, automatic: bool = True) -> None:
        self.config = config
        self.packaged = OperationRegistry.load(config.installation, "2" if config.api_version == "2" else "3")
        self.registry = self.packaged
        self.source = "bundled"
        self.status = "unverified"
        self.revision = self.packaged.metadata["sha256"]
        self.automatic = automatic
        self.available: set[str] | None = None
        self.changed: set[str] = set()
        self.incompatible: set[str] = set()
        self.new: set[str] = set()
        self.warnings: set[str] = set()
        if config.setting_sources.get("api_version") == "legacy_cloud_default":
            self.warnings.add("legacy_cloud_v1_setting_using_existing_v3_contract")
        self.stable_version: str | None = None
        self.deprecated = False
        self.newer_comparison: dict | None = None
        self._compared_version: str | None = None
        self._lock = threading.RLock()
        self._calls: deque[float] = deque()

    def admit(self, method: str) -> None:
        """One user per active Cloud process, below the instance-wide ceiling too."""
        if self.config.installation != "yacloud":
            return
        with self._lock:
            now = time.monotonic()
            while self._calls and self._calls[0] <= now - 60:
                self._calls.popleft()
            if len(self._calls) >= 60:
                raise DataLensApiError("Cloud user request budget exhausted", method=method, http_status=429,
                                       dispatch_state="not_dispatched", retry_after_sec=self._calls[0] + 60 - now)
            self._calls.append(now)

    def observe(self, headers: Any) -> None:
        if not headers:
            return
        version = headers.get("x-dl-api-stable-version")
        if isinstance(version, str) and re.fullmatch("[1-9][0-9]?", version):
            self.stable_version = version
            if int(version) > int(self.config.api_version):
                self.warnings.add("newer_stable_version")
        if headers.get("deprecation"):
            self.deprecated = True
            self.warnings.add("api_deprecated")

    def _load(self, version: str | None = None) -> dict:
        cfg = self.config
        if cfg.openapi_file:
            with Path(cfg.openapi_file).expanduser().open("rb") as stream:
                raw = stream.read(MAX_SPEC_SIZE + 1)
        else:
            with httpx.stream("GET", cfg.schema_endpoint(version), verify=cfg.tls_context(), follow_redirects=False,
                              timeout=min(10.0, cfg.request_timeout_sec)) as response:
                response.raise_for_status()
                self.observe(response.headers)
                raw = bytearray()
                for chunk in response.iter_bytes(65536):
                    raw.extend(chunk)
                    if len(raw) > MAX_SPEC_SIZE:
                        break
        if len(raw) > MAX_SPEC_SIZE:
            raise ValueError("Swagger export exceeds the configured limit")
        return json.loads(raw)

    def refresh(self, *, force: bool = False) -> None:
        with self._lock:
            if not force and self.status != "unverified":
                self._check_newer()
                return
            self.available = None
            self.registry = self.packaged
            self.new, self.changed, self.incompatible = set(), set(), set()
            self.source, self.status = "bundled", "unverified"
            self.newer_comparison = None
            self._compared_version = None
            self.revision = self.packaged.metadata["sha256"]
            self.warnings.discard("swagger_unavailable")
            self.warnings.discard("invalid_swagger")
            try:
                self.apply(self._load())
                self._check_newer()
            except (OSError, httpx.HTTPError):
                self.status = "unavailable"
                self.warnings.add("swagger_unavailable")
            except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
                self.status = "schema_mismatch"
                self.warnings.add("invalid_swagger")

    def _check_newer(self) -> None:
        """Compare a late response header on the next request. Never upgrade a write implicitly."""
        version = self.stable_version
        if (not version or self._compared_version == version or self.status != "verified"
                or int(version) <= int(self.config.api_version) or self.config.openapi_file or self.config.schema_url):
            return
        self._compared_version = version
        self.newer_comparison = None
        self.warnings.discard("newer_spec_unverified")
        try:
            future = normalize(self._load(version))
            if future["api_version"] != version:
                raise ValueError
            delta = compare(self.registry.catalog(), future)
            self.newer_comparison = {key: len(delta[key]) for key in ("added", "removed", "changed")}
        except (ValueError, KeyError, TypeError, OSError, httpx.HTTPError, AttributeError, RecursionError):
            self.warnings.add("newer_spec_unverified")

    def apply(self, spec: dict) -> None:
        rejected: set[str] = set()
        active = normalize(spec, rejected=rejected)
        cfg = self.config
        self.warnings.difference_update({"api_version_mismatch", "incompatible_operations", "unreviewed_operations"})
        self.available = None
        self.registry = self.packaged
        self.changed, self.new, self.incompatible = set(), set(), set()
        if active["api_version"] != cfg.api_version or cfg.api_version not in {"2", "3"}:
            self.status = "unsupported_version"
            self.warnings.add("api_version_mismatch")
            return
        base = self.packaged.catalog()
        delta = compare(base, active)
        self.source = "export" if cfg.openapi_file else "installation"
        self.changed = set(delta["added"]) | set(delta["removed"]) | set(delta["changed"]) | rejected
        self.new = set(delta["added"])
        self.available = set(active["operations"]) | rejected
        self.incompatible = rejected
        self.revision = digest([sorted(rejected), {k: v["schema_digest"] for k, v in active["operations"].items()}])
        accepted = []
        for name, found in active["operations"].items():
            if name in rejected:
                continue
            baseline = self.packaged
            extension = (cfg.installation == "enterprise" and cfg.api_version == "3"
                         and name in _ENTERPRISE_ASYNC_SQL and name in self.new)
            if name in self.new:
                if not extension and name not in self.packaged.metadata.get("release_candidates", []):
                    continue
                # Use the reviewed shape for comparison only. The selected server
                # supplies the actual contract, authorization and availability.
                baseline = OperationRegistry.load("yacloud")
            prior = baseline.get(name)
            same = _method_shape(found, active["schemas"]) == _method_shape(prior, baseline.schemas)
            if cfg.api_version == "2" and not same:
                current = OperationRegistry.load(cfg.installation)
                if name in current.catalog()["operations"]:
                    modern = current.get(name)
                    if _method_shape(found, active["schemas"]) == _method_shape(modern, current.schemas):
                        same, prior = True, modern
            headers = found["parameters"]
            version_header = next((p for p in headers if str(p.get("name", "")).lower() == "x-dl-api-version"), {})
            version_schema = version_header.get("schema") or {}
            declared = version_schema.get("const", cfg.api_version)
            versions = version_schema.get("enum", [cfg.api_version])
            unexpected = any(p.get("required") and str(p.get("name", "")).lower() != "x-dl-api-version" for p in headers)
            incompatible = (
                found["endpoint"] != prior["endpoint"] or found["http_method"] != prior["http_method"]
                or not version_header or version_header.get("in") != "header"
                or str(declared) != cfg.api_version or cfg.api_version not in {str(v) for v in versions} or unexpected
                or found["security"] != prior["security"]
                or (found.get("security_scheme_digest") is not None
                    and found["security_scheme_digest"] != prior.get("security_scheme_digest"))
                or found["authorization_scope"] != prior["authorization_scope"] and (name not in self.new or extension)
                or extension and (not same or found["deprecated"] != prior["deprecated"])
                or found["provider_mcp_disabled"] != prior["provider_mcp_disabled"]
                or found["request_required"] and not prior["request_required"]
                or found["experimental"] and not prior["experimental"]
                or found["request_formats"] not in ([], ["application/json"])
                or any(formats not in ([], ["application/json"]) for formats in found["response_formats"].values())
            )
            if not same:
                changes = delta["changed"].get(name, [])
                # Optional properties can be carried through. Removed fields,
                # changed response variants and new behavioral constraints need review.
                if cfg.api_version != "3" or not changes or any(
                    c["severity"] not in {"compatible", "text_review"} or
                    ("response_schema" in c["path"] and c["path"].endswith(("/enum", "/type")))
                    for c in changes if c["path"] != "/security_scheme_digest"
                ):
                    incompatible = True
            if incompatible:
                self.incompatible.add(name)
                continue
            if extension:
                prior = {**prior, "requires_installation_check": True, "has_reference_page": False,
                         "documentation": "https://datalens.ru/on-premises/docs/ru/operations/api-start.html"}
            accepted.append({**prior, **found, "installation": cfg.installation, "source": self.source,
                             "installation_available": True})
        self.registry = OperationRegistry(accepted, schemas=active["schemas"], metadata={
            **self.packaged.metadata, "api_version": cfg.api_version, "installation_verified": True,
        })
        self.status = "verified"
        if self.incompatible:
            self.warnings.add("incompatible_operations")
        if self.new - set(self.registry.catalog()["operations"]):
            self.warnings.add("unreviewed_operations")

    def state(self, method: str) -> str:
        if self.status in {"schema_mismatch", "unsupported_version"}:
            return self.status
        if method in self.incompatible:
            return "schema_mismatch"
        if self.available is None:
            return "unverified"
        if method not in self.available:
            return "not_available_in_installation"
        if method not in self.registry.catalog()["operations"]:
            return "unreviewed"
        if self.registry.get(method).get("legacy_format") and method in {
                "createDashboard", "updateDashboard", "createWizardChart", "updateWizardChart"}:
            return "unsupported_version"
        return "available"

    def require(self, method: str) -> dict:
        if self.automatic or self.config.openapi_file:
            self.refresh()
        state = self.state(method)
        if state not in {"available", "unverified"}:
            raise unavailable(state, f"{method}: {state}. Check the active Swagger contract.", method)
        try:
            op = self.registry.get(method)
        except KeyError:
            raise unavailable("not_available_in_installation", "Unknown method for this edition", method) from None
        if not op["implemented"]:
            raise unavailable("unverified", "No reviewed domain adapter for this contract", method)
        if state == "unverified" and (self.config.api_version != "3" or self.config.openapi_file
                                      or self.config.schema_url or op.get("requires_installation_check")):
            raise unavailable("unverified", f"{method} requires a matching installation Swagger export.", method)
        return op

    def supports_fields(self, method: str, keys: set[str]) -> None:
        op = self.require(method)
        root = resolve(op["request_schema"], self.registry.schemas)
        missing = keys - set(root.get("properties", {}))
        if missing:
            raise unavailable("schema_mismatch", f"{method}: unsupported fields {', '.join(sorted(missing))}. "
                              "Only the provider default revision can be confirmed without these fields.", method)

    def info(self) -> dict:
        rows = self.packaged.catalog()["operations"]
        return {
            "installation": self.config.installation, "api_version": self.config.api_version,
            "product_version": self.config.product_version, "authentication": self.config.authentication,
            "active_installations": 1, "schema_source": self.source, "schema_status": self.status,
            "provider_scope": self.config.scope_id(),
            "schema_revision": self.revision, "registered_operations": len(rows),
            "implemented_operations": sum(r["implemented"] for r in rows.values()),
            "available_operations": None if self.available is None else len(self.registry.catalog()["operations"]),
            "contract_tested_operations": sum(r["contract_tested"] for r in rows.values()),
            "incompatible_operations": len(self.incompatible), "api_changed": bool(self.changed), "compatibility_warnings": sorted(self.warnings),
            "stable_version": self.stable_version, "deprecated": self.deprecated,
            "newer_version_summary": self.newer_comparison,
        }
