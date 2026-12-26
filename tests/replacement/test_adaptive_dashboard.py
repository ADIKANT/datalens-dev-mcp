"""Compare the effective SDK payload with the supplied snapshot and its declared layout."""
import json
from copy import deepcopy

import pytest
from test_dashboard_controls_v3 import compiled, example

from datalens_dev_mcp.api.sdk_adapter import prepare_dashboard_import, prepare_dashboard_wire
from datalens_dev_mcp.authoring.validation import validate_drafts


def selector():
    return example({"dataset_id": "items", "element": "select", "param_name": None,
                    "field": {"guid": "area", "type": "DIMENSION", "data_type": "string"}})


def test_enterprise_starts_dataset_lists_once_with_automatic_apply(enterprise_26_10):
    site = enterprise_26_10
    draft = selector()
    original = deepcopy(draft)
    wire = compiled(draft, "enterprise", site.registry)
    assert wire["updateControlsOnChange"] is False and not wire["buttonApply"] and wire["buttonReset"]
    assert wire["group"][0]["defaults"] == {"area": []}
    assert draft == original
    assert compiled(draft, "yacloud")["updateControlsOnChange"]
    manual = example({"element": "select", "options": ["North", "South"]})
    assert compiled(manual, "enterprise", site.registry)["updateControlsOnChange"]
    draft["dashboard"]["tabs"][0]["items"][0]["update_on_change"] = True
    assert compiled(draft, "enterprise", site.registry)["updateControlsOnChange"]


def layout_draft(registry):
    draft = selector()
    items = draft["dashboard"]["tabs"][0]["items"]
    items[0].update(update_on_change=True)
    items.extend([
        {"kind": "chart", "chart_id": "regions", "title": "Regions", "item_id": "table",
         "at": [0, 5, 22, 6], "hint": "Rates. All orders."},
        {"kind": "chart", "chart_id": "other", "title": "Other", "item_id": "trend",
         "at": [22, 5, 14, 10]},
        {"kind": "text", "item_id": "definition", "text": "**Meaning**\n\nSome text.",
         "at": [0, 15, 12, 4], "auto_height": True},
        {"kind": "chart", "chart_id": "rate", "title": "Rate", "item_id": "kpi",
         "at": [12, 15, 8, 4]},
        {"kind": "text", "item_id": "other", "text": "Notes.", "at": [20, 15, 16, 4],
         "auto_height": True},
    ])
    before = json.loads(prepare_dashboard_wire(draft, {"workbook_id": "synthetic"},
                                               installation="enterprise", registry=registry))["entry"]
    before.update(version=2, entryId="source")
    return {"object_type": "dashboard", "name": "Overview", "client_ref": "overview", "snapshot": before,
            "adaptive_layout": {"optimize_selectors": True, "charts": [
                {"chart_id": "regions", "family": "editor_table", "placement": {"suggested_height": 14}},
                {"chart_id": "rate", "family": "kpi_sparkline", "placement": {"title": {"owner": "body"}}}
            ]}}


def test_adapted_import_is_opt_in_and_preview_matches_create(enterprise_26_10, tmp_path):
    registry = enterprise_26_10.registry
    draft = layout_draft(registry)
    table = next(i for i in draft["snapshot"]["data"]["tabs"][0]["items"] if i["id"] == "table")
    table["data"]["tabs"][0]["hint"] = "Rates. All orders."
    before = deepcopy(draft)
    snapshot = draft["snapshot"]
    assert prepare_dashboard_import(snapshot, registry) == snapshot
    result = validate_drafts([draft], registry=registry, installation="enterprise",
                             destination={"workbook_id": "synthetic"}, output_dir=str(tmp_path))
    assert result["ok"], result
    files = list(tmp_path.glob("*.json"))
    assert len(files) == 1
    projected = json.loads(files[0].read_bytes())
    data = projected["entry"]["data"]
    prepared = prepare_dashboard_import(snapshot, registry, adaptive_layout=draft["adaptive_layout"])
    assert prepared["data"] == data
    assert draft == before
    assert prepare_dashboard_import(prepared, registry, adaptive_layout=draft["adaptive_layout"]) == prepared
    tab, = data["tabs"]
    box = {row["i"]: row for row in tab["layout"]}
    assert box["table"]["h"] == 14 and box["trend"]["h"] == 10
    assert {box[item]["y"] for item in ["definition", "other", "kpi"]} == {19}
    contents = {item["id"]: item["data"] for item in tab["items"]}
    assert contents["controls"]["updateControlsOnChange"] is False
    assert contents["kpi"]["hideTitle"]
    assert contents["definition"]["autoHeight"] is False and contents["other"]["autoHeight"]
    assert contents["definition"]["text"].endswith("text.")
    assert contents["table"]["tabs"][0]["hint"] == "Rates. All orders"
    assert data["settings"] == snapshot["data"]["settings"]


def test_invalid_height_cannot_resize_a_different_object(enterprise_26_10):
    draft = layout_draft(enterprise_26_10.registry)
    row = draft["adaptive_layout"]["charts"][0]
    for setting in [{"chart_id": "missing"}, {"placement": {"suggested_height": -1}}]:
        draft["adaptive_layout"]["charts"][0] = {**row, **setting}
        with pytest.raises(ValueError, match="adaptive_layout"):
            prepare_dashboard_import(draft["snapshot"], enterprise_26_10.registry,
                                     adaptive_layout=draft["adaptive_layout"])


def test_menu_uses_every_local_link_and_rejects_changed_content_and_missing_targets(enterprise_26_10):
    from test_editor_templates import runtime

    from datalens_dev_mcp.authoring.recipes import compile_recipe
    from datalens_dev_mcp.dashboard.adaptive import adapt_dashboard

    menu = {"id": "start", "title": "Home", "items": [
        {"id": key, "type": "text", "data": {"text": content}} for key, content in [
            ("a", "### [Revenue](?tab=sales)"), ("b", "### [Lead](?tab=group)"),
            ("c", "[Orders](?tab=details)\n\n[Regions](?tab=areas)")]],
        "layout": [{"i": "a", "x": 0, "y": 0}, {"i": "b", "x": 0, "y": 4}, {"i": "c", "x": 0, "y": 6}]}
    initial = {"settings": {}, "tabs": [menu] + [{"id": tab, "items": [], "layout": []}
                                                for tab in ["sales", "group", "details", "areas"]]}
    args = {"object_name": "Menu", "origin": "https://example.org", "parameter_name": "root",
            "prepared_data": {"tab": menu}}
    draft = compile_recipe("tab_navigation", args)["draft"]
    view = runtime(draft, params={"root": ["demo"]}, width=1200)
    assert view["html"].count('href="https://example.org/demo?tab=') == 4
    assert "align-items:center;justify-content:center;text-align:center" in view["html"]
    assert "href=" not in runtime(draft, params={"root": ["../unknown"]})["html"]
    data = deepcopy(initial)
    policy = {"charts": [{"family": "tab_navigation", "chart_id": "links", "placement": draft["placement"]}]}
    registry = enterprise_26_10.registry
    adapt_dashboard(data, policy, registry)
    assert data["settings"]["globalParams"] == {"root": []}
    assert data["tabs"][0]["items"][0]["data"]["tabs"][0]["chartId"] == "links"
    assert data["tabs"][1:] == initial["tabs"][1:]
    data = deepcopy(initial)
    data["tabs"].pop()
    with pytest.raises(ValueError, match="missing tab"):
        adapt_dashboard(data, policy, registry)
    menu["items"][0]["data"]["text"] = "### [Revised](?tab=sales)"
    with pytest.raises(ValueError, match="differs"):
        adapt_dashboard(initial, policy, registry)
    menu["items"][0]["data"]["text"] = "### [Revised](https://example.org)"
    with pytest.raises(ValueError, match="local tab links"):
        compile_recipe("tab_navigation", args)
