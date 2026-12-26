"""Apply recipe placement metadata to a new 36-column dashboard, before SDK validation."""
from __future__ import annotations

import re
from itertools import groupby

from datalens_dev_mcp.api.errors import InputContractError
from datalens_dev_mcp.assets.hints import hint_text


def single_list_load(registry, *, apply: bool, dataset_list: bool) -> bool:
    """26.10 already loads the list when mounting an immediately applied dataset filter."""
    return dataset_list and not apply and registry.enterprise_wizard_26_10


def _placements(policy):
    if not isinstance(policy, dict) or set(policy) - {"charts", "optimize_selectors"}:
        raise InputContractError("adaptive_layout requires charts and/or optimize_selectors")
    if not isinstance(policy.get("optimize_selectors", False), bool):
        raise InputContractError("adaptive_layout/optimize_selectors requires a boolean")
    specs = policy.get("charts", [])
    if not isinstance(specs, list):
        raise InputContractError("adaptive_layout/charts requires a list")
    charts = {}
    for row in specs:
        if not isinstance(row, dict) or set(row) - {"chart_id", "family", "placement"}:
            raise InputContractError("adaptive_layout/charts supports chart_id, family and placement")
        key = row.get("chart_id")
        if not isinstance(key, str) or not key or key in charts:
            raise InputContractError("adaptive_layout requires distinct chart IDs")
        placement = row.get("placement", {})
        if not isinstance(placement, dict) or not isinstance(placement.get("title", {}), dict):
            raise InputContractError("adaptive_layout requires recipe placement metadata")
        height = placement.get("suggested_height", 1)
        if type(height) is not int or height < 1:
            raise InputContractError("adaptive_layout requires a positive suggested_height in grid rows")
        charts[key] = row
    return charts


def _reflow(layout, requested):
    """Reserve the tallest requested slot per item. Keep each horizontal row together."""
    if not requested:
        return
    # The SDK emits floats and some imported grids use fractional boundaries.
    lefts = {box["x"] for box in layout}
    bottom = {x: 0 for x in lefts}
    for y, cells in groupby(sorted(layout, key=lambda box: box["y"]), key=lambda box: box["y"]):
        row = list(cells)
        spans = [[x for x in lefts if cell["x"] <= x < cell["x"] + cell["w"]] for cell in row]
        top = max(y, *(bottom[x] for span in spans for x in span))
        for cell, span in zip(row, spans, strict=True):
            cell["y"] = top
            cell["h"] = max(cell["h"], requested.get(cell["i"], 1))
            for x in span:
                bottom[x] = top + cell["h"]


def _definition(item):
    if item["type"] != "text":
        return False
    text = item["data"].get("text", "").strip()
    return bool(re.fullmatch(r"\*\*[^*\n]+\*\*\s*\n+[^\n]{1,160}", text))


def _align_definitions(items, boxes, cards, heights):
    # Only pair a short definition with an adjacent KPI in the same reserved row.
    for item in items:
        if not _definition(item) or item["id"] not in boxes:
            continue
        text = boxes[item["id"]]
        for key in cards:
            kpi = boxes.get(key)
            if not kpi or text["y"] != kpi["y"] or text["h"] != kpi["h"]:
                continue
            if text["x"] + text["w"] != kpi["x"] and kpi["x"] + kpi["w"] != text["x"]:
                continue
            if text["w"] >= 6 and text["h"] >= 4:
                item["data"]["autoHeight"] = False
                heights[item["id"]] = heights.get(key, kpi["h"])


def _hints(node):
    if "hint" in node:
        node["hint"] = hint_text(node["hint"])


def adapt_dashboard(data, policy, registry, *, typed=False):
    """Called only on an isolated SDK document when adaptive placement was requested."""
    charts = _placements(policy)
    missing = set(charts)
    for key, row in charts.items():
        if row.get("family") == "tab_navigation":
            from datalens_dev_mcp.dashboard.navigation import install_menu

            install_menu(data, key, row.get("placement", {}))
    for tab in data["tabs"]:
        boxes = {box["i"]: box for box in tab["layout"]}
        heights, cards = {}, set()
        for item in [*tab["items"], *tab.get("globalItems", [])]:
            body = item.get("data", {})
            _hints(body)
            if item["type"] == "group_control":
                members = body.get("group", [])
                for member in members:
                    _hints(member.get("source", {}))
                lists = any(member.get("sourceType") == "dataset" and
                            member.get("source", {}).get("elementType") == "select" for member in members)
                if not typed and policy.get("optimize_selectors") and single_list_load(
                        registry, apply=body.get("buttonApply", False), dataset_list=lists):
                    body["updateControlsOnChange"] = False
            if item["type"] != "widget":
                continue
            tabs = body.get("tabs", [])
            for view in tabs:
                _hints(view)
                key = view.get("chartId")
                if key not in charts:
                    continue
                missing.discard(key)
                row = charts[key]
                slot = row.get("placement", {})
                item_id = item["id"]
                if len(tabs) == 1 and slot.get("title", {}).get("owner") == "body":
                    body["hideTitle"] = True
                if len(tabs) == 1 and row.get("family") == "kpi_sparkline":
                    cards.add(item_id)
                if "suggested_height" in slot:
                    heights[item_id] = max(heights.get(item_id, 1), slot["suggested_height"])
        _align_definitions(tab["items"], boxes, cards, heights)
        _reflow(tab["layout"], heights)
    if missing:
        raise InputContractError("adaptive_layout refers to charts outside the dashboard")
