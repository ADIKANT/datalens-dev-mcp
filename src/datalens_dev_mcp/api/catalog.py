"""Compact, paged discovery. A method lookup is never an execution path."""
from __future__ import annotations

from datalens_dev_mcp.api.discovery import InstallationCapabilities, feature_summary
from datalens_dev_mcp.api.errors import safe_diagnostic_id
from datalens_dev_mcp.api.runtime import get_runtime, peek_runtime
from datalens_dev_mcp.api.schemas import OperationRegistry
from datalens_dev_mcp.config import DataLensConfig


def current_capabilities() -> InstallationCapabilities:
    cfg = DataLensConfig.from_env()
    runtime = peek_runtime(cfg)
    return runtime.capabilities if runtime else InstallationCapabilities(cfg)


def _method_check(caps: InstallationCapabilities, registry: OperationRegistry, method: str,
                  edition: str, version: str) -> dict:
    """Distinguish the installed route from a reference entry or a filtered list."""
    selected = (edition, version) == (caps.config.installation, caps.config.api_version)
    known = method in registry.catalog()["operations"]
    registered = known or (selected and method in caps.packaged.catalog()["operations"])
    state = caps.state(method) if selected else "unverified"
    if not registered and (not selected or caps.available is None):
        state = "not_in_catalog"
    check = {
        "method": safe_diagnostic_id(method), "installation": edition, "api_version": version,
        "active": selected, "schema_source": caps.source if selected else "bundled",
        "schema_status": caps.status if selected else "bundled", "schema_revision": caps.revision if selected else None,
        "availability": state, "permission_verified": None, "tool": None,
    }
    if selected and state not in {"unverified", "not_in_catalog"}:
        check.update(caps.comparison(method))
    if not selected:
        check["next_action"] = "Catalog comparison only. Use the selected profile for installation checks."
    elif state == "available" and known:
        row = registry.get(method)
        check["permission_verified"] = row["permission_verified"]
        if row["implemented"]:
            check["tool"] = row["tool"]
        if method in {"getChartData", "getDatasetData"}:
            from datalens_dev_mcp.api.evidence import query_options

            check.update(query_options(registry, method))
        check["next_action"] = ("Check the target scope and permissions separately. Use tools/list for MCP arguments."
                                if check["tool"] else "There is no direct public MCP tool for this method.")
    elif state == "provider_mcp_disabled" and check.get("credential_provider_only"):
        check["next_action"] = "Only the configured credential provider can exchange tokens. Use dl_auth_check."
    else:
        check["next_action"] = {
            "not_in_catalog": "Check the provider method name. Use tools/list for MCP names and refresh the selected schema for an installation check.",
            "unverified": "Check the active schema with dl_capabilities(method=..., refresh=true). An offline entry cannot confirm support.",
            "unreviewed": "This provider method has no reviewed adapter. Do not invoke it directly.",
            "provider_mcp_disabled": "The provider disables direct MCP use. Preserve the current technology and report the restriction.",
            "not_available_in_installation": "The selected schema lacks this method. Keep the active profile and report the evidence gap.",
            "schema_mismatch": "Inspect the compatibility reason and path. A bundled example cannot authorize this request.",
            "unsupported_version": "Check the configured API version and the selected schema before continuing.",
        }.get(state, "Inspect the active installation before relying on this method.")
    return check


def describe(method: str, *, installation: str | None, detail: bool, section: str, api_version: str | None) -> dict:
    caps = current_capabilities()
    edition = installation or caps.config.installation
    active = edition == caps.config.installation
    version = api_version or (caps.config.api_version if active else "3")
    if version not in {"2", "3"}:
        return {"ok": False, "status": "unsupported_version", "api_version": version}
    selected = active and version == caps.config.api_version
    registry = caps.registry if selected and caps.state(method) == "available" else OperationRegistry.load(edition, version)
    check = _method_check(caps, registry, method, edition, version)
    try:
        op = registry.schema(method, detail=detail, section=section)
    except KeyError:
        return {"ok": False, "status": "not_found", "method": check["method"], "installation": edition,
                "api_version": version, "method_check": check,
                "available_methods": sorted(registry.catalog()["operations"]),
                "next_action": check["next_action"]}
    op["availability"] = check["availability"]
    op["installation_available"] = (method in caps.available if selected and caps.available is not None else None)
    if selected and (issue := caps.diagnostic(method)):
        op.update(execution_blocked=True, tool=None)
        if op["availability"] == "provider_mcp_disabled":
            op.update(provider_mcp_disabled=True, installation_available=False, tool=None, **caps.comparison(method))
        op["compatibility"] = issue
    return {"ok": True, "operation": op, "method_check": check, "schema_kind": op["contract_kind"],
            "full_payload_schema": detail}


def dl_capabilities(installation: str | None = None, api_version: str | None = None,
                    group: str | None = None, object_type: str | None = None, effect: str | None = None,
                    experimental: bool | None = None, implemented: bool | None = None, available: bool | None = None,
                    changed: bool | None = None, permission_check: bool | None = None, method: str | None = None,
                    connector_type: str | None = None, visualization: str | None = None, editor_variant: str | None = None,
                    refresh: bool = False, include_features: bool = False,
                    page_size: int = 25, offset: int = 0) -> dict:
    caps = current_capabilities()
    edition = installation or caps.config.installation
    active = edition == caps.config.installation
    version = api_version or (caps.config.api_version if active else "3")
    selected = active and version == caps.config.api_version
    if version not in {"2", "3"}:
        return {"ok": False, "status": "unsupported_version", "api_version": version}
    if refresh:
        if not selected:
            return {"ok": False, "status": "scope_mismatch",
                    "message": "Only the selected installation and API version can be probed. Compare without refresh."}
        current_config = caps.config
        caps = get_runtime().capabilities
        if caps.config != current_config:
            return {"ok": False, "status": "scope_mismatch", "message": "The selected profile changed before refresh."}
        caps.refresh(force=True)
    packaged = OperationRegistry.load(edition, version)
    registry = caps.registry if selected else packaged
    methods = set(packaged.catalog()["operations"]) | set(registry.catalog()["operations"])
    rows = []
    for name in sorted(methods):
        if method and name != method:
            continue
        row = registry.get(name) if name in registry.catalog()["operations"] else packaged.get(name)
        row["availability"] = caps.state(name) if selected else "unverified"
        row["available"] = (row["availability"] == "available" if selected and caps.available is not None else None)
        if row["availability"] not in {"available", "unverified"}:
            row.update(available=False, tool=None)
        row["changed"] = name in caps.changed if selected else False
        row["permission_check"] = row["permission_verified"] is not True
        filters = {"group": group, "object_type": object_type, "effect": effect, "experimental": experimental,
                   "implemented": implemented, "available": available, "changed": changed, "permission_check": permission_check}
        if any(str(row.get(key)).casefold() != str(value).casefold() for key, value in filters.items() if value is not None):
            continue
        rows.append({k: row[k] for k in ("method", "group", "effect", "tool", "implementation_status",
                                         "verification_status", "availability", "permission_verified",
                                         "experimental", "deprecated", "changed")})
        if selected:
            rows[-1].update(caps.comparison(name))
    end = offset + page_size
    details = {"method_check": _method_check(caps, registry, method, edition, version)} if method else {}
    if connector_type:
        from datalens_dev_mcp.api.connections import connector_features

        details["connector"] = connector_features(connector_type, registry)
    if visualization:
        from datalens_dev_mcp.authoring.ql import ql_legend_positions
        from datalens_dev_mcp.wizard.native import wizard_features

        details["visualization"] = wizard_features(visualization, registry)
        details["ql_legend_positions"] = ql_legend_positions(registry)
    if editor_variant:
        from datalens_dev_mcp.editor.validation import allowed_editor_fields

        details["editor"] = {"variant": editor_variant, "tabs": sorted(allowed_editor_fields(editor_variant, registry))}
    return {**details,
        "ok": True, "installation": edition, "api_version": version, "active": selected, "total": len(rows),
        "operations": rows[offset:end], "next_offset": end if end < len(rows) else None,
        "source": registry.metadata, "status": caps.info() if selected else {"schema_status": "bundled"},
        "new_unreviewed_methods": sorted(caps.new - set(registry.catalog()["operations"]))[:100] if selected else [],
        **(feature_summary(registry) if include_features else {}),
    }
