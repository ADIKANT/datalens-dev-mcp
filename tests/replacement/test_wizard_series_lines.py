"""Native line styling on synthetic SDK payloads and targeted data changes."""
from copy import deepcopy

import pytest
from test_native_wizard import DATE, REVENUE, SECOND, draft, visual

from datalens_dev_mcp.api.schemas import OperationRegistry
from datalens_dev_mcp.authoring.validation import validate_drafts
from datalens_dev_mcp.wizard.native import apply_native, validate_native_change, wizard_features

A, B = REVENUE["guid"], SECOND["guid"]
ROLES = {"x": [DATE["guid"]], "y": [A, B]}
STYLES = {A: "Solid", B: "Dash"}
TITLES = {A: "Observed", B: "Target"}
COLORS = {A: "#395AC4", B: "#AD5C36"}


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_assign_dashes_by_measure_without_changing_labels_or_colors(edition):
    opts = {
        "roles": ROLES, "measure_dashes": STYLES, "series_titles": TITLES,
        "measure_colors": COLORS, "axis_settings": {"x": {"labels_view": "vertical", "date_format": "DD.MM"}},
    }
    if edition == "yacloud":
        opts["line_settings"] = {"lineWidth": 3}
    before = deepcopy(opts)
    result = validate_drafts([draft("line", **opts)], installation=edition)
    assert result["ok"], result
    v = visual("line", edition, **opts)
    assert opts == before
    assert v["shapes"]["items"] == v["colors"]["items"] == [
        {"title": "Measure Names", "type": "PSEUDO", "data_type": "string"}]
    style = v["shapes"]["settings"]
    assert style["mountedShapes"] == {"Observed": "Solid", "Target": "Dash"}
    assert style.get("lineWidth") == (3 if edition == "yacloud" else None)
    assert ("interpolation" in style) == (edition == "yacloud")
    assert v["colors"]["settings"]["mountedColors"] == {"Observed": COLORS[A], "Target": COLORS[B]}
    assert v["x"]["settings"]["labelsView"] == "vertical"
    assert v["x"]["settings"]["axisLabelDateFormat"] == "DD.MM"
    assert "commonLineSettings" not in style


def test_dashes_follow_the_verified_title_on_the_secondary_axis():
    v = visual("line", roles={"x": ROLES["x"], "y": [A], "y2": [B]}, measure_dashes={B: "Dot", A: "Solid"})
    assert v["shapes"]["settings"]["mountedShapes"] == {"Revenue": "Solid", "Orders": "Dot"}
    assert not visual("line", roles=ROLES)["shapes"]["items"]


@pytest.mark.parametrize("invalid", [
    {}, None, [], {A: "Solid"}, {A: "Solid", B: "dotted"}, {A: "Dash", B: []},
    {A: "Dash", "another-guid": "Solid"}, {A: "Dash", B: 3}, {"Observed": "Solid", "Target": "Dash"},
])
def test_invalid_measure_dashes_are_rejected_in_a_draft(invalid):
    r = validate_drafts([draft("line", roles=ROLES, measure_dashes=invalid)])
    assert not r["ok"] and "measure_dashes" in str(r)


@pytest.mark.parametrize("kind,options", [
    ("line", {"roles": {"x": ROLES["x"], "y": [A]}, "measure_dashes": {A: "Solid"}}),
    ("line", {"roles": {**ROLES, "colors": [DATE["guid"]]}}),
    ("line", {"gradient": {"minimum": 0, "maximum": 30}}),
    ("line", {"series_titles": {A: "Orders"}}),
    ("line", {"roles": {**ROLES, "y2": [B]}}), ("area", {}), ("column", {}),
])
def test_incompatible_roles_and_visuals(kind, options):
    config = {"measure_dashes": STYLES, "roles": ROLES, **options}
    assert not validate_drafts([draft(kind, **config)])["ok"]


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_capabilities_describe_only_available_controls(edition):
    registry = OperationRegistry.load(edition)
    features = wizard_features("line", registry)["settings"]
    assert features["shapes.settings.mountedShapes"] == "object"
    assert "vertical" in features["x.settings.labelsView"]
    assert "shapes.settings.mountedShapes" not in wizard_features("column", registry)["settings"]
    assert "x.settings.labelsView" not in wizard_features("indicator", registry)["settings"]


@pytest.mark.parametrize("orientation", ["auto", "horizontal", "vertical", "angle"])
def test_axis_label_orientation_is_independent_of_number_format(orientation):
    v = visual("line", axis_settings={"y": {"labels_view": orientation, "precision": 2}})
    assert v["y"]["settings"]["labelsView"] == orientation
    assert v["y"]["settings"]["axisLabelFormatting"]["precision"] == 2


@pytest.mark.parametrize("orientation", [False, None, "rotated", 45, "45deg"])
def test_diff_catches_invalid_orientation_when_creating_the_setting(orientation):
    before = {"data": {"visualization": {"type": "line"}}}
    after = deepcopy(before)
    after["data"]["visualization"]["x"] = {"settings": {"labelsView": orientation}}
    with pytest.raises(ValueError, match="labelsView"):
        validate_native_change(before, after, OperationRegistry.load())


def test_new_dash_value_must_be_recognized_but_existing_extensions_survive():
    before = {"data": {"visualization": {"type": "line", "shapes": {
        "settings": {"mountedShapes": {"Past": "FutureStyle", "Forecast": "Dash"}}}}}}
    after = deepcopy(before)
    items = after["data"]["visualization"]["shapes"]["settings"]["mountedShapes"]
    for item in ("Dot", "LongDash", "ShortDashDot", "auto"):
        items["Forecast"] = item
        validate_native_change(before, after, OperationRegistry.load())
        assert items["Past"] == "FutureStyle"
    items["Forecast"] = "BrokenDash"
    with pytest.raises(ValueError, match="mountedShapes"):
        validate_native_change(before, after, OperationRegistry.load())


def test_offline_authoring_checks_that_the_active_schema_supports_dash_assignment():
    registry = OperationRegistry.load()
    registry.schemas = deepcopy(registry.schemas)
    from datalens_dev_mcp.wizard.native import _branch, _path

    node = _path(_branch(registry, "line"), "shapes.settings", registry)
    assert node["properties"].pop("mountedShapes")
    with pytest.raises(ValueError, match="native_feature_unavailable"):
        apply_native({"roles": ROLES, "measure_dashes": STYLES}, registry, {"type": "line"})


def test_dashes_do_not_unlock_unsupported_line_width_on_an_older_contract():
    obj = draft("line", roles=ROLES, measure_dashes=STYLES, line_settings={"lineWidth": 3})
    result = validate_drafts([obj], installation="enterprise")
    assert not result["ok"] and "native_feature_unavailable" in str(result) and "lineWidth" in str(result)


def test_no_competing_shape_encoding():
    obj = draft("line", roles={**ROLES, "shapes": [DATE["guid"]]}, measure_dashes=STYLES)
    assert not validate_drafts([obj])["ok"]


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize("kind,axis", [("line", "x"), ("column", "x"), ("bar", "y")])
def test_distinct_date_ticks_are_bound_to_the_real_role(edition, kind, axis):
    request = {axis: {"mode": "discrete", "date_format": "DD.MM", "labels_view": "auto"}}
    before = deepcopy(request)
    chart = visual(kind, edition, axis_settings=request)
    assert request == before
    slot = chart[axis]
    assert slot["items"] == [{**DATE, "format": "DD.MM"}]
    assert slot["settings"]["axisModeMap"] == {DATE["guid"]: "discrete"}
    assert slot["settings"]["labelsView"] == "auto"
    settings = wizard_features(kind, OperationRegistry.load(edition))["settings"]
    assert set(settings[f"{axis}.settings.axisModeMap"]) == {"continuous", "discrete"}


@pytest.mark.parametrize("mode", [False, "AUTO", None, "daily", []])
def test_unknown_scale_mode_fails_early(mode):
    assert not validate_drafts([draft("line", axis_settings={"x": {"mode": mode}})])["ok"]


def test_date_axis_mode_keeps_number_format_and_scale_types_separate():
    line = visual("line", axis_settings={"x": {"mode": "continuous", "date_format": "MMM YY"}})
    assert line["x"]["items"] == [DATE]
    assert line["x"]["settings"]["axisModeMap"] == {DATE["guid"]: "continuous"}
    assert line["x"]["settings"]["axisLabelDateFormat"] == "MMM YY"
    for axis, style in (("y", {"mode": "discrete"}), ("x", {"mode": "discrete", "limits": [0, 10]})):
        assert not validate_drafts([draft("line", axis_settings={axis: style})])["ok"]
    metrics = {"x": [A], "y": [B], "points": [DATE["guid"]]}
    invalid = draft("scatter", roles=metrics, axis_settings={"x": {"mode": "discrete", "date_format": "MMM"}})
    assert not validate_drafts([invalid])["ok"]


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize(("setting", "patch"), [
    ("labelsView", {"x": {"settings": {"labelsView": "upside-down"}}}),
    ("axisModeMap", {"x": {"settings": {"axisModeMap": {"date-guid": "temporal"}}}}),
    ("axisModeMap", {"x": {"settings": {"axisModeMap": {"removed": "discrete"}}}}),
    ("mountedShapes", {"shapes": {"settings": {"mountedShapes": {"Observed": "invalid"}}}}),
])
def test_incompatible_settings_fail_before_provider_write(edition, setting, patch, tmp_path, monkeypatch):
    from test_wizard_label_placement import editor

    from datalens_dev_mcp import server

    view = {"type": "line", "x": {"items": [DATE]}}
    writer = editor(tmp_path, monkeypatch, edition, {"entry": {"data": {"visualization": view}}})
    body = {"entry": {"data": {"visualization": patch}}}
    with pytest.raises(ValueError, match=setting):
        server.dl_object_diff("wizard_chart", "chart", body)
    change = {"object_type": "wizard_chart", "object_id": "chart", "patch": body, "expected_revision": "rev"}
    item = writer.update_objects([change])["results"][0]
    assert item["dispatch_state"] == "not_dispatched" and item["effect_outcome"] == "not_applied"
    assert setting in item["error"] and not writer.backend.calls


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_discover_line_contract_in_public_tools(edition):
    from datalens_dev_mcp import server

    args = {"installation": edition, "visualization": "line"}
    result = server.call_tool("dl_capabilities", args)["structuredContent"]
    view = result["visualization"]
    assert result["ok"] and {"Solid", "Dash", "Dot"} <= set(view["measure_dashes"])
    assert {"horizontal", "vertical", "angle"} <= set(view["settings"]["x.settings.labelsView"])
    assert "measure_dashes" not in wizard_features("area", OperationRegistry.load(edition))


def test_opaque_tick_config_survives_changes_to_another_field():
    v = {"type": "line", "x": {"items": [DATE], "settings": {
        "axisModeMap": {"legacy": "future", DATE["guid"]: "continuous"}, "labelsView": "future"}}}
    before = {"data": {"visualization": v}}
    after = deepcopy(before)
    after["data"]["visualization"]["x"]["settings"]["axisModeMap"][DATE["guid"]] = "discrete"
    validate_native_change(before, after, OperationRegistry.load())
    assert after["data"]["visualization"]["x"]["settings"]["axisModeMap"]["legacy"] == "future"
