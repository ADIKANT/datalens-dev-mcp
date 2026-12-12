"""Synthetic authoring regressions, checked through the same public and SDK paths as writes."""
from copy import deepcopy

from datalens_sdk import DataLensClientYC, EntryLocation
from test_validate_drafts import VALID_EDITOR

from datalens_dev_mcp import server
from datalens_dev_mcp.authoring.recipes import compile_recipe
from datalens_dev_mcp.authoring.typed_graph import dashboard_builder
from datalens_dev_mcp.editor.formatting import format_editor_payload
from datalens_dev_mcp.sdk import validate_drafts
from datalens_dev_mcp.wizard.authoring import resolve_wizard_presentation


def test_diagnostics_are_nonblocking():
    editor = deepcopy(VALID_EDITOR)
    editor["tabs"]["prepare.js"] = (
        "function calculateShare(a, b) { return b === 0 ? null : (a / b) * 100; }\n"
        "module.exports = {value: calculateShare(5, 20)};"
    )
    editor["tabs"]["sources.js"] = "const connection = Editor.getId('connection'); module.exports = {};"
    result = server.dl_editor_validate(draft=editor)
    assert result["ok"], result
    assert {"js_function_comment_missing", "js_connector_comment_missing"} <= {
        item["code"] for item in result["warnings"] if item["path"] and item["message"]
    }


def test_missing_widget_hint_nonblocking():
    draft = {"client_ref": "dashboard", "object_type": "dashboard", "name": "Synthetic dashboard",
             "dashboard": {"tabs": [{"title": "Overview", "items": [
                 {"kind": "chart", "item_id": "item", "chart_id": "chart", "title": "Orders", "at": [0, 0, 12, 8]}]}]}}
    result = validate_drafts([draft])
    assert result["ok"], result
    assert "widget_hint_missing" in {warning["code"] for warning in result["warnings"]}


def test_changed_source_keeps_other_tab_verbatim():
    current = {"entry": {"data": {"sources": "module.exports={};", "prepare": "module.exports={a:1};"}}}
    patch = {"tabs": {"sources.js": "module.exports={};", "prepare.js": "module.exports={a:2};"}}
    revised = format_editor_payload(patch, "editor_chart", current=current)
    assert revised["tabs"]["sources.js"] == patch["tabs"]["sources.js"]
    assert revised["tabs"]["prepare.js"] != patch["tabs"]["prepare.js"]


def test_generated_svg_and_defaults():
    bindings = {"metric": {"label": "Trend"}, "date": {}, "comparison": {"method": "previous_window"}, "prepared_data": {
        "comparisonCategories": ["2025-12-31"],
        "categories": ["2026-01-01"], "series": [{"name": "Value", "type": "line", "values": [1], "comparisonValues": [1]}]}}
    draft = compile_recipe("period_series", bindings)["draft"]
    code = draft["tabs"]["prepare.js"]
    assert max(len(line) for line in code.splitlines() if "<" in line) < 240
    assert any("а" <= c <= "я" for c in code)
    visual = draft["visual_contract"]
    assert visual["labels"]["percent_precision"] == 0
    assert visual["tooltip"]["hide_zero_multi"] and visual["legend"]["hide_empty_series"]


def test_hide_single_measure_legend():
    result, _ = resolve_wizard_presentation({"visualization": "line", "roles": {"x": ["date"], "y": ["value"]}})
    assert result["legend"] == "hide"


def _item(item):
    with DataLensClientYC(auth=None) as client:
        builder = dashboard_builder(client, {"tabs": [{"title": "Overview", "items": [item]}]},
                                    name="Overview", location=EntryLocation.workbook("synthetic"))
        from datalens_sdk.converter.dashboard import DashboardConverter
        wire = DashboardConverter.from_domain_create(builder.to_spec()).to_payload()
        return wire["entry"]["data"]["tabs"][0]["items"][0]["data"]


def test_selector_widths():
    group = _item({"kind": "selector_group", "item_id": "filters", "at": [0, 0, 36, 2],
                   "members": [{"item_id": key, "title": key, "param_name": key, "element": "input",
                                "width_percent": width, "row": 1} for key, width in zip("abc", [37, 30, 27])]})
    assert [str(m["width"]).rstrip("%") for m in group["group"]] == ["37", "30", "27"]
    assert all("row" not in m for m in group["group"])


def test_chart_group():
    item = _item({"kind": "chart_group", "item_id": "views", "at": [0, 0, 36, 12],
                  "charts": [{"chart_id": k, "title": k, "hint": "About " + k, "main": k == "a"}
                             for k in "abc"]})
    assert [m["chartId"] for m in item["tabs"]] == ["a", "b", "c"]
    assert all("About " + tab["chartId"] in str(tab) for tab in item["tabs"])


def test_commented_parameter_export() -> None:
    matrix = compile_recipe(
        "comparison_matrix",
        {
            "dataset_id": "dataset-synthetic",
            "fields": [
                {"guid": "priority", "title": "Priority"},
                {"guid": "current", "title": "Current"},
                {"guid": "previous", "title": "Previous"},
            ],
            "rows": [{"field_guid": "priority"}],
            "metric": {"field_guid": "current"},
            "comparison": {"field_guid": "previous"},
            "selectors": [
                {
                    "param_name": "priority_filter",
                    "field_guid": "priority",
                    "default": [],
                    "empty_selection": "all",
                }
            ],
        },
    )["draft"]
    matrix.update(client_ref="matrix", name="Matrix")
    selector = compile_recipe(
        "selector",
        {
            "parameter": {"name": "priority_filter", "default": []},
            "options": ["Blocker"],
            "consumers": ["matrix"],
        },
    )["draft"]
    selector.update(client_ref="selector", name="Selector")

    matrix["tabs"]["params.js"] = "// Область фильтра\n" + matrix["tabs"]["params.js"]
    result = validate_drafts([matrix, selector])

    assert result["ok"] is True
