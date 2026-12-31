"""Typed selectors are compiled by the same path for validation and transport."""
import json
from copy import deepcopy
from pathlib import Path

import pytest

from datalens_dev_mcp.api.schemas import OperationRegistry
from datalens_dev_mcp.api.sdk_adapter import prepare_dashboard_wire
from datalens_dev_mcp.authoring.validation import validate_drafts


def example(*members):
    return {"object_type": "dashboard", "name": "Controls", "client_ref": "overview", "dashboard": {
        "description": "Operational controls",
        "tabs": [{"title": "Overview", "items": [{
            "kind": "selector_group", "item_id": "controls", "at": [0, 0, 36], "reset_button": True,
            "members": [dict({"item_id": f"item{i}", "param_name": f"filter{i}", "title": f"Filter {i}"},
                             **spec) for i, spec in enumerate(members)]
        }]}]}}


def compiled(draft, edition, registry=None):
    registry = registry or OperationRegistry.load(edition)
    wire = json.loads(prepare_dashboard_wire(
        draft, {"workbook_id": "synthetic"}, installation=edition, registry=registry,
    ))
    registry.validate("createDashboard", wire)
    entry = wire["entry"]
    assert entry["annotation"]["description"] == "Operational controls"
    assert "schemeVersion" not in entry
    return entry["data"]["tabs"][0]["items"][0]["data"]


@pytest.mark.parametrize("version", ["2", "3"])
def test_title_alignment_follows_the_selected_dashboard_contract(version):
    from datalens_dev_mcp.api.discovery import feature_summary

    doc = example({"element": "input"})
    items = doc["dashboard"]["tabs"][0]["items"]
    guide = Path(__file__).parents[2] / "skills/datalens-dashboard/references/composition.md"
    section = guide.read_text(encoding="utf-8").split("## Align a heading")[1]
    heading = json.loads(section.split("```json")[1].split("```")[0])
    items[:0] = [
        {"kind": "title", "title": "Summary", "at": [0, 2, 12, 2], "show_in_toc": True},
        {**heading, "at": [12, 2, 12, 2], "size": "l", "hint": "Units sold."},
        {"kind": "title", "title": "Summary", "at": [24, 2, 12, 2], "horizontal_alignment": "right",
         "item_id": "last"},
    ]
    original = deepcopy(doc)
    for edition in ("yacloud", "enterprise"):
        registry = OperationRegistry.load(edition, version)
        features = feature_summary(registry)["features"]
        for method in ("createDashboard", "updateDashboard", "createReport", "updateReport"):
            assert ("horizontalAlignment" in features[method]) == (edition == "yacloud")
        result = validate_drafts([doc], installation=edition, registry=registry)
        if edition == "enterprise":
            assert not result["ok"] and "native_feature_unavailable" in str(result)
            continue
        assert result["ok"], result
        wire = json.loads(prepare_dashboard_wire(doc, {"workbook_id": "book"}, installation=edition, registry=registry))
        tab, = wire["entry"]["data"]["tabs"]
        first, middle, last = [i["data"] for i in tab["items"] if i["type"] == "title"]
        assert first["showInTOC"] and "horizontalAlignment" not in first
        assert middle["horizontalAlignment"] == "center" and middle["size"] == "l" and middle["showInTOC"]
        assert middle["hint"]["text"] == "Units sold" and last["horizontalAlignment"] == "right"
    assert doc == original
    items[1]["horizontal_alignment"] = "middle"
    invalid = validate_drafts([doc], installation="yacloud", registry=OperationRegistry.load("yacloud", version))
    assert not invalid["ok"] and "horizontalAlignment" in str(invalid)


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_installed_rankings_are_visible_together_and_exclude_only_the_list_selector(edition, request):
    guide = Path(__file__).parents[2] / "skills/datalens-dashboard/references/report-decisions.md"
    example = guide.read_text(encoding="utf-8").split("## Two rankings and a local selector")[1]
    tab = json.loads(example.split("```json")[1].split("```")[0])
    draft = {"name": "Deliveries", "client_ref": "overview", "object_type": "dashboard",
             "dashboard": {"tabs": [tab]}}
    registry = (request.getfixturevalue("enterprise_26_10").registry if edition == "enterprise"
                else OperationRegistry.load(edition))
    check = validate_drafts([draft], installation=edition, registry=registry)
    assert check["ok"] and not check["provider_writes"], check
    wire = json.loads(prepare_dashboard_wire(draft, {"workbook_id": "book"}, installation=edition, registry=registry))
    registry.validate("createDashboard", wire)
    native, = wire["entry"]["data"]["tabs"]
    layout = {box["i"]: box for box in native["layout"]}
    boxes = [layout[key] for key in ("areas", "count", "rate", "detail", "list")]
    shared, count, rate, local, table = boxes
    assert shared["y"] + shared["h"] <= count["y"] == rate["y"]
    assert count["x"] + count["w"] <= rate["x"]
    assert max(box["y"] + box["h"] for box in (count, rate)) <= local["y"]
    assert local["y"] + local["h"] == table["y"]
    items = {item["id"]: item["data"] for item in native["items"]}
    area, = items["areas"]["group"]
    scope, = items["detail"]["group"]
    assert area["defaults"] == {"area": []}
    assert scope["defaults"] == {"detail_scope": ["С опозданием"]}
    views = {key: items[key]["tabs"][0] for key in ("count", "rate", "list")}
    assert all(not view["params"] and view["chartId"] == key + "-chart" for key, view in views.items())
    # Empty connections would silently broadcast the local choice to both denominators.
    assert {(row["from"], row["to"], row["kind"]) for row in native["connections"]} == {
        (views[key]["id"], scope["id"], "ignore") for key in ("count", "rate")
    }


def test_selector_row_reserves_measured_button_space_and_preserves_manual_widths():
    # Native controls leave 502 px in a half-width group at the desktop grid minimum.
    # Buttons take 84.3 and 95.1 px including their own spacing, even with short labels.
    draft = example({"element": "input", "hint": "Pick a group"}, {"element": "input"})
    group = draft["dashboard"]["tabs"][0]["items"][0]

    def widths():
        data = compiled(draft, "yacloud")
        return [float(child["width"]) for child in data["group"]]

    for columns, inner in [(18, 502), (36, 1032)]:
        group["at"][2] = columns
        for apply, reset in [(False, False), (False, True), (True, False), (True, True)]:
            group.update(apply_button=apply, reset_button=reset, update_on_change=not apply)
            used = inner * sum(widths()) / 100 + 84.3 * reset + 95.1 * apply
            assert inner * 0.96 < used < inner
            assert not any(w["code"] == "selector_row_overflow" for w in validate_drafts([draft])["warnings"])
    group["at"][2] = 18
    group["members"][0]["width_percent"] = 35
    assert widths()[0] == 35
    group["members"][1]["width_percent"] = 50
    assert widths() == [35, 50]
    warnings = [v for v in validate_drafts([draft])["warnings"] if v["code"] == "selector_row_overflow"]
    assert len(warnings) == 1 and "85%" in warnings[0]["message"]

    # When two buttons barely fit alone, leave space for another row instead of a 1% control.
    group["at"][2] = 8
    group["members"] = group["members"][:1]
    group["members"][0].pop("width_percent")
    assert widths() == [99]
    entry = json.loads(prepare_dashboard_wire(draft, {"workbook_id": "synthetic"}, installation="yacloud"))["entry"]
    assert entry["data"]["tabs"][0]["layout"][0]["h"] == 4


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize("state", [True, False, "true", "false"])
def test_switch_uses_native_string_and_placement(edition, state):
    draft = example({"element": "switch", "default_value": state, "hint": "Compare against last week"})
    data = compiled(draft, edition)
    member = data["group"][0]
    assert data["buttonReset"] and not data["buttonApply"]
    assert member["source"]["elementType"] == "switch"
    assert member["source"]["defaultValue"] == member["defaults"]["filter0"] == str(state).lower()
    assert member["source"]["showHint"] and member["source"]["titlePlacement"] == "left"
    assert member["placementMode"] == "%"
    assert validate_drafts([draft], installation=edition)["ok"]


@pytest.mark.parametrize("state", [None, "0", "yes", 1, [], "True"])
def test_switch_rejects_non_binary_default(state):
    assert not validate_drafts([example({"element": "switch", "default_value": state})])["ok"]


def test_switch_fallback_is_reported_and_compiled():
    reg = deepcopy(OperationRegistry.load("enterprise"))
    definition = reg.schemas["DashControlElementV2"]
    union = "oneOf" if "oneOf" in definition else "anyOf"
    definition[union] = [x for x in definition[union] if "switch" not in str(x)]
    draft = example({"element": "switch", "default_value": False})
    result = validate_drafts([draft], installation="enterprise", registry=reg)
    assert result["ok"], result
    assert "native_feature_unavailable" in {warning["code"] for warning in result["warnings"]}
    raw = json.loads(prepare_dashboard_wire(draft, {"workbook_id": "synthetic"}, installation="enterprise", registry=reg))
    reg.validate("createDashboard", raw)
    assert raw["entry"]["data"]["tabs"][0]["items"][0]["data"]["group"][0]["source"]["elementType"] == "checkbox"


def test_manual_date_only_retains_supported_type():
    draft = example({"element": "date", "field_type": "date", "default_value": "2026-12-01"})
    group = compiled(draft, "yacloud")["group"]
    assert group[0]["source"]["fieldType"] == "date"
    assert not validate_drafts([example({"element": "input", "field_type": "date"})])["ok"]


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_global_selectors_are_not_lost_when_placed_outside_items(edition):
    draft = example({"element": "switch", "default_value": True, "width_percent": 37},
                    {"element": "input", "width_percent": 30}, {"element": "input", "width_percent": 27})
    draft["dashboard"]["tabs"][0]["items"][0]["show_on_tabs"] = "all"
    tab = json.loads(prepare_dashboard_wire(draft, {"workbook_id": "synthetic"},
                                          installation=edition))["entry"]["data"]["tabs"][0]
    assert not tab["items"]
    controls = tab["globalItems"][0]["data"]
    assert controls["group"][0]["source"]["elementType"] == "switch"
    assert [m["width"] for m in controls["group"]] == ["37", "30", "27"]


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_themed_groups_and_charts_limit_cross_filter_to_the_requested_target(edition):
    theme = {"light": "#ffffff", "dark": "#222222"}
    draft = example({"element": "input"})
    spec = draft["dashboard"]
    spec["settings"] = {"global_params": {"period": ["p"]}, "background": theme, "load_priority": "selectors",
                        "max_concurrent_requests": 4, "autoupdate_interval": 300}
    tab = spec["tabs"][0]
    tab.update(aliases=[["field-guid", "filter0"]], fixed_header_collapsed_default=True)
    tab["items"] += [
        {"kind": "title", "title": "Overview", "item_id": "headline", "at": [0, 2, 24, 2],
         "text_color": {"light": "#222222", "dark": "#ffffff"}, "background": theme, "pinned": "fixed"},
        {"kind": "chart_group", "item_id": "show", "at": [0, 4, 24, 12], "background": theme, "charts": [
            {"chart_id": "trend", "title": "Trend", "main": True, "hint": "Per day", "filter_targets": ["detail"]},
            {"chart_id": "raw", "title": "Values", "hint": "Value per group"}]},
        {"kind": "chart", "item_id": "detail", "at": [24, 4, 12, 12], "chart_id": "detail",
         "title": "Detail", "hint": "Selected rows"},
        {"kind": "chart", "item_id": "other", "at": [0, 16, 36, 8], "chart_id": "other",
         "title": "Independent", "hint": "All rows", "border_radius": 6},
    ]
    wire = json.loads(prepare_dashboard_wire(draft, {"workbook_id": "synthetic"}, installation=edition))
    OperationRegistry.load(edition).validate("createDashboard", wire)
    data = wire["entry"]["data"]
    assert data["settings"]["globalParams"] == {"period": ["p"]}
    assert data["settings"]["backgroundSettings"]["color"] == theme
    tab = data["tabs"][0]
    assert tab["settings"]["fixedHeaderCollapsedDefault"] is True
    assert tab["items"][1]["data"]["textSettings"]["color"]["light"] == "#222222"
    assert tab["items"][2]["data"]["backgroundSettings"]["color"] == theme
    first, second = tab["items"][2]["data"]["tabs"]
    assert first["enableActionParams"] and not second.get("enableActionParams", False)
    excluded = {row["from"] for row in tab["connections"] if row["kind"] == "ignore" and row["to"] == first["id"]}
    assert tab["items"][4]["data"]["tabs"][0]["id"] in excluded
    assert tab["items"][3]["data"]["tabs"][0]["id"] not in excluded
    assert "item0" in excluded
    assert "filter_targets" not in str(wire)
    assert validate_drafts([draft], installation=edition)["ok"]
    spec["tabs"][0]["items"][3]["filter_targets"] = ["show"]
    assert "cycle" in str(validate_drafts([draft], installation=edition)).lower()


def test_inner_tab_patch_keeps_neighbors_and_requires_one_default():
    from datalens_dev_mcp.api.errors import InputContractError
    from datalens_dev_mcp.dashboard.composition import apply_dashboard_patch

    tabs = [{"id": "a", "chartId": "one", "title": "A", "params": {}, "isDefault": True, "future": [1]},
            {"id": "b", "chartId": "two", "title": "B", "params": {}, "isDefault": False}]
    before = {"entry": {"data": {"tabs": [{"id": "page", "items": [
        {"type": "widget", "id": "widget", "data": {"tabs": deepcopy(tabs)}}]}]}}}
    edits = [{"id": "b", "patch": {"hint": "Sum by day", "enableHint": True}}]
    delta = {"tabs": [{"id": "page", "items": {"update": [{"id": "widget", "charts": {"update": edits}}]}}]}
    after, _ = apply_dashboard_patch(before, delta)
    changed = after["entry"]["data"]["tabs"][0]["items"][0]["data"]["tabs"]
    assert changed[0] == tabs[0] and changed[1]["hint"] == "Sum by day"
    assert before["entry"]["data"]["tabs"][0]["items"][0]["data"]["tabs"] == tabs
    edits[0]["patch"]["isDefault"] = True
    with pytest.raises(InputContractError):
        apply_dashboard_patch(before, delta)


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_apply_review_follows_effective_buttons_not_dependent_selector_updates(installation, request, edition):
    site = installation() if edition == "yacloud" else request.getfixturevalue("enterprise_26_10")
    draft = example({"element": "select", "options": ["North", "South"], "default_value": "North"})
    group = draft["dashboard"]["tabs"][0]["items"][0]
    draft["dashboard"]["presentation"] = {"selector": {"apply": True}}

    for apply, reset, dependent in [(None, True, True), (True, False, False), (False, True, False)]:
        if apply is not None:
            group["apply_button"] = apply
        group.update(reset_button=reset, update_on_change=dependent)
        original = deepcopy(draft)
        result = site.invoke("editor_validate", drafts=[draft])
        assert result["ok"] and result["provider_writes"] == 0 and not site.calls
        assert result["proof_level"] == "static_validity_only"
        wire = compiled(draft, edition, site.registry)
        assert wire["buttonApply"] is (apply is not False)
        assert wire["buttonReset"] is reset
        assert wire["updateControlsOnChange"] is dependent
        assert wire["group"][0]["defaults"] == {"filter0": ["North"]}
        checks = [w["path"] for w in result["warnings"] if w["code"] == "selector_apply_unverified"]
        assert checks == ([] if apply is False else ["drafts/0/dashboard/tabs/0/items/0/apply_button"])
        assert draft == original


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_external_selector_limits_broadcast_to_real_widget_tabs(edition):
    draft = example({"element": "input"})
    tab = draft["dashboard"]["tabs"][0]
    control = {"kind": "external_selector", "item_id": "period", "title": "Range", "at": [0, 3, 36, 3],
               "chart_id": "range-id", "defaults": {"start": [], "end": []}, "consumers": ["live"]}
    tab["items"].extend([
        control,
        {"kind": "chart_group", "item_id": "static", "at": [0, 6, 18, 8], "charts": [
            {"chart_id": "snapshot", "title": "Total", "main": True}, {"chart_id": "breakdown", "title": "Detail"}]},
        {"kind": "chart", "item_id": "live", "chart_id": "series", "title": "Daily", "at": [18, 6, 18, 8]},
    ])

    def native():
        wire = json.loads(prepare_dashboard_wire(draft, {"workbook_id": "book"}, installation=edition))
        OperationRegistry.load(edition).validate("createDashboard", wire)
        return wire["entry"]["data"]["tabs"][0]

    original = deepcopy(draft)
    saved = native()
    snapshot_tabs = {c["id"] for c in saved["items"][2]["data"]["tabs"]}
    assert [(edge["kind"], edge["from"], edge["to"]) for edge in saved["connections"]] == [
        ("ignore", widget, "period") for widget in sorted(snapshot_tabs)]
    assert original == draft
    tab["connections"] = [{"from": "static", "to": "period"}]
    assert len(native()["connections"]) == 2
    tab["connections"] = [{"from": "live", "to": "period"}]
    with pytest.raises(ValueError, match="consumers"):
        native()
    tab.pop("connections")
    for targets in ([], ["missing"], ["period"], ["live", "live"]):
        control["consumers"] = targets
        with pytest.raises(ValueError, match="consumers"):
            native()
    del control["consumers"]
    assert not native()["connections"]


def test_native_date_range_reserves_value_space_and_one_extra_row_for_top_titles():
    draft = example({"element": "date", "field_type": "date", "title_placement": "top",
                     "default_value": {"start": "2025-12-01", "end": "2026-11-30"}},
                    *[{"element": "input", "title_placement": "top"} for _ in range(3)])
    control = draft["dashboard"]["tabs"][0]["items"][0]

    def view():
        wire = json.loads(prepare_dashboard_wire(draft, {"workbook_id": "book"}, installation="yacloud"))
        tab = wire["entry"]["data"]["tabs"][0]
        members = tab["items"][0]["data"]["group"]
        return tab["layout"][0]["h"], [float(member["width"]) for member in members]

    height, widths = view()
    assert height == 3 and 24 <= widths[0] <= 32 and min(widths[1:]) >= 18
    assert sum(widths) <= 90
    control["at"].append(2)
    assert any(w["code"] == "selector_height_review" for w in validate_drafts([draft])["warnings"])
    control["at"][-1] = 5
    for member, width in zip(control["members"], [26, 21, 21, 22], strict=True):
        member["width_percent"] = width
    assert view() == (5, [26, 21, 21, 22])


@pytest.mark.parametrize("default", ["month", ["month"], []])
def test_segmented_uses_only_declared_controls_keeps_defaults_and_labels(default):
    choice = {"element": "segmented", "all_option": "include", "all_option_index": 0,
              "options": [{"title": "This week", "value": "week"}, {"title": "This month", "value": "month"}],
              "default_value": default, "hint": "Select a period"}
    draft = example(choice, {"element": "select", "options": ["Extra"]})
    original = deepcopy(draft)
    check = validate_drafts([draft])
    assert check["ok"], check
    segmented, neighbor = compiled(draft, "yacloud")["group"]
    source = segmented["source"]
    assert source["elementType"] == "segmented" and source["allOption"] == "include" and source["allOptionIndex"] == 0
    assert source["acceptableValues"] == choice["options"] and source["defaultValue"] == default
    assert segmented["defaults"] == {"filter0": [default] if isinstance(default, str) else default}
    assert "multiselectable" not in source and neighbor["source"]["elementType"] == "select"
    assert draft == original
    assert not validate_drafts([draft], installation="enterprise")["ok"]


def test_segmented_rejects_silent_fallback_and_invalid_defaults(installation):
    site = installation()
    choice = {"element": "segmented", "options": ["day", "month"], "default_value": "day"}
    for override in ({"default_value": ""}, {"default_value": [""]}, {"default_value": "week"},
                     {"default_value": None}, {"all_option_index": -1}, {"all_option": "other"},
                     {"multiselect": True}, {"element": "input", "all_option": "include"}):
        check = site.invoke("editor_validate", drafts=[example({**choice, **override})])
        assert not check["ok"], (override, check)
    legacy = deepcopy(site.registry)
    legacy.schemas["DashControlElementV2"]["oneOf"].pop(1)
    failure = validate_drafts([example(choice)], registry=legacy)
    assert not failure["ok"] and "native_feature_unavailable" in str(failure), failure
    assert not site.calls


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_persistent_image_keeps_alt_and_ratio_but_cannot_embed_a_secret_or_invalid_url(edition):
    draft = example()
    picture = {"kind": "image", "item_id": "chart-key", "at": [0, 0, 8, 4], "alt": "Sales target legend",
               "src": "https://storage.yandexcloud.net/example/legend.png?version=4"}
    draft["dashboard"]["tabs"][0]["items"] = [picture]
    assert compiled(draft, edition) == {"alt": picture["alt"], "src": picture["src"], "preserveAspectRatio": True}
    picture["preserve_aspect_ratio"] = False
    assert compiled(draft, edition)["preserveAspectRatio"] is False
    for url in ("https:///path", "https://user:do-not-print@example.org/legend.png", "http://example.org",
                "https://example.org/\\name", "https://example.org/?X-Amz-Signature=do-not-print",
                "https://example.org/?%61ccess_token=do-not-print", "https://example.org/#token=do-not-print"):
        picture["src"] = url
        result = validate_drafts([draft], installation=edition)
        assert not result["ok"] and "do-not-print" not in str(result), url.split(":")[0]
