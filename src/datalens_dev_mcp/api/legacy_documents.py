"""Versioned Dashboard and Wizard documents for a verified Public API v2."""

from __future__ import annotations

from copy import deepcopy
from typing import Any, NamedTuple

from datalens_dev_mcp.api.discovery import unavailable
from datalens_dev_mcp.api.errors import (
    DataLensApiError,
    InputContractError,
    UncertainWriteError,
    WritePreconditionError,
)

FAMILIES = {"dashboard": "Dashboard", "wizard_chart": "WizardChart"}
_KEYS = {"getDashboard": "dashboardId", "getWizardChart": "chartId"}
_MODES = {
    "titleMode": {"hide", "show"},
    "legendMode": {"hide", "show"},
    "labelsPosition": {"inside", "outside", "auto"},
    "indicatorTitleMode": {"hide", "by-field"},
    "pagination": {"on", "off"},
    "totals": {"on", "off"},
    "size": {"s", "m", "l"},
}


class PreparedDashboard(NamedTuple):
    wire: dict


def legacy_write_registry(adapter, kind, *, creating=False, deleting=False):
    if kind not in FAMILIES or getattr(getattr(adapter, "config", None), "api_version", "3") != "2":
        return None
    family = FAMILIES[kind]
    method = ("create" if creating else "delete" if deleting else "update") + family
    caps = adapter.capabilities
    if not caps:
        raise unavailable("unverified", "The selected v2 installation requires verified Swagger", method)
    op = caps.require(method)
    read = caps.require("get" + family)
    if not caps.registry.metadata.get("installation_verified"):
        raise unavailable("unverified", "The selected v2 installation requires verified Swagger", method)
    if bool(op.get("legacy_format")) != bool(read.get("legacy_format")):
        raise unavailable("schema_mismatch", "The read and write contracts use different document generations", method)
    return caps.registry if op.get("legacy_format") else None


def _observed(raw, method):
    if not isinstance(raw, dict):
        raise TypeError("Expected an entry")
    entry = raw.get("entry", raw)
    if not isinstance(entry, dict) or not isinstance(entry.get("entryId"), str) or not entry["entryId"].strip():
        raise ValueError("Missing entryId")
    if method.endswith("WizardChart") and (
        entry.get("scope", "widget") != "widget"
        or entry.get("template", "datalens") != "datalens"
        or not isinstance(entry.get("type", ""), str)
        or entry.get("type")
        and not entry["type"].endswith("_wizard_node")
    ):
        raise ValueError("Unexpected chart type")
    return entry


def read_legacy(api, method, object_id, branch, revision_id=None):
    # The Wizard response in the v2 specification is open. Do not infer
    # identity or the selected revision from the request itself.
    reg = api.capabilities.registry
    body = {_KEYS[method]: object_id, **({"revId": revision_id} if revision_id else {"branch": branch})}
    reg.validate(method, body)
    response = api.read(method, body)
    reg.validate(method, response, response=True)
    try:
        entry = _observed(response, method)
        wanted = revision_id or entry.get("savedId" if branch == "saved" else "publishedId")
        if (
            entry["entryId"] != object_id
            or not isinstance(wanted, str)
            or not wanted.strip()
            or entry.get("revId") != wanted
            or not revision_id
            and entry.get("branch", branch) != branch
        ):
            raise ValueError("Unexpected entry or revision")
    except (ValueError, TypeError) as exc:
        raise DataLensApiError(
            "Legacy entry or selected revision mismatch",
            method=method,
            remote_code="identity_mismatch",
            stage="response_validation",
            response_received=True,
        ) from exc
    key = entry.get("key")
    if not entry.get("name") and isinstance(key, str) and key:
        return {**entry, "name": key.rsplit("/", 1)[-1]}
    return entry


def dashboard_payload(payload, registry):
    """Project a typed SDK document onto DashboardV1 without moving any widget."""
    entry = deepcopy(payload["entry"])
    data = entry["data"]
    data["schemeVersion"] = 8
    annotation = entry.pop("annotation", None)
    if annotation:
        if set(annotation) != {"description"}:
            raise InputContractError("Unsupported v2 Dashboard annotation")
        data["description"] = annotation["description"]
    wire = {"entry": entry}
    registry.validate("createDashboard", wire)
    return wire


def _send(api, registry, method, wire, *, target=None):
    registry.validate(method, wire)
    response = api.write(method, wire)
    try:
        registry.validate(method, response, response=True)
        entry = _observed(response, method)
        source = wire.get("entry", wire)
        if (
            target
            and entry["entryId"] != target
            or "workbookId" in source
            and entry.get("workbookId") != source["workbookId"]
            or "key" in source
            and entry.get("key") != source["key"]
        ):
            raise ValueError("Different entry or location")
    except (DataLensApiError, ValueError, TypeError, KeyError) as exc:
        raise UncertainWriteError(
            "Unexpected v2 write acknowledgment. Reconcile without repeating the request.",
            method=method,
            stage="response_validation",
            response_received=True,
        ) from exc
    return {"object_id": entry["entryId"], "object": entry, "backend": "legacy_document_adapter"}


def create_legacy(api, registry, kind, wire):
    method = "create" + FAMILIES[kind]
    result = _send(api, registry, method, wire)
    entry = wire.get("entry", wire)
    content = {k: entry[k] for k in ("data", "meta", "annotation", "workbookId", "key") if k in entry}
    desired = {"entry": content} if kind == "dashboard" else content
    if entry.get("name"):
        desired["name"] = entry["name"]
    return {**result, "expected_readback": desired}


def _changes(current: dict, proposed: dict) -> set[str]:
    # JSON object order is immaterial. Distinguish true from 1.
    import json

    return {
        k
        for k in set(current) | set(proposed)
        if k not in current
        or k not in proposed
        or json.dumps(current[k], sort_keys=True) != json.dumps(proposed[k], sort_keys=True)
    }


def _wizard_changes(before, data):
    if (
        data.get("type") != "datalens"
        or data.get("version") != "15"
        or not isinstance(data.get("visualization"), dict)
        or not data["visualization"].get("id")
        or not isinstance(data.get("datasetsIds"), list)
        or not data["datasetsIds"]
        or not isinstance(data.get("datasetsPartialFields"), list)
        or len(data["datasetsIds"]) != len(data["datasetsPartialFields"])
        or "sources" in data
    ):
        raise InputContractError(
            "Unsupported v2 Wizard document. Expected a complete dataset snapshot and data.version 15"
        )
    if _changes(before, data) - {"extraSettings"}:
        raise InputContractError("Legacy Wizard content changes are limited to verified display settings")
    old = before.get("extraSettings", {})
    new = data.get("extraSettings", {})
    if not isinstance(old, dict) or not isinstance(new, dict):
        raise InputContractError("Expected legacy Wizard settings")
    visual = data["visualization"]["id"]
    allowed = {"indicatorTitleMode"} if visual == "metric" else {"title", "titleMode"}
    if visual in {"flatTable", "pivotTable"}:
        allowed.update({"size", "pagination", "limit"})
        if visual == "flatTable":
            allowed.add("totals")
    elif visual != "metric":
        allowed.add("legendMode")
        if visual in {"column", "bar", "column100p", "bar100p"}:
            allowed.add("labelsPosition")
    for k in _changes(old, new):
        v = new.get(k)
        if k not in allowed or not (
            isinstance(v, str) and (k == "title" or v in _MODES.get(k, ())) or k == "limit" and type(v) is int and v > 0
        ):
            raise InputContractError(f"Unsupported v2 Wizard display setting at data/extraSettings/{k}")


def validate_legacy_edit(adapter, kind, current, proposed, *, addressed=False, revision=None):
    """Keep diff, validation and the last pre-dispatch check on the same converter."""
    registry = legacy_write_registry(adapter, kind)
    if not registry:
        return
    if revision is not None and (not revision or revision != current.get("revId")):
        raise WritePreconditionError("Public API v2 edits require the matching expected_revision")
    if (
        kind == "dashboard"
        and not addressed
        and isinstance(proposed.get("data"), dict)
        and "tabs" in _changes(current.get("data", {}), proposed["data"])
    ):
        raise InputContractError("Use dashboard_patch with native IDs to edit legacy tabs")
    legacy_update_wire(kind, registry, current, proposed)


def _dashboard_fields(registry, old, data):
    from datalens_dev_mcp.api.schemas import resolve

    args = resolve(registry.get("updateDashboard")["request_schema"], registry.schemas)
    entry = resolve(args["properties"]["entry"], registry.schemas)
    schema = resolve(entry["properties"]["data"], registry.schemas)
    settings = resolve(schema["properties"]["settings"], registry.schemas)
    before, after = old.get("settings"), data.get("settings")
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise InputContractError("Legacy Dashboard requires data/settings")
    if extra := _changes(before, after) - set(settings["properties"]):
        raise InputContractError(f"Unsupported v2 Dashboard option at data/settings/{min(extra)}")
    tabs = data["tabs"]
    ids = set()
    for tab in tabs:
        if not isinstance(tab, dict) or not tab.get("id") or not isinstance(tab["id"], str) or tab["id"] in ids:
            raise InputContractError("Legacy dashboard tabs require distinct native IDs")
        ids.add(tab["id"])


def legacy_update_wire(kind, registry, latest, snapshot, *, publish=False):
    is_dashboard = kind == "dashboard"
    allowed = {"data", "annotation"} | ({"meta"} if is_dashboard else set())
    if _changes(latest, snapshot) - allowed:
        raise InputContractError("Identity, location and revision fields are immutable in a v2 edit")
    if publish and _changes(latest, snapshot):
        raise WritePreconditionError("Publish requires unchanged v2 saved content")
    data = snapshot.get("data")
    if not isinstance(data, dict) or not isinstance(latest.get("data"), dict):
        raise InputContractError("A complete v2 saved document is required")
    content: dict[str, Any] = {"entryId": latest["entryId"], "data": data}
    annotation = snapshot.get("annotation")
    if annotation is not None:
        if not isinstance(annotation, dict) or _changes(latest.get("annotation") or {}, annotation) - {"description"}:
            raise InputContractError("Only annotation.description can be changed")
        if "description" in annotation:
            content["annotation"] = {"description": annotation["description"]}
    mode = "publish" if publish else "save"
    if is_dashboard:
        if snapshot.get("version") != 1 or data.get("schemeVersion") != 8 or not data.get("tabs"):
            raise InputContractError("Dashboard v2 requires DashboardV1 with schemeVersion 8 and at least one tab")
        if _changes(latest["data"], data) - {
            "description",
            "tabs",
            "settings",
            "accessDescription",
            "supportDescription",
        }:
            raise InputContractError("Unsupported v2 Dashboard field. Preserve provider metadata")
        _dashboard_fields(registry, latest["data"], data)
        for tab in data["tabs"]:
            if not isinstance(tab, dict) or not isinstance(tab.get("layout"), list):
                raise InputContractError("Dashboard v2 requires the original native layout")
            for item in tab["layout"]:
                if (
                    not isinstance(item, dict)
                    or any(type(item.get(k)) not in (int, float) for k in "xywh")
                    or min(item["x"], item["y"]) < 0
                    or min(item["w"], item["h"]) < 1
                    or item["x"] + item["w"] > 36
                ):
                    raise InputContractError("Dashboard v2 layout must fit the native 36-column grid")
        content["meta"] = snapshot["meta"]
        if publish:
            content["revId"] = latest["revId"]
        body = {"entry": content, "mode": mode}
    else:
        _wizard_changes(latest["data"], data)
        body = {**content, "template": "datalens", "mode": mode}
    registry.validate("update" + FAMILIES[kind], body)
    return body


def save_legacy(api, registry, kind, object_id, snapshot, *, publish):
    rev = snapshot.get("revId")
    if not rev or snapshot.get("entryId") != object_id or snapshot.get("savedId") != rev:
        raise WritePreconditionError("The observed v2 saved entry and revision are required")
    latest = read_legacy(api, "get" + FAMILIES[kind], object_id, "saved")
    if latest["revId"] != rev:
        raise WritePreconditionError("The v2 saved revision changed before submission")
    body = legacy_update_wire(kind, registry, latest, snapshot, publish=publish)
    return _send(api, registry, "update" + FAMILIES[kind], body, target=object_id)


def remove_legacy(api, registry, kind, object_id):
    """Called only by the scoped cleanup owner after the final dependency check."""
    family = FAMILIES[kind]
    method = "delete" + family
    body = {_KEYS["get" + family]: object_id}
    registry.validate(method, body)
    result = api.write(method, body)
    try:
        registry.validate(method, result, response=True)
    except DataLensApiError as exc:
        raise UncertainWriteError(
            "Unexpected v2 deletion acknowledgment", method=method, response_received=True
        ) from exc
    return {"object_id": object_id, "deleted": True, "backend": "legacy_document_adapter"}
