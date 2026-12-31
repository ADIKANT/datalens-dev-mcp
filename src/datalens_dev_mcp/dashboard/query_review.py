"""Count declared consumers on a typed tab, independently of executed statements."""

from __future__ import annotations

from collections.abc import Mapping

from datalens_dev_mcp.editor.formatting import EDITOR_TYPES


def _default_view(item):
    views = item.get("charts", [item])
    for view in views:
        if view.get("main", view.get("default")):
            return view
    # The SDK uses the first chart after stable ordering when no default is marked.
    return min(enumerate(views), key=lambda pair: pair[1].get("order", pair[0]))[1]


def tab_workload(dashboard, by_ref):
    """Use only explicit bindings. Never interpret a saved ID as a draft reference."""
    tabs = dashboard["tabs"]
    controls = [[] for _ in tabs]
    for i, tab in enumerate(tabs):
        for item in tab["items"]:
            if item["kind"] not in {"selector_group", "external_selector"}:
                continue
            scope = item.get("show_on_tabs", "current")
            if scope == "current":
                controls[i].append(item)
            else:
                for j, target in enumerate(tabs):
                    if scope == "all" or target.get("tab_id") in scope:
                        controls[j].append(item)

    return [_tab_row(i, tab, controls[i], by_ref) for i, tab in enumerate(tabs)]


def _tab_row(i, tab, controls, by_ref):
    def bound(identifier):
        if isinstance(identifier, Mapping):
            return by_ref.get(identifier.get("$object_ref"))
        return None

    groups = {}
    row = {"tab_index": i, "default_views": 0, "alternate_views": 0, "unresolved_views": 0,
           "editor_views": 0, "wizard_views": 0, "ql_views": 0,
           "tables_with_totals": 0, "dataset_lists": 0, "external_selectors": 0}

    def group(identifier):
        if isinstance(identifier, str):
            key, index = ("saved", identifier), None
        else:
            dataset = bound(identifier)
            if not dataset or dataset[0]["object_type"] != "dataset":
                return None
            index = dataset[1]["index"]
            key = ("draft", index)
        return groups.setdefault(key, {"dataset_index": index, "wizard_views": 0,
                                      "tables_with_totals": 0, "dataset_lists": 0})

    for item in tab["items"]:
        if item["kind"] not in {"chart", "chart_group"}:
            continue
        row["default_views"] += 1
        row["alternate_views"] += len(item.get("charts", [item])) - 1
        chart = bound(_default_view(item)["chart_id"])
        kind = chart[0]["object_type"] if chart else None
        if kind in EDITOR_TYPES:
            row["editor_views"] += 1
            continue
        if kind == "ql_chart":
            row["ql_views"] += 1
            continue
        spec = chart[0]["wizard"] if kind == "wizard_chart" else None
        source = group(spec["dataset_id"]) if spec else None
        if source is None:
            row["unresolved_views"] += 1
            continue
        row["wizard_views"] += 1
        totals = (spec.get("table") or {}).get("totals") is True
        row["tables_with_totals"] += totals
        if source["dataset_index"] is None:
            source.setdefault("first_chart_index", chart[1]["index"])
        source["wizard_views"] += 1
        source["tables_with_totals"] += totals
    for control in controls:
        if control["kind"] == "external_selector":
            row["external_selectors"] += 1
            continue
        for member in control["members"]:
            if member.get("dataset_id") and member.get("element", "select") == "select":
                row["dataset_lists"] += 1
                if (source := group(member["dataset_id"])) is not None:
                    source["dataset_lists"] += 1
    row["shared_datasets"] = [
        g for g in groups.values() if g["wizard_views"] and g["wizard_views"] + g["dataset_lists"] > 1
    ]
    return row
