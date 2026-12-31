"""Explicit v3 dashboard extensions layered on top of the selected SDK's wire shape."""
from __future__ import annotations

import re
from collections.abc import Mapping
from copy import deepcopy

from datalens_sdk import ThemedColor

from datalens_dev_mcp.api.schemas import OperationRegistry, ProviderValidator
from datalens_dev_mcp.dashboard.references import check_title_alignment, compile_insights

COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
STYLES = {"background", "border_radius", "pinned"}
PAGE_SETTINGS = {"background", "global_params", "load_only_visible_charts", "widgets_background",
                 "widgets_border_radius", "margins"}


def _colors(value):
    if isinstance(value, str):
        value = {"light": value, "dark": value}
    if (not isinstance(value, dict) or set(value) != {"light", "dark"}
            or not all(isinstance(c, str) and COLOR.fullmatch(c) for c in value.values())):
        raise ValueError("Use a HEX color or light and dark HEX colors")
    return value.copy()


def _radius(value):
    if type(value) is not int or value < 0:
        raise ValueError("border_radius must be a nonnegative integer")
    return value


def item_style(item: Mapping) -> dict:
    style = {}
    for key in ("background", "text_color"):
        if key in item:
            style[key] = ThemedColor(**_colors(item[key]))
    if "pinned" in item:
        value = item["pinned"]
        if type(value) is not bool and value not in ("fixed", "collapsible"):
            raise ValueError("pinned requires a boolean, fixed or collapsible")
        style["pinned"] = value
    if "border_radius" in item:
        style["border_radius"] = _radius(item["border_radius"])
    return style


def page_settings(settings: Mapping, registry: OperationRegistry) -> dict:
    addition = {}
    if "background" in settings:
        addition["backgroundSettings"] = {"color": _colors(settings["background"])}
    if "widgets_background" in settings:
        addition["widgetsSettings"] = {"backgroundSettings": {"color": _colors(settings["widgets_background"])}}
    if "widgets_border_radius" in settings:
        addition.setdefault("widgetsSettings", {})["borderRadius"] = _radius(settings["widgets_border_radius"])
    for key, native in (("global_params", "globalParams"), ("load_only_visible_charts", "loadOnlyVisibleCharts"),
                        ("margins", "margins")):
        if key in settings:
            addition[native] = deepcopy(settings[key])
    if "margins" in addition and (not isinstance(addition["margins"], list) or len(addition["margins"]) != 2):
        raise ValueError("settings/margins requires two numbers")
    supported = (registry.schemas.get("DashDataV2", {}).get("properties", {}).get("settings", {})
                 .get("properties", {}))
    for key, value in addition.items():
        if key not in supported:
            raise ValueError(f"native_feature_unavailable: dashboard/settings/{key}")
        check = ProviderValidator({"components": {"schemas": registry.schemas}, "allOf": [supported[key]]})
        if not check.is_valid(value):
            raise ValueError(f"dashboard/settings/{key}: invalid type or value")
    return addition


def apply_action_targets(tab: dict, spec: Mapping) -> None:
    """Map requested receivers to native ignore edges after SDK assigns widget-tab IDs."""
    sources = {}
    endpoints = {}
    controls = set()
    for native in [*tab["items"], *tab.get("globalItems", [])]:
        identifier = native["id"]
        if native["type"] == "widget":
            endpoints[identifier] = [chart["id"] for chart in native["data"]["tabs"]]
        elif native["type"] == "control":
            controls.add(identifier)
        elif native["type"] == "group_control":
            controls.update(member["id"] for member in native["data"]["group"])
    for item in spec["items"]:
        if item["kind"] == "external_selector" and "consumers" in item:
            owner = item.get("item_id")
            allowed = item["consumers"]
            if (item.get("show_on_tabs", "current") != "current" or owner not in controls
                    or not isinstance(allowed, list) or not allowed
                    or any(not isinstance(t, str) or t not in endpoints for t in allowed)
                    or len(set(allowed)) != len(allowed)):
                raise ValueError("external_selector/consumers requires distinct chart or chart_group item IDs "
                                 "and show_on_tabs=current")
            sources[owner] = {dest for target in allowed for dest in endpoints[target]}
            continue
        if item["kind"] not in {"chart", "chart_group"}:
            continue
        charts = sorted(enumerate(item.get("charts", [item])), key=lambda pair: pair[1].get("order", pair[0]))
        for slot, (_, chart) in enumerate(charts):
            if "filter_targets" not in chart:
                continue
            owner = item.get("item_id")
            targets = chart["filter_targets"]
            if (not owner or owner not in endpoints or not isinstance(targets, list) or not targets
                    or any(not isinstance(t, str) or t not in endpoints for t in targets)):
                raise ValueError("filter_targets requires an item_id and known chart widget IDs on this tab")
            if owner in targets or chart.get("enable_action_params") is False:
                raise ValueError("filter_targets cannot include the source or disable its action parameters")
            source = endpoints[owner][slot]
            sources[source] = {dest for target in targets for dest in endpoints[target]}
    if not sources:
        return
    edges = {(row["from"], row["to"]) for row in tab["connections"]}
    chart_ids = {identifier for group in endpoints.values() for identifier in group}
    for source, targets in sources.items():
        if any((dest, source) in edges for dest in targets):
            setting = "consumers" if source in controls else "filter_targets"
            raise ValueError(f"{setting} conflicts with an explicit ignore connection")
        pending, seen = list(targets), set()
        while pending:
            dest = pending.pop()
            if dest == source:
                raise ValueError("filter_targets would create a cross-filter cycle")
            if dest not in seen:
                seen.add(dest)
                pending.extend(sources.get(dest, set()))
        # A selector's declared chart audience must not change how other
        # selectors supply each other's option lists.
        all_ids = chart_ids if source in controls else chart_ids | controls
        for dest in sorted(all_ids - targets - {source}):
            if (dest, source) not in edges:
                tab["connections"].append({"kind": "ignore", "from": dest, "to": source})


def complete_tab(tab: dict, spec: Mapping, registry: OperationRegistry) -> None:
    titles = [item for item in spec["items"] if item["kind"] == "title"]
    if any("horizontal_alignment" in item for item in titles):
        # The SDK assigns IDs to unnamed titles and moves shared controls out of items.
        native = [item for item in tab["items"] if item["type"] == "title"]
        for source, target in zip(titles, native, strict=True):
            if "horizontal_alignment" in source:
                if source.get("item_id") and source["item_id"] != target["id"]:
                    raise ValueError("Dashboard title ID changed during conversion")
                target["data"]["horizontalAlignment"] = source["horizontal_alignment"]
        check_title_alignment(native, (), registry, "createDashboard")
    if "fixed_header_collapsed_default" in spec:
        value = spec["fixed_header_collapsed_default"]
        support = registry.schemas.get("DashTabV2", {}).get("properties", {}).get("settings", {})
        if "fixedHeaderCollapsedDefault" not in support.get("properties", {}):
            raise ValueError("native_feature_unavailable: fixed_header_collapsed_default")
        if type(value) is not bool:
            raise ValueError("fixed_header_collapsed_default requires a boolean")
        tab.setdefault("settings", {})["fixedHeaderCollapsedDefault"] = value
    compile_insights(tab, spec, registry)
    apply_action_targets(tab, spec)
