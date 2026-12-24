"""Report v3. Preserve native slide, layout and widget IDs across addressed edits."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from datalens_dev_mcp.api.discovery import unavailable
from datalens_dev_mcp.api.errors import (
    DataLensApiError,
    InputContractError,
    UncertainWriteError,
    WritePreconditionError,
)
from datalens_dev_mcp.dashboard.native import apply_action_targets
from datalens_dev_mcp.dashboard.references import check_widget_references


def _index(rows, field, label):
    result = {}
    if not isinstance(rows, list):
        raise InputContractError(f"Report {label} must be a list")
    for row in rows:
        key = row.get(field) if isinstance(row, dict) else None
        if not isinstance(key, str) or not key or key in result:
            raise InputContractError(f"Report {label} requires distinct nonempty {field} values")
        result[key] = row
    return result


def _validate_content(data: dict, *, new: bool) -> None:
    if not isinstance(data, dict):
        raise InputContractError("Report requires a data document")
    if new and {"version", "schemeVersion", "description"} & set(data):
        raise InputContractError("Use report.description for annotation. Omit legacy version fields")
    slides = _index(data.get("slides"), "id", "slides")
    groups = _index(data.get("slideGroups"), "id", "slideGroups")
    order = data.get("slidesOrder")
    if (
        not slides
        or not isinstance(order, list)
        or not all(isinstance(s, str) for s in order)
        or len(order) != len(slides)
        or set(order) != slides.keys()
    ):
        raise InputContractError("slidesOrder must contain every slide ID exactly once")
    settings = data.get("slideSettings")
    if not isinstance(settings, dict) or not settings.keys() <= slides.keys():
        raise InputContractError("slideSettings must use existing slide IDs")
    for group in groups.values():
        items = _index(group.get("items"), "id", "group items")
        layout = _index(group.get("layout"), "i", "layout")
        if items.keys() != layout.keys():
            raise InputContractError("Every report layout must address its own items exactly once")
        for position in layout.values():
            if any(position.get(k, 0) <= 0 for k in ("h", "w")):
                raise InputContractError("Report item width and height must be positive")
        endpoints = set(items)
        for item in items.values():
            content = item.get("data", {})
            if item.get("type") == "widget":
                tabs = _index(content.get("tabs"), "id", "widget tabs")
                if not tabs or sum(tab.get("isDefault") is True for tab in tabs.values()) > 1:
                    raise InputContractError("Each report widget needs charts and at most one default tab")
                if endpoints.intersection(tabs):
                    raise InputContractError("Ambiguous report widget tab ID")
                endpoints.update(tabs)
            if item.get("type") == "group_control":
                endpoints.update(_index(content.get("group"), "id", "selectors"))
        for edge in group.get("connections", []):
            if edge.get("from") not in endpoints or edge.get("to") not in endpoints or edge["from"] == edge["to"]:
                raise InputContractError("Report connections require distinct endpoints in the slide group")


def _filters(data, filters):
    """Translate explicitly directed filtering to DataLens ignore edges, without widening the targets."""
    groups = _index(data["slideGroups"], "id", "slideGroups")
    for key, choices in filters.items():
        if key not in groups or not isinstance(choices, dict):
            raise InputContractError("filter_targets must be keyed by group ID and then by widget tab ID")
        items = []
        known = set()
        group = groups[key]
        for native in group["items"]:
            if native["type"] != "widget":
                continue
            charts = []
            for tab in native["data"]["tabs"]:
                known.add(tab["id"])
                chart = {}
                if tab["id"] in choices:
                    chart["filter_targets"] = choices[tab["id"]]
                    tab["enableActionParams"] = True
                charts.append(chart)
            items.append({"kind": "chart_group", "item_id": native["id"], "charts": charts})
        if not set(choices) <= known:
            raise InputContractError("Unknown source tab in report filter_targets")
        apply_action_targets(group, {"items": items})


def prepare_report(spec: dict, name: str, destination: dict, registry) -> dict:
    if not isinstance(spec, dict) or set(spec) - {"data", "meta", "description", "filter_targets"}:
        raise InputContractError("Use report.data, optional meta, description and filter_targets")
    data = deepcopy(spec.get("data"))
    _validate_content(data, new=True)
    check_widget_references(data, registry, "createReport")
    _filters(data, spec.get("filter_targets", {}))
    if registry.get("createReport").get("legacy_format"):
        # The verified Public API v2 request uses ReportData v1. Keep the author draft portable.
        data["version"] = 1
    body = {"data": data, "meta": spec.get("meta")}
    if "description" in spec:
        body["annotation"] = {"description": spec["description"]}
    if destination.get("workbook_id") and not (destination.get("path") or destination.get("collection_id")):
        body.update(workbookId=destination["workbook_id"], name=name)
    elif (path := destination.get("path")) and not (destination.get("workbook_id") or destination.get("collection_id")):
        body["key"] = path.rstrip("/") + "/" + name
    else:
        raise InputContractError("Report creation requires one workbook_id or folder path")
    registry.validate("createReport", body)
    return body


def edit_report(current: dict, patch: dict) -> tuple[dict, dict]:
    """Apply a non-structural patch by native IDs and retain every other field."""
    from datalens_dev_mcp.objects.write import semantic_merge

    proposed = deepcopy(current)
    data = proposed["data"]
    groups = _index(data["slideGroups"], "id", "slideGroups")
    for edit in patch.get("edits", []):
        group = groups.get(edit["group_id"])
        if not group:
            raise InputContractError("Unknown slide group")
        key = edit["item_id"]
        item = _index(group["items"], "id", "items").get(key)
        if not item:
            raise InputContractError("Unknown report item in selected slide group")
        if "data" in edit:
            if "tab_id" in edit:
                tab = _index(item["data"].get("tabs"), "id", "widget tabs").get(edit["tab_id"])
                if tab is None or "id" in edit["data"]:
                    raise InputContractError("An existing tab_id is required. Its identity cannot be patched")
                tab.update(semantic_merge(tab, edit["data"]))
            else:
                if "tabs" in edit["data"]:
                    raise InputContractError("Use tab_id to patch a chart in an existing widget")
                item["data"] = semantic_merge(item["data"], edit["data"])
        if "layout" in edit:
            layout = _index(group["layout"], "i", "layout")
            layout[key].update(edit["layout"])
    for name, key in (
        ("slide_settings", "slideSettings"),
        ("visual_settings", "visualSettings"),
        ("slides_order", "slidesOrder"),
    ):
        if name in patch:
            data[key] = semantic_merge(data[key], patch[name])
    if "description" in patch:
        proposed["annotation"] = {**(proposed.get("annotation") or {}), "description": patch["description"]}
    _validate_content(data, new=False)
    changed = {k: proposed[k] for k in ("annotation", "data") if proposed.get(k) != current.get(k)}
    return proposed, changed


def read_report(api, object_id, branch, revision_id=None) -> dict:
    """getReport has no branch argument. Pin a branch pointer to the returned revId."""
    body = {"entryId": object_id}
    if revision_id:
        body["revId"] = revision_id
    first = api.read("getReport", body)["entry"]
    if first.get("entryId") != object_id:
        raise DataLensApiError("Report identity mismatch", remote_code="identity_mismatch", stage="response_validation")
    key = "savedId" if branch == "saved" else "publishedId"
    selected = revision_id or first.get(key)
    if not selected:
        raise unavailable("revision_unavailable", "This report has no requested revision", "getReport")
    entry = first
    if not revision_id and first.get("revId") != selected:
        entry = api.read("getReport", {"entryId": object_id, "revId": selected})["entry"]
    if (
        entry.get("entryId") != object_id
        or entry.get("revId") != selected
        or not revision_id
        and entry.get(key) != selected
    ):
        raise DataLensApiError(
            "Report branch or identity changed during read",
            remote_code="identity_mismatch",
            stage="response_validation",
        )
    return entry


def create_report(api, registry, draft, name, destination):
    body = prepare_report(draft["report"], name, destination, registry)
    entry = api.write("createReport", body)["entry"]
    if (
        not entry.get("entryId")
        or entry.get("scope") != "report"
        or "workbookId" in body
        and body["workbookId"] != entry.get("workbookId")
        or "key" in body
        and entry.get("key") != body["key"]
    ):
        raise UncertainWriteError("Report creation returned an unexpected identity", method="createReport")
    return {
        "object_id": entry["entryId"],
        "object": entry,
        "backend": "public_api_adapter",
        "expected_readback": {key: body[key] for key in ("data", "meta", "annotation") if key in body},
    }


def save_report(api, object_id: str, snapshot: dict[str, Any], *, publish: bool) -> dict:
    expected = snapshot.get("revId")
    if not expected or snapshot.get("entryId") != object_id or snapshot.get("savedId") != expected:
        raise WritePreconditionError("Report requires the observed saved ID and revision")
    _validate_content(snapshot.get("data"), new=False)
    latest = read_report(api, object_id, "saved")
    if latest["revId"] != expected:
        raise WritePreconditionError("Report changed after preparation")
    body = {
        "entryId": object_id,
        "data": snapshot["data"],
        "meta": snapshot["meta"],
        "mode": "publish" if publish else "save",
    }
    if snapshot.get("annotation") and "description" in snapshot["annotation"]:
        body["annotation"] = {"description": snapshot["annotation"]["description"]}
    if publish:
        # revId selects the stored revision. A save with this field would discard the proposed content.
        body["revId"] = expected
    result = api.write("updateReport", body)["entry"]
    if result["entryId"] != object_id:
        raise UncertainWriteError("Report write returned a different identity", method="updateReport")
    return {"object_id": object_id, "object": result, "backend": "public_api_adapter"}
