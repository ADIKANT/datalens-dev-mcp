from __future__ import annotations

from copy import deepcopy
from typing import Any

from datalens_dev_mcp.api.errors import InputContractError
from datalens_dev_mcp.dataset.system_parameters import NOT_SETTABLE, dashboard_override
from datalens_dev_mcp.objects.write import semantic_merge

RESERVED_PARAMETERS = frozenset(
    {
        "tab",
        "state",
        "mode",
        "focus",
        "grid",
        "scale",
        "tz",
        "timezone",
        "date",
        "datetime",
        "_action_params",
        "_autoupdate",
        "_opened_info",
        "report_page",
        "preview_mode",
    }
)


def apply_dashboard_patch(current: dict[str, Any], patch: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Edit addressed native tab records without resending or replacing their neighbors."""
    from jsonschema import Draft202012Validator

    from datalens_dev_mcp.schemas.tool_inputs import DASHBOARD_PATCH

    invalid = next(Draft202012Validator(DASHBOARD_PATCH).iter_errors(patch), None)
    if invalid is not None:
        path = "/".join(str(part) for part in invalid.path) or "tabs"
        raise InputContractError(f"Invalid dashboard_patch/{path} ({invalid.validator}); use the typed tool schema")
    proposed = deepcopy(current)
    entry = proposed.get("entry", proposed)
    data = entry.get("data") if isinstance(entry, dict) else None
    tabs = data.get("tabs") if isinstance(data, dict) else None
    if not isinstance(tabs, list) or any(not isinstance(tab, dict) for tab in tabs):
        raise InputContractError("dashboard_patch requires a complete native data.tabs array")
    touched: set[str] = set()
    for change in patch["tabs"]:
        tab_id = change["id"]
        if tab_id in touched:
            raise InputContractError("dashboard_patch contains repeated tab IDs; combine their changes")
        touched.add(tab_id)
        matches = [index for index, tab in enumerate(tabs) if tab.get("id") == tab_id]
        if len(matches) != 1:
            raise InputContractError("dashboard_patch tab ID must resolve to exactly one current tab")
        tab = semantic_merge(tabs[matches[0]], change.get("patch", {}))
        for name, keys in (("items", ("id",)), ("globalItems", ("id",)),
                           ("layout", ("i",)), ("connections", ("from", "to"))):
            if name in change:
                tab[name] = _edit_dashboard_collection(tab.get(name, []), change[name], keys, name)
        tabs[matches[0]] = tab
    # Keep the complete intended array privately for normal saved readback and
    # reconciliation. Only the compact identity-addressed delta enters the tool call.
    desired: dict[str, Any] = {"data": {"tabs": deepcopy(tabs)}}
    if "description" in patch:
        annotation = entry.get("annotation")
        if annotation is not None and not isinstance(annotation, dict):
            raise InputContractError("dashboard_patch requires an object or null at annotation")
        entry["annotation"] = {**(annotation or {}), "description": patch["description"]}
        desired["annotation"] = {"description": patch["description"]}
    if "entry" in proposed:
        desired = {"entry": desired}
    return proposed, desired


def _edit_dashboard_collection(
    current: list[dict[str, Any]], change: dict[str, Any], keys: tuple[str, ...], name: str
) -> list[dict[str, Any]]:
    if not isinstance(current, list) or any(not isinstance(row, dict) for row in current):
        raise InputContractError(f"dashboard_patch {name} must be a native array of objects")
    result = deepcopy(current)
    touched: set[tuple[Any, ...]] = set()
    for operation in ("add", "update", "remove"):
        for row in change.get(operation, []):
            identity = (row,) if isinstance(row, str) else tuple(row[key] for key in keys)
            namespace = row.get("namespace") if isinstance(row, dict) else None
            matches = [index for index, value in enumerate(result)
                       if tuple(value.get(key) for key in keys) == identity
                       and (namespace is None or value.get("namespace") == namespace)]
            resolved_namespace = result[matches[0]].get("namespace") if len(matches) == 1 else namespace
            addressed = (*identity, resolved_namespace)
            if addressed in touched:
                raise InputContractError(f"dashboard_patch {name} repeats an identity across changes")
            touched.add(addressed)
            if operation == "add":
                if matches:
                    raise InputContractError(f"dashboard_patch {name}.add identity already exists; re-read the target")
                if name == "globalItems" or name.endswith(".group"):
                    from datalens_sdk._generated import dto
                    from pydantic import TypeAdapter, ValidationError

                    carrier = dto.DashGroupControlItemV2DTO if name.endswith(".group") else dto.DashGlobalItemV2DTO
                    try:
                        # Validate new records only. Never serialize the DTO back:
                        # unknown existing fields and exact empty values must survive.
                        TypeAdapter(carrier).validate_python(row)
                    except ValidationError as exc:
                        raise InputContractError(
                            f"dashboard_patch {name}.add is not supported by the SDK 3.4.0 native control carrier; "
                            "supply a complete supported control/group_control before dispatch") from exc
                result.append(deepcopy(row))
            else:
                if len(matches) != 1:
                    raise InputContractError(f"dashboard_patch {name}.{operation} must match exactly one current record")
                if operation == "remove":
                    result.pop(matches[0])
                else:
                    updated = semantic_merge(result[matches[0]], row.get("patch", {}))
                    if "group" in row:
                        if "group" in row.get("patch", {}).get("data", {}):
                            raise InputContractError("Choose addressed group children or an explicit group replacement, not both")
                        if updated.get("type") != "group_control" or not isinstance(updated.get("data"), dict):
                            raise InputContractError(f"dashboard_patch {name}.group requires a native group_control")
                        updated["data"]["group"] = _edit_dashboard_collection(
                            updated["data"].get("group", []), row["group"], ("id",), f"{name}.group")
                    if "charts" in row:
                        if "tabs" in row.get("patch", {}).get("data", {}) or "group" in row:
                            raise InputContractError("Use exactly one collection for the widget tab edit")
                        if updated.get("type") != "widget" or not isinstance(updated.get("data"), dict):
                            raise InputContractError(f"dashboard_patch {name}.charts requires a widget")
                        charts = _edit_dashboard_collection(
                            updated["data"].get("tabs", []), row["charts"], ("id",), f"{name}.charts")
                        if not charts or sum(tab.get("isDefault") is True for tab in charts) != 1:
                            raise InputContractError("dashboard_patch charts require exactly one default tab")
                        for chart in charts:
                            if (not chart.get("chartId") or not chart.get("title")
                                    or not isinstance(chart.get("params"), dict)):
                                raise InputContractError("A chart tab requires chartId, title, and params")
                        updated["data"]["tabs"] = charts
                    result[matches[0]] = updated
    return result


def validate_dashboard_contract(contract: dict[str, Any]) -> dict[str, Any]:
    issues: list[dict[str, str]] = []
    if path := dashboard_override(contract):
        issues.append({"code": "system_parameter_not_settable", "path": path, "message": NOT_SETTABLE})
    if "tabs" in contract:
        issues.extend(_validate_typed_dashboard_tabs(contract))
    parameter_names: set[str] = set()
    for index, parameter in enumerate(contract.get("parameters") or []):
        name = str(parameter.get("name") or "") if isinstance(parameter, dict) else ""
        if name in RESERVED_PARAMETERS:
            issues.append(
                {
                    "code": "reserved_parameter",
                    "path": f"parameters/{index}/name",
                    "message": f"{name} is reserved by DataLens",
                }
            )
        if name in parameter_names:
            issues.append(
                {
                    "code": "parameter_duplicate",
                    "path": f"parameters/{index}/name",
                    "message": f"duplicate dashboard parameter: {name}",
                }
            )
        elif name:
            parameter_names.add(name)
    widgets = contract.get("widgets") or {}
    for index, selector in enumerate(contract.get("selectors") or []):
        if not isinstance(selector, dict):
            continue
        param = str(selector.get("param_name") or "")
        if not param or param not in parameter_names:
            issues.append(
                {
                    "code": "selector_parameter_undeclared",
                    "path": f"selectors/{index}/param_name",
                    "message": f"selector parameter is not declared: {param or '<missing>'}",
                }
            )
        if selector.get("empty_selection") not in {"all", "none", "error"}:
            issues.append(
                {
                    "code": "selector_empty_semantics_missing",
                    "path": f"selectors/{index}/empty_selection",
                    "message": "selector must define empty selection as all, none or error",
                }
            )
        consumers = selector.get("consumers") or []
        if not consumers:
            issues.append(
                {
                    "code": "selector_without_consumers",
                    "path": f"selectors/{index}/consumers",
                    "message": "selector must name every consumer",
                }
            )
        for consumer in consumers:
            widget = widgets.get(consumer) if isinstance(widgets, dict) else None
            if not isinstance(widget, dict):
                issues.append(
                    {
                        "code": "consumer_missing",
                        "path": f"selectors/{index}/consumers",
                        "message": f"unknown consumer {consumer}",
                    }
                )
                continue
            params = widget.get("params") or {}
            if param and isinstance(params, dict) and param in params:
                issues.append(
                    {
                        "code": "stale_consumer_override",
                        "path": f"widgets/{consumer}/params/{param}",
                        "message": "widget override would reset selector state",
                    }
                )
    return {"ok": not issues, "issues": issues}


def _validate_typed_dashboard_tabs(contract: dict[str, Any]) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    tabs = contract.get("tabs")
    if not isinstance(tabs, list) or not tabs:
        return [
            {
                "code": "dashboard_tabs_missing",
                "path": "dashboard/tabs",
                "message": "typed dashboard requires a nonempty tabs array",
            }
        ]
    if not isinstance(contract.get("settings", {}), dict):
        issues.append(
            {
                "code": "dashboard_settings_invalid",
                "path": "dashboard/settings",
                "message": "dashboard settings must be an object",
            }
        )
    for tab_index, tab in enumerate(tabs):
        tab_path = f"dashboard/tabs/{tab_index}"
        if not isinstance(tab, dict):
            issues.append(
                {"code": "dashboard_tab_invalid", "path": tab_path, "message": "dashboard tab must be an object"}
            )
            continue
        if not isinstance(tab.get("title"), str) or not tab.get("title"):
            issues.append(
                {
                    "code": "dashboard_tab_title_missing",
                    "path": f"{tab_path}/title",
                    "message": "dashboard tab requires a nonempty title",
                }
            )
        items = tab.get("items")
        if not isinstance(items, list) or not items:
            issues.append(
                {
                    "code": "dashboard_items_missing",
                    "path": f"{tab_path}/items",
                    "message": "dashboard tab requires a nonempty items array",
                }
            )
            continue
        for item_index, item in enumerate(items):
            item_path = f"{tab_path}/items/{item_index}"
            if not isinstance(item, dict):
                issues.append(
                    {
                        "code": "dashboard_item_invalid",
                        "path": item_path,
                        "message": "dashboard item must be an object",
                    }
                )
                continue
            kind = item.get("kind")
            if kind not in {"chart", "chart_group", "external_selector", "selector_group", "title", "text", "image", "neuro_widget"}:
                issues.append(
                    {
                        "code": "dashboard_item_kind_invalid",
                        "path": f"{item_path}/kind",
                        "message": "dashboard item kind must be chart, chart_group, external_selector, selector_group, title, text, image or neuro_widget",
                    }
                )
            at = item.get("at")
            if not isinstance(at, (list, tuple)) or len(at) not in ({3, 4} if kind == "selector_group" else {4}) or any(type(value) is not int for value in at):
                issues.append(
                    {
                        "code": "dashboard_item_at_invalid",
                        "path": f"{item_path}/at",
                        "message": "dashboard item at must contain four integers",
                    }
                )
            if kind == "chart_group":
                charts = item.get("charts")
                if not isinstance(charts, list) or not charts or any(not isinstance(chart, dict) for chart in charts):
                    issues.append({"code": "chart_group_invalid", "path": f"{item_path}/charts",
                                   "message": "chart_group requires nonempty chart objects"})
                else:
                    if sum(bool(c.get("main", c.get("default"))) for c in charts) > 1:
                        issues.append({"code": "chart_group_multiple_defaults", "path": f"{item_path}/charts",
                                       "message": "Only one chart can be the default"})
                    for k, chart in enumerate(charts):
                        value = chart.get("chart_id")
                        if isinstance(value, dict) and set(value) == {"$object_ref"}:
                            value = value["$object_ref"]
                        if not isinstance(value, str) or not value or not chart.get("title"):
                            issues.append({"code": "chart_group_identity_missing", "path": f"{item_path}/charts/{k}",
                                           "message": "Each view requires a chart_id or reference and a title"})
            if kind in {"chart", "external_selector"}:
                chart_id = item.get("chart_id")
                reference = isinstance(chart_id, dict) and set(chart_id) == {"$object_ref"} and isinstance(chart_id["$object_ref"], str) and bool(chart_id["$object_ref"])
                if not reference and (not isinstance(chart_id, str) or not chart_id):
                    issues.append(
                        {
                            "code": "dashboard_item_chart_missing",
                            "path": f"{item_path}/chart_id",
                            "message": "dashboard chart item requires a chart_id",
                        }
                    )
                if not isinstance(item.get("title"), str) or not item.get("title"):
                    issues.append(
                        {
                            "code": "dashboard_item_title_missing",
                            "path": f"{item_path}/title",
                            "message": "dashboard chart item requires a title",
                        }
                    )
                if kind == "external_selector":
                    defaults = item.get("defaults")
                    if not isinstance(defaults, dict) or not defaults:
                        issues.append(
                            {
                                "code": "external_selector_defaults_missing",
                                "path": f"{item_path}/defaults",
                                "message": "external selector requires nonempty dashboard defaults for parameter dispatch",
                            }
                        )
            elif kind == "title" and (not isinstance(item.get("title"), str) or not item.get("title")):
                issues.append(
                    {
                        "code": "dashboard_item_title_missing",
                        "path": f"{item_path}/title",
                        "message": "dashboard title item requires a title",
                    }
                )
            elif kind == "text" and (not isinstance(item.get("text"), str) or not item.get("text")):
                issues.append(
                    {
                        "code": "dashboard_item_text_missing",
                        "path": f"{item_path}/text",
                        "message": "dashboard text item requires text",
                    }
                )
    return issues


def dependency_order(drafts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Stable unbounded topological order for a concrete create batch."""
    by_ref: dict[str, dict[str, Any]] = {}
    position: dict[str, int] = {}
    for index, draft in enumerate(drafts):
        ref = str(draft.get("client_ref") or "")
        if not ref or ref in by_ref:
            raise ValueError("every draft requires a unique client_ref")
        by_ref[ref] = deepcopy(draft)
        position[ref] = index
    dependencies: dict[str, set[str]] = {}
    for ref, draft in by_ref.items():
        deps = {str(value) for value in (draft.get("depends_on") or [])} | object_references(draft)
        draft["depends_on"] = sorted(deps)
        missing = deps - by_ref.keys()
        if missing:
            raise ValueError(f"unknown dependency for {ref}: {sorted(missing)}")
        dependencies[ref] = deps
    ready = sorted((ref for ref, deps in dependencies.items() if not deps), key=position.get)
    result: list[dict[str, Any]] = []
    while ready:
        ref = ready.pop(0)
        result.append(deepcopy(by_ref[ref]))
        for candidate in by_ref:
            if ref in dependencies[candidate]:
                dependencies[candidate].remove(ref)
                if (
                    not dependencies[candidate]
                    and candidate not in {str(item["client_ref"]) for item in result}
                    and candidate not in ready
                ):
                    ready.append(candidate)
        ready.sort(key=position.get)
    if len(result) != len(drafts):
        raise ValueError("dependency cycle in create batch")
    return result


def object_references(value: Any) -> set[str]:
    if isinstance(value, dict):
        if "$object_ref" in value:
            if set(value) != {"$object_ref"} or not isinstance(value["$object_ref"], str) or not value["$object_ref"]:
                raise ValueError("object reference must contain only a nonempty $object_ref")
            return {value["$object_ref"]}
        return set().union(*(object_references(item) for item in value.values()))
    if isinstance(value, list):
        return set().union(*(object_references(item) for item in value))
    return set()


def bind_object_references(value: Any, ids: dict[str, str]) -> Any:
    if isinstance(value, dict):
        if "$object_ref" in value:
            ref = value["$object_ref"]
            if ref not in ids:
                raise ValueError(f"object reference has no verified created ID: {ref}")
            return ids[ref]
        return {key: bind_object_references(item, ids) for key, item in value.items()}
    if isinstance(value, list):
        return [bind_object_references(item, ids) for item in value]
    return value


def manual_input_field_types(snapshot: dict[str, Any]):
    """Exact V2 control paths; never recursively discard similarly named fields."""
    entry = snapshot.get("entry", snapshot)
    prefix = "/entry" if "entry" in snapshot else ""
    for ti, tab in enumerate((entry.get("data") or {}).get("tabs", [])):
        for collection in ("items", "globalItems"):
            for ii, item in enumerate(tab.get(collection, [])):
                data = item.get("data") or {}
                path = f"{prefix}/data/tabs/{ti}/{collection}/{ii}/data"
                controls = [(data, path)] if item.get("type") == "control" else []
                if item.get("type") == "group_control":
                    controls = [(member, f"{path}/group/{gi}") for gi, member in enumerate(data.get("group", []))]
                for control, cp in controls:
                    source = control.get("source") or {}
                    if (control.get("sourceType") == "manual" and source.get("elementType") == "input"
                            and "fieldType" in source):
                        yield source, cp + "/source/fieldType"
