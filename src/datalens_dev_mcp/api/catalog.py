"""Compact, paged discovery. A method lookup is never an execution path."""
from __future__ import annotations

from datalens_dev_mcp.api.discovery import InstallationCapabilities, feature_summary
from datalens_dev_mcp.api.runtime import get_runtime, peek_runtime
from datalens_dev_mcp.api.schemas import OperationRegistry
from datalens_dev_mcp.config import DataLensConfig


def current_capabilities() -> InstallationCapabilities:
    cfg = DataLensConfig.from_env()
    runtime = peek_runtime(cfg)
    return runtime.capabilities if runtime else InstallationCapabilities(cfg)


def describe(method: str, *, installation: str | None, detail: bool, section: str, api_version: str | None) -> dict:
    caps = current_capabilities()
    edition = installation or caps.config.installation
    active = edition == caps.config.installation
    version = api_version or (caps.config.api_version if active else "3")
    if version not in {"2", "3"}:
        return {"ok": False, "status": "unsupported_version", "api_version": version}
    if active and version == caps.config.api_version and caps.state(method) == "available":
        registry = caps.registry
    else:
        registry = OperationRegistry.load(edition, version)
    try:
        op = registry.schema(method, detail=detail, section=section)
    except KeyError:
        return {"ok": False, "status": "not_found", "method": method, "installation": edition,
                "available_methods": sorted(registry.catalog()["operations"]),
                "next_action": "Use dl_capabilities to filter supported methods by edition and group."}
    op["availability"] = caps.state(method) if active and version == caps.config.api_version else "unverified"
    op["installation_available"] = (method in caps.available if active and version == caps.config.api_version and caps.available is not None else None)
    if active and version == caps.config.api_version and (issue := caps.diagnostic(method)):
        op["execution_blocked"] = True
        if op["availability"] == "provider_mcp_disabled":
            op.update(provider_mcp_disabled=True, installation_available=False, tool=None, **caps.comparison(method))
        op["compatibility"] = issue
    return {"ok": True, "operation": op, "schema_kind": op["contract_kind"], "full_payload_schema": detail}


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
    if refresh:
        if not active:
            return {"ok": False, "status": "scope_mismatch", "message": "Only the selected installation can be probed."}
        caps = get_runtime().capabilities
        caps.refresh(force=True)
    version = api_version or (caps.config.api_version if active else "3")
    selected = active and version == caps.config.api_version
    if version not in {"2", "3"}:
        return {"ok": False, "status": "unsupported_version", "api_version": version}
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
        if row["availability"] == "provider_mcp_disabled":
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
    details = {}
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
