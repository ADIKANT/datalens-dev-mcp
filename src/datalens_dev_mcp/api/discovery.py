"""Per-runtime Swagger inspection, without speculative writes or dynamic RPC admission."""
from __future__ import annotations

import json
import re
import threading
import time
from collections import Counter, deque
from pathlib import Path
from typing import Any

import httpx

from datalens_dev_mcp.api.contracts import HTTP_METHODS, body_mismatch, compare, dependencies, digest, normalize
from datalens_dev_mcp.api.enterprise_v3 import enterprise_variants
from datalens_dev_mcp.api.errors import DataLensApiError
from datalens_dev_mcp.api.schemas import OperationRegistry, resolve
from datalens_dev_mcp.api.v3_variants import comparison_schemas
from datalens_dev_mcp.config import DataLensConfig

MAX_SPEC_SIZE = 16 * 1024 * 1024
_EXCHANGE = "exchangeServiceAccountToken"

# Reviewed additions to the bundled subset. Require each exact contract on the
# selected Enterprise server, including its authorization and MCP scope.
_ENTERPRISE_EXTENSIONS = frozenset({
    "updateSharedEntryAccessBindings", "runRawSqlQuery",
    "runAsyncSqlQuery", "runAsyncRawSqlQuery", "getAsyncSqlQueryStatus",
    "getAsyncSqlQueryResult", "cancelAsyncSqlQuery",
})


def verified_enterprise_v3(caps) -> bool:
    return (getattr(caps, "status", None) == "verified" and caps.config.installation == "enterprise"
            and caps.config.api_version == "3")


def unavailable(code: str, message: str, method: str = "", *, diagnostic: dict | None = None) -> DataLensApiError:
    return DataLensApiError(message, remote_code=code, method=method, stage="compatibility",
                            dispatch_state="not_dispatched", compatibility=diagnostic)


def _method_shape(op: dict, schemas: dict) -> str:
    # Version headers, tenant credentials and audit headers are reviewed separately.
    kinds = [op["request_schema"], op["response_schema"]]
    return digest([kinds, dependencies(kinds, schemas)])


def _enterprise_bearer(requirements: Any, schemes: dict) -> bool:
    """Exactly one HTTP Bearer requirement, with no alternate or additional credentials."""
    if not isinstance(requirements, list) or len(requirements) != 1:
        return False
    rule = requirements[0]
    if not isinstance(rule, dict) or len(rule) != 1:
        return False
    name, scopes = next(iter(rule.items()))
    scheme = schemes.get(name)
    return (scopes == [] and isinstance(scheme, dict)
            and scheme.keys() <= {"type", "scheme", "description", "bearerFormat"}
            and scheme.get("type") == "http" and str(scheme.get("scheme")).lower() == "bearer")


def _envelope_mismatch(prior: dict, found: dict, spec: dict, schemas: dict, *, enterprise: bool,
                       candidate: bool, extension: bool) -> tuple[str, str] | None:
    if found["endpoint"] != prior["endpoint"]:
        return "endpoint_changed", "/endpoint"
    if found["http_method"] != prior["http_method"]:
        return "http_method_changed", "/http_method"
    headers = found["parameters"]
    versions = [p for p in headers if str(p.get("name", "")).lower() == "x-dl-api-version"]
    if len(versions) != 1 or versions[0].get("in") != "header":
        return "version_header_missing", "/parameters/x-dl-api-version"
    version = found["api_version"]
    schema = versions[0].get("schema") or {}
    if set(schema) == {"$ref"}:
        schema = resolve(schema, schemas)
    allowed = {"const", "type", "enum", "default", "deprecated"}
    if (not schema or schema.keys() - allowed or str(schema.get("const", version)) != version
            or not isinstance(schema.get("enum", []), list)
            or version not in {str(v) for v in schema.get("enum", [version])}
            or schema.get("type", "string") not in ("string", "integer", "number")):
        return "version_header_changed", "/parameters/x-dl-api-version/schema"
    if any(p.get("required") and p is not versions[0] for p in headers):
        return "unexpected_required_parameter", "/parameters"

    # The SDK's Enterprise subset can inherit Cloud IAM/organization labels.
    # Only the selected Enterprise v3 client actually sends this Bearer-only wire.
    operation = spec["paths"][found["endpoint"]][found["http_method"].lower()]
    reviewed = enterprise and version == "3" and not candidate
    tenant = (enterprise and version == "3" and candidate and prior["method"] == "getTenantDetails"
              and prior["readonly"] and prior["authorization_scope"] == found["authorization_scope"] == "read"
              and found["security"] == [{"Access token": []}])
    disabled = operation.get("x-mcp-disabled") is True and "x-mcp-scope" not in operation
    # The credential exchange is owned by EnterpriseCredential only. Some
    # documents label the bootstrap operation with the privileged Bearer policy.
    credential = reviewed and prior["method"] == _EXCHANGE and prior.get("backend") == "enterprise_credentials"
    if type(operation.get("x-mcp-disabled", False)) is not bool:
        return "mcp_policy_changed", "/x-mcp-disabled"
    if credential:
        for part in ("parameters", "request_formats", "response_formats", "request_required"):
            if digest(found[part]) != digest(prior[part]):
                return "exact_contract_required", "/" + part
        for part in ("request_schema", "response_schema"):
            model = found[part]
            if ("$ref" in model and len(model) != 1) or digest(resolve(model, schemas)) != digest(prior[part]):
                return "exact_contract_required", "/" + part
    exchange = (credential and prior["security"] == [] and found["security"] == [{"Access token": []}]
                and (found["authorization_scope"] == "privileged" or disabled))
    if extension and operation.get("x-mcp-scope") != prior["authorization_scope"]:
        return "scope_changed", "/x-mcp-scope"
    verified_scope = extension and found["security"] == [{"Access token": []}]
    bearer = ((reviewed or tenant or verified_scope) and (exchange or prior["security"] in (
                  [{"IAM token": []}, {"Organization ID": []}], [{"Access token": []}]))
              and _enterprise_bearer(found["security"], spec.get("components", {}).get("securitySchemes", {})))
    if not bearer:
        if not found["security"] and prior["security"]:
            return "security_missing", "/security"
        if sorted(map(digest, found["security"])) != sorted(map(digest, prior["security"])):
            return "security_changed", "/security"
        if (found.get("security_scheme_digest") is not None
                and found["security_scheme_digest"] != prior.get("security_scheme_digest")):
            return "security_scheme_changed", "/components/securitySchemes"

    if (found["authorization_scope"] != prior["authorization_scope"]
            and not exchange and not (reviewed and "x-mcp-scope" not in operation)):
        return "scope_changed", "/x-mcp-scope"
    if found["provider_mcp_disabled"] != prior["provider_mcp_disabled"] and not (exchange and disabled):
        return "mcp_policy_changed", "/x-mcp-disabled"
    if found["request_required"] and not prior["request_required"]:
        return "request_body_required", "/request_required"
    if found["experimental"] and not prior["experimental"]:
        return "experimental_changed", "/x-experimental"
    if extension and found["deprecated"] != prior["deprecated"]:
        return "deprecated_changed", "/deprecated"
    for key, formats in (("request_formats", [found["request_formats"]]),
                         ("response_formats", found["response_formats"].values())):
        if any(items and (len(items) != 1 or not re.fullmatch(
                r'application/json(?:\s*;\s*charset\s*=\s*(?:"utf-8"|utf-8))?', items[0], re.IGNORECASE)) for items in formats):
            return "media_type_changed", "/" + key
    return None


def _diagnostic(reason: str, path: str) -> dict[str, str]:
    return {"reason": reason, "path": path}


def _feature_keys(schema: dict) -> set[str]:
    keys = set()
    pending = [schema]
    while pending:
        value = pending.pop()
        if isinstance(value, list):
            pending.extend(value)
        elif isinstance(value, dict):
            if isinstance(value.get("properties"), dict):
                keys.update(value["properties"])
            pending.extend(value.values())
    return keys


def feature_keys(registry: OperationRegistry, method: str, *, components: dict[str, set[str]] | None = None) -> set[str]:
    schema = registry.catalog()["operations"][method]["request_schema"]
    keys = _feature_keys(schema)
    shared = {} if components is None else components
    for name, component in dependencies(schema, registry.schemas).items():
        if name not in shared:
            shared[name] = _feature_keys(component)
        keys.update(shared[name])
    return keys


def query_fields(registry: OperationRegistry, method: str) -> dict:
    """Revision selectors apply only to the top level of the selected request."""
    return resolve(registry.get(method)["request_schema"], registry.schemas).get("properties", {})


def title_alignments(registry: OperationRegistry, method: str) -> tuple[str, ...]:
    """Only the title branch of this request can authorize a heading alignment."""
    dashboard = method.endswith("Dashboard")
    schema = registry.get(method)["request_schema"]
    if dashboard:
        schema = resolve(schema, registry.schemas).get("properties", {}).get("entry", {})
    schema = resolve(schema, registry.schemas)
    # Creation combines the content and its destination in allOf.
    for part in schema.get("allOf", [schema]):
        content = resolve(part, registry.schemas).get("properties", {}).get("data")
        if content:
            break
    else:
        return ()
    for name in ("tabs" if dashboard else "slideGroups", "items"):
        array = resolve(content, registry.schemas).get("properties", {}).get(name, {})
        content = resolve(array, registry.schemas).get("items", {})
    for branch in resolve(content, registry.schemas).get("oneOf", []):
        properties = resolve(branch, registry.schemas).get("properties", {})
        if properties.get("type", {}).get("enum") == ["title"]:
            data = resolve(properties.get("data", {}), registry.schemas)
            option = data.get("properties", {}).get("horizontalAlignment", {})
            return tuple(resolve(option, registry.schemas).get("enum", ()))
    return ()


def feature_summary(registry: OperationRegistry) -> dict:
    schemas = registry.schemas
    connectors = schemas.get("ConnectionCreate", {}).get("discriminator", {}).get("mapping", {})
    source_types = schemas.get("DataSourceStrict", {}).get("discriminator", {}).get("mapping", {})
    features = {}
    operations = registry.catalog()["operations"]
    for method, names in {
        "getChartData": {"chartId", "params", "branch", "revId"},
        "getDatasetData": {"datasetId", "columns", "workbookId", "branch", "revId", "params", "filters",
                           "sort", "limit", "offset"},
    }.items():
        if method in operations:
            features[method] = sorted(query_fields(registry, method).keys() & names)
    # Share component fields only within this lookup. Each method has its own reachable schema.
    components: dict[str, set[str]] = {}
    for family, names in {
        "WizardChart": {"metricComparison", "legendPosition", "shapes", "overlap", "totals", "interpolation",
                        "markers", "fill"},
        "HtmlPage": {"allowedEntryIds", "content", "revId"},
        "QLChart": {"legendPosition", "overlap", "totals"},
        "EditorChart": {"prepare", "sources", "controls", "config", "activities", "params", "meta"},
        "Report": {"slideGroups", "widgetTabId", "widgetTabIds"},
        "Dashboard": {"widgetTabId", "widgetTabIds", "tabs", "aliases", "backgroundSettings", "textSettings",
                      "layout", "globalItems", "width", "enableHint", "hint", "dependentSelectors",
                      "allOption", "allOptionIndex", "preserveAspectRatio"},
    }.items():
        for method in ("create" + family, "update" + family):
            if method in operations:
                selected = feature_keys(registry, method, components=components) & names
                if family in {"Dashboard", "Report"} and title_alignments(registry, method):
                    selected.add("horizontalAlignment")
                features[method] = sorted(selected)
                if family == "Dashboard":
                    reachable = dependencies(operations[method]["request_schema"], schemas)
                    controls = reachable.get("DashControlElementV2", reachable.get("DashControlElement", {}))
                    features[method] = sorted(set(features[method]) | {
                        kind for entry in controls.get("oneOf", [])
                        for kind in entry.get("properties", {}).get("elementType", {}).get("enum", [])
                    })
    return {"connection_types": sorted(connectors), "source_types": sorted(source_types), "features": features}


class InstallationCapabilities:
    def __init__(self, config: DataLensConfig, *, automatic: bool = True) -> None:
        self.config = config
        self.packaged = OperationRegistry.load(config.installation, "2" if config.api_version == "2" else "3")
        self._extensions = (_ENTERPRISE_EXTENSIONS if config.installation == "enterprise" and config.api_version == "3"
                            else frozenset())
        self._reviewed_additions = self._extensions.union(self.packaged.metadata.get("release_candidates", ()))
        self.registry = self.packaged
        self.source = "bundled"
        self.status = "unverified"
        self.revision = self.packaged.metadata["sha256"]
        self.automatic = automatic
        self.available: set[str] | None = None
        self.changed: set[str] = set()
        self.incompatible: set[str] = set()
        self._packaged_disabled = {name for name, op in self.packaged.catalog()["operations"].items()
                                   if op["provider_mcp_disabled"]}
        self.disabled: set[str] = set(self._packaged_disabled)
        self.diagnostics: dict[str, dict[str, str]] = {}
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

    def recognizes(self, method: str) -> bool:
        """A reviewed name permits comparison only. Dispatch still requires the active contract."""
        return method in self.packaged.catalog()["operations"] or method in self._reviewed_additions

    @property
    def unreviewed_methods(self) -> set[str]:
        return {name for name in self.new if self.state(name) == "unreviewed"}

    def admit(self, method: str) -> None:
        """One user per active Cloud process, below the instance-wide ceiling too."""
        if self.config.installation != "yacloud":
            return
        with self._lock:
            now = time.monotonic()
            while self._calls and self._calls[0] <= now - 60:
                self._calls.popleft()
            if len(self._calls) >= 60:
                raise DataLensApiError("Local Cloud request budget exhausted", method=method,
                                       stage="local_rate_limit", response_received=False,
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
            try:
                context = cfg.tls_context()
            except ValueError as exc:
                raise OSError("Swagger TLS configuration unavailable") from exc
            with httpx.stream("GET", cfg.schema_endpoint(version), verify=context, follow_redirects=False,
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
            self.disabled = set(self._packaged_disabled)
            self.diagnostics = {}
            self.source, self.status = "bundled", "unverified"
            self.newer_comparison = None
            self._compared_version = None
            self.revision = self.packaged.metadata["sha256"]
            self.warnings.difference_update({"swagger_unavailable", "invalid_swagger", "api_version_mismatch",
                                             "incompatible_operations", "unreviewed_operations"})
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
        self.changed, self.new, self.incompatible, self.disabled = set(), set(), set(), set()
        self.diagnostics = {}
        if active["api_version"] != cfg.api_version or cfg.api_version not in {"2", "3"}:
            self.status = "unsupported_version"
            self.warnings.add("api_version_mismatch")
            return
        # A malformed or renamed bootstrap route is different from a legacy
        # installation that documents its credential exchange outside Swagger.
        if cfg.installation == "enterprise" and cfg.api_version == "3" and "/rpc/" + _EXCHANGE in spec["paths"]:
            route = spec["paths"]["/rpc/" + _EXCHANGE]
            if (not isinstance(route, dict) or HTTP_METHODS.intersection(route) != {"post"}
                    or _EXCHANGE not in active["operations"]):
                rejected.add(_EXCHANGE)
        base = self.packaged.catalog()
        delta = compare(base, active)
        self.source = "export" if cfg.openapi_file else "installation"
        self.changed = set(delta["added"]) | set(delta["removed"]) | set(delta["changed"]) | rejected
        self.new = set(delta["added"])
        self.available = set(active["operations"]) | rejected
        self.incompatible = rejected
        self.diagnostics = {name: _diagnostic("invalid_operation", "/paths") for name in rejected}
        for name, path in active.get("invalid_refs", {}).items():
            self.diagnostics[name] = _diagnostic("invalid_reference", path)
        self.revision = digest([sorted(rejected), {k: v["schema_digest"] for k, v in active["operations"].items()}])
        reference, guards = comparison_schemas(cfg.installation, self.packaged.schemas, active["schemas"],
                                               version=cfg.api_version)
        if cfg.installation == "enterprise" and cfg.api_version == "3":
            enterprise_variants(reference, active["schemas"], OperationRegistry.load("yacloud").schemas)
        accepted = []
        for name, found in active["operations"].items():
            if name in rejected:
                continue
            baseline = self.packaged
            extension = name in self._extensions and name in self.new
            if name in self.new:
                if name not in self._reviewed_additions:
                    continue
                # Use the reviewed shape for comparison only. The selected server
                # supplies the actual contract, authorization and availability.
                baseline = OperationRegistry.load("yacloud")
            prior = baseline.get(name)
            # V2 always requires exact equality of the full method and its transitive dependencies.
            expected = reference if cfg.api_version == "2" else baseline.schemas
            same = _method_shape(found, active["schemas"]) == _method_shape(prior, expected)
            if cfg.api_version == "2" and not same:
                current = OperationRegistry.load(cfg.installation)
                if name in current.catalog()["operations"]:
                    modern = current.get(name)
                    if _method_shape(found, active["schemas"]) == _method_shape(modern, current.schemas):
                        same, prior = True, modern
            try:
                issue = _envelope_mismatch(prior, found, spec, active["schemas"],
                                           enterprise=cfg.installation == "enterprise", candidate=name in self.new,
                                           extension=extension)
            except (TypeError, ValueError, KeyError, AttributeError, RecursionError):
                issue = ("invalid_operation", "/paths")
            if not same and not issue:
                expected = reference if baseline is self.packaged else baseline.schemas
                issue = body_mismatch(prior, found, expected, active["schemas"])
                if cfg.api_version != "3" or extension or (name == "getTenantDetails" and name in self.new):
                    issue = issue or ("exact_contract_required", "/paths")
            if issue:
                self.incompatible.add(name)
                self.diagnostics[name] = _diagnostic(*issue)
                continue
            if found["provider_mcp_disabled"]:
                # A matching policy flag still prohibits dispatch, including through typed SDK adapters.
                self.disabled.add(name)
                continue
            if extension:
                prior = {**prior, "requires_installation_check": True, "has_reference_page": False,
                         "documentation": "https://datalens.ru/on-premises/docs/ru/operations/api-start.html"}
            notes = []
            if (found["security"] != prior["security"] or (found["security_scheme_digest"]
                    and found["security_scheme_digest"] != prior.get("security_scheme_digest"))):
                notes.append("enterprise_bearer" if len(found["security"]) == 1 else "security_order")
            if found["authorization_scope"] != prior["authorization_scope"]:
                if name == _EXCHANGE and found["authorization_scope"] == "privileged":
                    prior = {**prior, "authorization_scope": "privileged"}
                else:
                    notes.append("catalog_scope_retained")
            if not same:
                notes.append("compatible_body_change")
            # Provider tags and missing MCP annotations never redefine a reviewed effect or scope.
            accepted.append({**prior, **found, "installation": cfg.installation, "source": self.source,
                             **({"compatibility_notes": notes} if notes else {}),
                             "group": prior["group"], "authorization_scope": prior["authorization_scope"],
                             "experimental": prior["experimental"] or found["experimental"],
                             "deprecated": prior["deprecated"] or found["deprecated"],
                             "installation_available": True})
        self.registry = OperationRegistry(accepted, schemas=active["schemas"], request_guards=guards, metadata={
            **self.packaged.metadata, "api_version": cfg.api_version, "installation_verified": True,
        })
        self.status = "verified"
        if self.incompatible:
            self.warnings.add("incompatible_operations")
        if self.unreviewed_methods:
            self.warnings.add("unreviewed_operations")

    def state(self, method: str) -> str:
        if self.status in {"schema_mismatch", "unsupported_version"}:
            return self.status
        if method in self.incompatible:
            return "schema_mismatch"
        if method in self.disabled:
            return "provider_mcp_disabled"
        if self.available is None:
            return "unverified"
        if method not in self.available:
            return "not_available_in_installation"
        if method not in self.registry.catalog()["operations"]:
            return "unreviewed"
        return "available"

    def diagnostic(self, method: str) -> dict[str, str] | None:
        state = self.state(method)
        if state == "unsupported_version":
            return _diagnostic("api_version_mismatch", "/info/version")
        if state == "schema_mismatch":
            return dict(self.diagnostics.get(method, _diagnostic("invalid_swagger", "/")))
        if state == "provider_mcp_disabled":
            return _diagnostic(state, "/x-mcp-disabled")
        if state == "not_available_in_installation":
            return _diagnostic("method_absent", "/paths")
        return None

    def comparison(self, method: str) -> dict:
        if method == _EXCHANGE and self.state(method) == "provider_mcp_disabled":
            return {"compatibility": self.diagnostic(method), "credential_provider_only": True}
        if issue := self.diagnostic(method):
            return {"compatibility": issue}
        if self.state(method) == "available":
            notes = self.registry.catalog()["operations"][method].get("compatibility_notes")
            if notes:
                return {"compatibility_notes": list(notes)}
        return {}

    def check_credential_exchange(self) -> None:
        """Check the fixed Enterprise authentication route without returning an executable operation."""
        with self._lock:
            self.refresh()
            if (self.status == "verified" and self.config.installation == "enterprise" and self.config.api_version == "3"
                    and self.state(_EXCHANGE) in {"provider_mcp_disabled", "not_available_in_installation"}):
                # The official Enterprise provider authenticates outside the command catalog.
                # Older installations can also document this bootstrap route separately.
                return
            self.require(_EXCHANGE)

    def require(self, method: str) -> dict:
        if self.automatic or self.config.openapi_file:
            self.refresh()
        state = self.state(method)
        if state not in {"available", "unverified"}:
            issue = self.diagnostic(method)
            detail = f"{issue['reason'].replace('_', ' ')} at {issue['path']}" if issue else "Check the active Swagger contract"
            raise unavailable(state, f"{method}: {state}. {detail}.", method, diagnostic=issue)
        try:
            op = self.registry.get(method)
        except KeyError:
            raise unavailable("not_available_in_installation", "Unknown method for this edition", method) from None
        if not op["implemented"]:
            raise unavailable("unverified", "No reviewed domain adapter for this contract", method)
        if state == "unverified" and (self.config.api_version != "3" or self.config.openapi_file
                                      or self.config.schema_url or op.get("requires_installation_check")
                                      or (self.config.installation == "enterprise" and self.automatic)):
            raise unavailable("unverified", f"{method} requires a verified installation Swagger or local export.", method)
        return op

    def supports_fields(self, method: str, keys: set[str]) -> None:
        op = self.require(method)
        root = resolve(op["request_schema"], self.registry.schemas)
        missing = keys - set(root.get("properties", {}))
        if missing:
            raise unavailable("schema_mismatch", f"{method}: unsupported fields {', '.join(sorted(missing))}. "
                              "Only the provider default revision can be confirmed without these fields.", method)

    def compatibility_summary(self) -> dict:
        """Allowlist for the standalone check. No identity, credential access or installation strings."""
        return {
            "installation": self.config.installation, "api_version": self.config.api_version,
            "schema_source": self.source, "schema_status": self.status,
            "available_operations": None if self.available is None else len(self.registry.catalog()["operations"]),
            "incompatible_operations": len(self.incompatible),
            "provider_disabled_operations": len(self.disabled),
            "unreviewed_operations": len(self.unreviewed_methods),
            "incompatibility_reasons": dict(sorted(Counter(d["reason"] for d in self.diagnostics.values()).items())),
        }

    def info(self) -> dict:
        rows = self.packaged.catalog()["operations"]
        return {
            **self.compatibility_summary(),
            "product_version": self.config.product_version, "authentication": self.config.authentication,
            "active_installations": 1,
            "provider_scope": self.config.scope_id(),
            "schema_revision": self.revision, "registered_operations": len(rows),
            "implemented_operations": sum(r["implemented"] for r in rows.values()),
            "contract_tested_operations": sum(r["contract_tested"] for r in rows.values()),
            "api_changed": bool(self.changed), "compatibility_warnings": sorted(self.warnings),
            "stable_version": self.stable_version, "deprecated": self.deprecated,
            "newer_version_summary": self.newer_comparison,
        }
