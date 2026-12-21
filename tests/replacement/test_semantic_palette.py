"""Project colors stay attached to keys across filters and chart technologies."""
import json
import subprocess
from copy import deepcopy

import pytest
from test_l02_api_sdk import SequenceTransport, _config
from test_native_wizard import visual
from test_visual_fidelity import render

from datalens_dev_mcp.api.client import DataLensApiClient
from datalens_dev_mcp.api.errors import DataLensApiError, error_response
from datalens_dev_mcp.authoring.profiles import get_authoring_defaults
from datalens_dev_mcp.authoring.recipes import compile_recipe
from datalens_dev_mcp.dashboard.composition import apply_dashboard_patch
from datalens_dev_mcp.wizard.authoring import resolve_wizard_presentation

PLAN = {
    "brand": ["#164982", "#D49C52"],
    "style": "pastel",
    "measures": {"m-now": None, "m-target": "#635287"},
    "dimensions": {"team": {"A": None, "B": None}, "class": {"A": None, "B": None}},
    "seeds": {"team": "#2168C9"},
}


def defaults(plan):
    return get_authoring_defaults(explicit={"color_plan": plan}, user_config_path="/nonexistent/colors")


def test_project_plan_respects_pins_and_partitions_the_keys():
    colors = defaults(PLAN)["values"]["color_plan"]
    assert colors["measures"] == {"m-now": "#164982", "m-target": "#635287"}
    assert colors["dimensions"]["team"] != colors["dimensions"]["class"]
    tones = [*colors["measures"].values(), *colors["signals"].values(),
             *(c for table in colors["dimensions"].values() for c in table.values())]
    assert len(tones) == len(set(tones))
    assert colors == defaults(colors)["values"]["color_plan"]
    assert colors == defaults({**PLAN, "dimensions": {"class": {"B": None, "A": None},
                                                      "team": {"B": None, "A": None}}})["values"]["color_plan"]
    assert colors["dimensions"] != defaults({**PLAN, "style": "muted"})["values"]["color_plan"]


def test_editor_and_wizard_pick_same_class_color_when_only_one_key_is_left():
    spec = {"visualization": "line", "roles": {"x": ["day"], "y": ["m-now"], "colors": ["class"]},
            "presentation": {"color_plan": PLAN}}
    native, _ = resolve_wizard_presentation(spec)
    assert native["dimension_colors"] == defaults(PLAN)["values"]["color_plan"]["dimensions"]["class"]
    assert native["legend_position"] == "top"
    for key, color in native["dimension_colors"].items():
        html = render("period_series", {"metric": {}, "date": {}, "comparison": {}, "prepared_data": {
            "categories": ["I", "II"], "series": [{"name": key, "type": "bar", "values": [1, 3]}]}},
            {"width": 800, "height": 320}, {"color_plan": {**PLAN, "series_dimension": "class"}})
        assert color in html
    other = {**spec, "roles": {"x": ["day"], "y": ["m-target", "m-now"]}}
    chart, _ = resolve_wizard_presentation(other)
    assert chart["measure_colors"] == {"m-now": "#164982", "m-target": "#635287"}


def test_manual_cross_role_collision_is_a_warning():
    plan = deepcopy(PLAN)
    plan["dimensions"]["team"]["A"] = "#635287"
    result = defaults(plan)
    assert result["ok"] and result["values"]["color_plan"]["dimensions"]["team"]["A"] == "#635287"
    assert any(w["code"] == "color_role_collision" and w["path"].endswith("/team/A")
               for w in result["warnings"])


@pytest.mark.parametrize("kind", ["line", "area", "bar", "column"])
def test_unpinned_series_share_a_neutral_palette_in_both_engines(kind):
    from datalens_dev_mcp.assets.recipes import expand_fragments

    measures = list("abcdefgh") + ["Объем", "Приход", "📦"]
    axis, other = ("x", "y") if kind == "bar" else ("y", "x")
    chart, _ = resolve_wizard_presentation({
        "visualization": kind, "roles": {axis: measures[::-1], other: ["day"]},
    })
    js = expand_fragments("// @include seriesColors\n")
    js += "\nconst keys = " + json.dumps(measures) + "; const color = seriesColors({},keys);"
    js += "console.log(JSON.stringify(Object.fromEntries(keys.map(k => [k, color(k)]))));"
    editor = json.loads(subprocess.check_output(["node", "-e", js], text=True))
    assert chart["measure_colors"] == editor
    assert len(set(editor.values())) == len(measures)
    assert not set(editor.values()).intersection({"#E15759", "#59A14F", "#147657", "#BA3548"})


def test_default_series_keep_partial_pins_and_reserve_signals():
    from datalens_dev_mcp.assets.recipes import expand_fragments

    measures = ["a", *(str(i) for i in range(25))]
    plan = {"measures": {"a": "#226699"}, "signals": {"positive": "#6666C2"}}
    chart, _ = resolve_wizard_presentation({
        "visualization": "line", "roles": {"x": ["date"], "y": measures}, "presentation": {"color_plan": plan},
    })
    assert chart["measure_colors"]["a"] == "#226699"
    assert "#6666C2" not in chart["measure_colors"].values()
    js = expand_fragments("// @include seriesColors\n")
    js += f"\nconst keys = {json.dumps(measures)}; const color = seriesColors({json.dumps(plan)},keys);"
    js += "console.log(JSON.stringify(Object.fromEntries(keys.map(k => [k, color(k)]))));"
    assert chart["measure_colors"] == json.loads(subprocess.check_output(["node", "-e", js], text=True))


def test_description_and_widgets_travel_in_one_addressed_change():
    for annotation in (None, {"unknown": 42, "description": "old"}):
        current = {"entry": {"annotation": annotation, "data": {"tabs": [{"id": "t"}, {"id": "keep"}]}}}
        new, intended = apply_dashboard_patch(current, {"description": "Method", "tabs": [
            {"id": "t", "patch": {"title": "Summary"}}]})
        assert current["entry"]["annotation"] == annotation
        assert new["entry"]["annotation"] == {**(annotation or {}), "description": "Method"}
        assert intended["entry"]["annotation"]["description"] == "Method"
        assert new["entry"]["data"]["tabs"] == [{"id": "t", "title": "Summary"}, {"id": "keep"}]


def test_chart_gateway_timeout_survives_without_retrying_an_expensive_query():
    failure = DataLensApiError("Gateway Timeout", method="getChartData", http_status=504,
                               request_id="check-504", response_received=True)
    transport = SequenceTransport([failure, {}])
    with pytest.raises(DataLensApiError) as caught:
        DataLensApiClient(_config(), transport=transport).read("getChartData", {"chartId": "example"})
    assert len(transport.calls) == 1
    response = error_response(caught.value)
    assert response["request_id"] == "check-504"
    assert "dl_dataset_preview" in response["next_action"] and response["http_status"] == 504


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_real_native_projection_and_chart_overrides(edition):
    presentation = {"color_plan": {"measures": {"revenue-guid": "#135A93", "orders-guid": "#7257A8"}}}
    settings = {"presentation": presentation, "roles": {"x": ["date-guid"], "y": ["orders-guid", "revenue-guid"]}}
    chart = visual("line", edition, **settings)
    assert chart["chartSettings"]["legendPosition"] == "top"
    assert set(chart["colors"]["settings"]["mountedColors"].values()) == {"#135A93", "#7257A8"}
    override = {"revenue-guid": "#268686", "orders-guid": "#916743"}
    revised = visual("line", edition, **settings, legendPosition="bottom", measure_colors=override)
    assert revised["chartSettings"]["legendPosition"] == "bottom"
    assert set(revised["colors"]["settings"]["mountedColors"].values()) == set(override.values())
    assert visual("indicator", edition, presentation=presentation)["chartSettings"]["metricFontColor"] == "#135A93"


@pytest.mark.parametrize("plan", [
    {"brand": ["white"]}, {"style": []}, {"style": "random"}, {"seeds": {"region": None}},
    {"signals": {"trend": "#345678"}}, {"dimensions": {"d": ["x"]}}, {"series_dimension": "absent"},
    {"measures": {"": None}}, {"measures": {"a": "url(#unsafe)"}}, {"alias": {}},
])
def test_invalid_contract_is_actionable(plan):
    with pytest.raises((TypeError, ValueError), match="color_plan"):
        defaults(plan)


def test_scoped_profile_and_declared_series_color(tmp_path):
    import json

    project = tmp_path / ".datalens"
    project.mkdir()
    plan = {"dimensions": {"group": {"A": "#EACCBD"}, "unit": {"not-bound": "#456789"}}}
    (project / "authoring.json").write_text(json.dumps({"version": 2, "defaults": {"color_plan": plan}}))
    values = {"stacked": True, "categories": ["Jan", "Feb"], "series": [{"name": "A", "type": "bar", "values": [4, 6]}]}
    bindings = {"metric": {}, "date": {}, "comparison": {}, "prepared_data": values}
    draft = compile_recipe("period_series", bindings, {"color_plan": {"series_dimension": "group"}},
                           project_root=tmp_path, user_config_path="/nonexistent/colors")["draft"]
    assert "not-bound" not in draft["tabs"]["prepare.js"]
    assert "#EACCBD" in draft["tabs"]["prepare.js"]
    assert draft["tabs"] == compile_recipe("period_series", bindings, draft["visual_contract"])["draft"]["tabs"]
    size = {"width": 800, "height": 360}
    html = render("period_series", bindings, size, draft["visual_contract"])
    assert 'fill="#000000"' in html
    values["series"][0]["color"] = "#51334E"
    html = render("period_series", bindings, size, draft["visual_contract"])
    assert "#51334E" in html and "#EACCBD" not in html


def test_pinned_maps_keep_old_assignments_after_a_domain_expands():
    plan = defaults(PLAN)["values"]["color_plan"]
    expanded = deepcopy(plan)
    expanded["dimensions"]["team"]["0"] = None
    colors = defaults(expanded)["values"]["color_plan"]
    for role, names in plan["dimensions"].items():
        assert names.items() <= colors["dimensions"][role].items()


def test_dense_domain_does_not_recycle_colors():
    result = defaults({"dimensions": {"code": {str(i): None for i in range(12)}}})
    assert len(set(result["values"]["color_plan"]["dimensions"]["code"].values())) == 12
    assert any(w["code"] == "color_domain_dense" for w in result["warnings"])


@pytest.mark.parametrize("direction,expected", [("higher_is_better", "#218D71"),
                                                 ("lower_is_better", "#AE4153"), ("neutral", "#566979")])
def test_kpi_shows_the_selected_signal_without_exporting_unrelated_keys(direction, expected):
    signals = {"positive": "#218D71", "negative": "#AE4153", "neutral": "#566979"}
    plan = {"signals": signals, "dimensions": {"unused": {"hidden-entry": "#A264B4"}}}
    bindings = {"metric": {"label": "Synthetic", "direction": direction}, "date": {},
                "comparison": {"label": "Previous period"}, "prepared_data": {"value": 15, "previous": 10, "points": []}}
    html = render("kpi_sparkline", bindings, {"width": 444, "height": 171}, {"color_plan": plan})
    assert expected in html
    prepared = compile_recipe("kpi_sparkline", bindings, {"color_plan": plan})["draft"]["tabs"]["prepare.js"]
    assert "hidden-entry" not in prepared


def test_neighboring_pins_warn_and_automatic_measure_skips_confusable_accent():
    plan = {"brand": ["#147656", "#7956AD"], "measures": {"amount": None},
            "dimensions": {"a": {"key": "#236063"}, "b": {"key": "#236164"}}}
    result = defaults(plan)
    assert result["values"]["color_plan"]["measures"]["amount"] == "#7956AD"
    assert result["values"]["color_plan"]["dimensions"]["b"]["key"] == "#236164"
    assert any(x["code"] == "color_roles_similar" and x["path"].endswith("/b/key")
               for x in result["warnings"])
