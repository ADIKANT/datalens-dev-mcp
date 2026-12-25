"""Compare independent field assignments with the actual v3 requests, without sending them."""
import json
from copy import deepcopy
from pathlib import Path

import pytest
from test_native_wizard import draft

from datalens_dev_mcp.authoring.validation import WIZARD_VISUALIZATIONS

DAY, VALUE, VOLUME = "date-guid", "revenue-guid", "orders-guid"
CATEGORY, POINT = "category-guid", "location-guid"


@pytest.fixture(params=["yacloud", "enterprise"])
def site(request, installation):
    if request.param == "enterprise":
        return request.getfixturevalue("enterprise_26_10")
    return installation("yacloud")


def _example(kind, roles, **settings):
    obj = draft(kind, roles=roles, **settings)
    obj.update(client_ref=kind, name="Example " + kind)
    for guid, name, data_type in [(CATEGORY, "Category", "string"), (POINT, "Location", "geopoint")]:
        obj["dataset_fields"].append({"guid": guid, "title": name, "type": "DIMENSION", "source": name,
                                      "calc_mode": "direct", "data_type": data_type})
    return obj


def _examples():
    for kind, wire in [("line", "line"), ("area", "area"), ("column", "column"),
                       ("area_100p", "area100p"), ("column_100p", "column100p"),
                       ("bar", "bar"), ("bar_100p", "bar100p")]:
        roles = {"x": [VALUE], "y": [CATEGORY]} if kind.startswith("bar") else {"x": [DAY], "y": [VALUE]}
        if kind.endswith("_100p"):
            roles["colors"] = [DAY if kind.startswith("bar") else CATEGORY]
        yield _example(kind, roles), wire
    for kind in ("pie", "donut", "funnel", "treemap"):
        yield _example(kind, {"dimensions": [CATEGORY], "measures": [VALUE]}), kind
    yield _example("indicator", {"measures": [VALUE]}), "metric"
    yield _example("scatter", {"x": [VOLUME], "y": [VALUE], "points": [CATEGORY]}), "scatter"
    yield _example("flat_table", {"columns": [CATEGORY, VALUE, VOLUME]}), "flatTable"
    yield _example("pivot_table", {"rows": [CATEGORY], "columns": [DAY], "measures": [VALUE]}), "pivotTable"
    yield _example("geolayer", {}, layers=[
        {"type": "geopoint", "geopoint": POINT, "size": VALUE, "tooltips": [CATEGORY]},
    ]), "geolayer"
    yield _example("combined_chart", {"x": [DAY]}, layers=[
        {"type": "column", "y": VALUE}, {"type": "line", "y2": VOLUME},
    ]), "combined-chart"


def _slots(view, wanted):
    for slot, guids in wanted.items():
        assert [(field["datasetId"], field["guid"]) for field in view[slot]["items"]] == [
            ("synthetic-dataset", guid) for guid in guids
        ], (view["type"], slot)


def test_public_batch_preserves_type_dataset_and_field_slots_for_each_native_view(site, tmp_path):
    examples = list(_examples())
    charts = [deepcopy(chart) for chart, _ in examples]
    assert {chart["wizard"]["visualization"] for chart in charts} == WIZARD_VISUALIZATIONS
    result = site.invoke("editor_validate", drafts=charts, destination={"workbook_id": "book"},
                         output_dir=str(tmp_path))
    assert result["ok"] and not site.calls and result["provider_writes"] == 0, result
    for item, (expected, wire) in zip(result["items"], examples, strict=True):
        assert item["client_ref"] == expected["client_ref"] and item["status"] == "valid"
        request = item["prepared_request"]
        assert request["method"] == "createWizardChart"
        body = json.loads(Path(request["artifact_path"]).read_bytes())
        site.registry.validate("createWizardChart", body)
        view = body["data"]["visualization"]
        assert view["type"] == wire
        if wire == "combined-chart":
            left, right = view["layers"]
            _slots(left, {"x": [DAY], "y": [VALUE]})
            _slots(right, {"x": [DAY], "y2": [VOLUME]})
        elif wire == "geolayer":
            layer, = view["layers"]
            _slots(layer, {"points": [POINT], "size": [VALUE], "tooltip": [CATEGORY]})
        else:
            _slots(view, expected["wizard"]["roles"])


def test_indicator_contrast_follows_the_prepared_foreground_in_a_mixed_batch(site, tmp_path, monkeypatch):
    def plan(color):
        return {"color_plan": {"measures": {VALUE: color}}}

    # The expected ratios were computed independently with decimal sRGB luminance.
    dark, light, safe = "#365778", "#FFFFDD", "#398AD7"
    direct, planned = "indicator_style/color", "presentation/color_plan/measures"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    config = tmp_path / "datalens-dev-mcp" / "authoring.json"
    config.parent.mkdir(exist_ok=True)
    inherited = {"defaults": {"color_plan": {"measures": {VOLUME: dark}}}}
    config.write_text(json.dumps(inherited), encoding="utf-8")
    cases = [
        ({"indicator_style": {"color": dark}}, dark, direct),
        ({"presentation": plan(light)}, light, planned),
        ({"presentation": plan(safe)}, safe, None),
        ({"indicator_style": {"color": safe}, "presentation": plan(light)}, safe, None),
        ({"indicator_style": {"color": dark}, "presentation": plan(light)}, dark, direct),
        ({"indicator_style": {"color": light.lower()}, "presentation": plan(safe)}, light.lower(), direct),
        ({"indicator_style": {"size": "m"}, "presentation": plan(dark)}, dark, planned),
        ({"roles": {"measures": [VOLUME]}}, dark, planned),
        ({}, None, None),
        ({"presentation": {"color_plan": {"measures": {VOLUME: light}}}}, None, None),
        # The typed plan binds measures only. An uncolored SDK slot must not warn.
        ({"roles": {"y": [VALUE]}, "presentation": plan(light)}, None, None),
    ]
    expected = {dark: ("темном", "7,523", "1,636"), light: ("светлом", "1,019", "12,070")}
    drafts = [dict(draft("indicator", **settings), client_ref=f"number-{i}")
              for i, (settings, _, _) in enumerate(cases)]
    original = deepcopy(drafts)
    batch = site.invoke("editor_validate", drafts=drafts, destination={"workbook_id": "book"}, output_dir=str(tmp_path))
    assert batch["ok"] and batch["provider_writes"] == 0 and not site.calls and drafts == original, batch
    assert batch["proof_level"] == "static_validity_only"
    notices = []
    for index, (item, (_, color, path)) in enumerate(zip(batch["items"], cases, strict=True)):
        assert item["client_ref"] == drafts[index]["client_ref"] and item["status"] == "valid"
        wire = json.loads(Path(item["prepared_request"]["artifact_path"]).read_bytes())
        site.registry.validate("createWizardChart", wire)
        settings = wire["data"]["visualization"].get("chartSettings", {})
        assert settings.get("metricFontColor") == color
        warnings = [w for w in item["warnings"] if w["code"] == "indicator_contrast_low"]
        if path is None:
            assert not warnings
            continue
        notice, = warnings
        notices.append(notice)
        assert notice["path"] == f"drafts/{index}/wizard/{path}"
        message = notice["message"]
        failed, white, gray = expected[color.upper()]
        assert color in message and f"на {failed} фоне" in message and "3:1 для крупного текста" in message
        assert f"{white}:1 на светлом #FFFFFF" in message and f"{gray}:1 на темном #343535" in message
        assert "эталонных фонах" in message and "Проверьте" in message and "обеих темах" in message
    assert notices == [w for w in batch["warnings"] if w["code"] == "indicator_contrast_low"]


def test_invalid_unbound_layers_are_local_to_the_item(site):
    charts = []
    for kind, layers in [
        ("combined_chart", []), ("combined_chart", [{"type": "line", "y": VALUE, "y2": VOLUME}]),
        ("combined_chart", [{"type": "column", "y": ""}]),
        ("geolayer", None), ("geolayer", [{"type": "geopoint"}]),
        ("geolayer", [{"type": "geopoint", "geopoint": POINT, "polygon": POINT}]),
        ("geolayer", [{"type": "geopolygon", "geopoint": POINT}]),
        ("geolayer", [{"type": "geopoint", "geopoint": POINT, "tooltips": CATEGORY}]),
    ]:
        chart = _example(kind, {} if kind == "geolayer" else {"x": [DAY]}, layers=layers)
        chart.pop("dataset_fields")
        chart["client_ref"] = f"bad-{len(charts)}"
        charts.append(chart)
    misplaced = _example("combined_chart", {"x": [DAY], "y": [VALUE]}, layers=[{"type": "line", "y": VALUE}])
    misplaced.pop("dataset_fields")
    charts.append(misplaced)
    good = _example("geolayer", {}, layers=[
        {"type": "geopoint", "geopoint": POINT},
        {"type": "geopoint-with-cluster", "geopoint": POINT},
        {"type": "heatmap", "geopoint": POINT},
        {"type": "geopolygon", "polygon": "district-guid"},
        {"type": "polyline", "polyline": "path-guid"},
    ])
    good.pop("dataset_fields")
    result = site.invoke("editor_validate", drafts=[*charts, good])
    assert not result["ok"] and not site.calls and result["provider_writes"] == 0
    *errors, sibling = result["items"]
    assert sibling["status"] == "valid"
    for item, original in zip(errors, charts, strict=True):
        assert item["client_ref"] == original["client_ref"]
        assert item["errors"], item["client_ref"]
        assert item["errors"][0]["code"] == "wizard_compilation_invalid"
        assert "wizard/layers" in item["errors"][0]["message"]


def _prepared(site, tmp_path, *objects):
    for i, obj in enumerate(objects):
        obj["client_ref"] = f"preview-{i}"
    originals = deepcopy(objects)
    batch = site.invoke("editor_validate", drafts=list(objects), destination={"workbook_id": "book"},
                        output_dir=str(tmp_path))
    assert batch["ok"] and not site.calls and batch["provider_writes"] == 0, batch
    assert objects == originals
    for item in batch["items"]:
        request = json.loads(Path(item["prepared_request"]["artifact_path"]).read_bytes())
        site.registry.validate("createWizardChart", request)
        yield request["data"]


def test_measure_stages_and_local_coordinates_need_no_raw_patch(site, tmp_path):
    stages = {"measures": [VOLUME, VALUE]}
    colors = {VALUE: "#117799", VOLUME: "#BB7722"}
    point = {"guid": "spot", "title": "Spot", "type": "DIMENSION", "data_type": "geopoint",
             "formula": "GEOPOINT(55.7, 37.6)"}
    funnel, plain, split, geo = _prepared(
        site, tmp_path, _example("funnel", stages, measure_colors=colors, point_label_precision=0,
                                 presentation={"labels": {"precision": 1}}),
        _example("funnel", stages, presentation={"labels": {"visible": False}}),
        _example("funnel", {"dimensions": [CATEGORY], "measures": [VALUE]}),
        _example("geolayer", {}, local_fields=[point],
                 layers=[{"type": "geopoint", "geopoint": "spot", "size": VALUE}]),
    )
    view = funnel["visualization"]
    assert view["chartSettings"]["legendMode"] == "show" and view["chartSettings"]["legendPosition"] == "top"
    _slots(view, stages)
    pseudo = [{"title": "Measure Names", "type": "PSEUDO", "data_type": "string"}]
    assert view["dimensions"]["items"] == view["colors"]["items"] == pseudo
    assert view["colors"]["settings"]["mountedColors"] == {"Orders": colors[VOLUME], "Revenue": colors[VALUE]}
    assert view["labels"]["items"] == [{"title": "Measure Values", "type": "PSEUDO", "data_type": "float",
                                        "formatting": {"showRankDelimiter": True, "precision": 0}}]
    assert [m["formatting"]["precision"] for m in view["measures"]["items"]] == [1, 1]
    assert plain["visualization"]["dimensions"]["items"] == pseudo
    assert plain["visualization"]["labels"]["items"] == []
    _slots(split["visualization"], {"dimensions": [CATEGORY]})
    field, = [update["field"] for update in geo["sources"]["updates"]]
    assert (field["cast"], field["data_type"], field["formula"]) == ("geopoint", "geopoint", point["formula"])
    _slots(geo["visualization"]["layers"][0], {"points": ["spot"]})


def test_comparisons_keep_separate_bars_and_safe_tooltip_defaults(site, tmp_path):
    measures = [VALUE, VOLUME]
    horizontal = {"x": measures, "y": [CATEGORY]}
    vertical = {"y": measures, "x": [CATEGORY]}
    bar, column, stacked, line, normalized = [item["visualization"] for item in _prepared(
        site, tmp_path, _example("bar", horizontal), _example("column", vertical, bar_mode="grouped"),
        _example("bar", horizontal, bar_mode="stacked", tooltip_sum="on"),
        _example("line", {"x": [DAY], "y": measures}, presentation={"labels": {"visible": False}}),
        _example("bar_100p", {"x": [VALUE], "y": [CATEGORY], "colors": [DAY]}),
    )]
    for view, axis in [(bar, "y"), (column, "x")]:
        dimension, names = view[axis]["items"]
        assert dimension["guid"] == CATEGORY
        assert names == {"title": "Measure Names", "type": "PSEUDO", "data_type": "string"}
        assert view["chartSettings"]["legendMode"] == "show"
        assert view["chartSettings"]["tooltipSum"] == "off"
    _slots(stacked, {"y": [CATEGORY]})
    assert stacked["chartSettings"]["tooltipSum"] == "on"
    assert line["chartSettings"]["tooltipSum"] == "off" and not line["labels"]["items"]
    _slots(normalized, {"y": [CATEGORY], "colors": [DAY]})
    assert not normalized["labels"]["items"] and "tooltipSum" not in normalized["chartSettings"]
    assert normalized["chartSettings"]["legendPosition"] == "top"


def test_invalid_native_choices_stay_local_to_the_rejected_chart(site, tmp_path):
    bad = [
        _example("funnel", {"measures": [VALUE, VOLUME]}, tooltip_sum="off"),
        _example("funnel", {"measures": [VALUE, VOLUME]}, point_label_precision=-1),
        _example("line", {"x": [DAY], "y": [VALUE, VOLUME]}, point_label_precision=0,
                 presentation={"labels": {"visible": False}}),
        _example("column", {"x": [DAY], "y": [VALUE]}, bar_mode="grouped"),
        _example("bar", {"y": [CATEGORY], "x": [VALUE, VOLUME]}, bar_mode="grouped", stack_totals="on"),
        _example("line", {"x": [DAY], "y": [VALUE]}, tooltip_sum="on", chartSettings={"tooltipSum": "off"}),
        _example("geolayer", {}, local_fields=[{"guid": "spot", "title": "Spot", "type": "MEASURE",
                                               "data_type": "geopoint", "formula": "GEOPOINT(1, 2)"}],
                 layers=[{"type": "geopoint", "geopoint": "spot"}]),
    ]
    good = _example("area_100p", {"x": [DAY], "y": [VALUE], "colors": [CATEGORY]},
                    chartSettings={"tooltipSum": "on"}, presentation={"labels": {"visible": True}})
    result = site.invoke("editor_validate", drafts=[*bad, good], destination={"workbook_id": "book"},
                         output_dir=str(tmp_path))
    assert not result["ok"] and not site.calls
    assert all(item.get("errors") for item in result["items"][:-1])
    last = result["items"][-1]
    assert last["status"] == "valid", last
    visual = json.loads(Path(last["prepared_request"]["artifact_path"]).read_bytes())["data"]["visualization"]
    assert visual["labels"]["items"][0]["guid"] == VALUE
    assert visual["chartSettings"]["tooltipSum"] == "on"


def test_wizard_colors_match_the_request_and_explain_each_actual_background(site, tmp_path):
    def table(bars):
        return _example("flat_table", {"columns": [CATEGORY, VALUE]},
                        column_styles={VALUE: {"hint": "Amount", "bars": bars}})

    line = {"x": [DAY], "y": [VALUE, VOLUME]}
    colors = {VALUE: "#112244", VOLUME: "#FFFEDD"}
    by_group = {"x": [DAY], "y": [VALUE], "colors": [CATEGORY]}
    formats = {VALUE: {"postfix": " kg"}, VOLUME: {"postfix": " min"}}
    indicator = _example("indicator", {"measures": [VALUE]}, presentation={"color_plan": {
        "measures": {VALUE: None}, "brand": ["#164982"]}})
    samples = [
        (indicator, set()),
        (_example("line", line, measure_colors=colors, formats=formats),
         {"mark_contrast_low", "axis_units_mixed"}),
        (_example("bar", {"x": [VALUE, VOLUME], "y": [CATEGORY]},
                  presentation={"color_plan": {"measures": colors}},
                  formats={VALUE: {"format": "percent"}, VOLUME: {"postfix": "%"}}),
         {"mark_contrast_low", "percent_scale_mixed"}),
        (_example("column", by_group, dimension_colors={"A": "#123456", "B": "#133557"}),
         {"mark_contrast_low", "color_roles_similar"}),
        (_example("combined_chart", {"x": [DAY]}, layers=[
            {"type": "column", "y": VALUE}, {"type": "line", "y2": VOLUME}], formats=formats), set()),
        (table({"color": "#99C3D8"}), {"table_bar_contrast_low"}),
        (table({"positive": "#99C3D8", "negative": "#398AD7", "show_labels": False}), {"mark_contrast_low"}),
        (table({"color": "#398AD7", "show_labels": False}), set()),
        (_example("indicator", {"measures": [VALUE]}, metricComparison={
            "items": [{"guid": VOLUME, "datasetId": "synthetic-dataset"}],
            "settings": {"positiveColor": {"type": "custom", "color": "#DEF"}}}),
         {"comparison_contrast_review"}),
    ]
    # Enterprise 26.10 has no metricComparison section. The negative case
    # below verifies that a Cloud setting still fails before dispatch.
    if site.config.installation == "enterprise":
        unsupported, _ = samples.pop()
        refusal = site.invoke("editor_validate", drafts=[unsupported])
        assert not refusal["ok"] and "native_feature_unavailable" in str(refusal["items"][0]["errors"])
    drafts = [dict(d, client_ref=f"visual-{index}") for index, (d, _) in enumerate(samples)]
    initial = deepcopy(drafts)
    result = site.invoke("editor_validate", drafts=drafts, destination={"workbook_id": "book"},
                         output_dir=str(tmp_path))
    assert result["ok"], [(r["index"], r["errors"]) for r in result["items"] if r["errors"]]
    assert not site.calls and result["provider_writes"] == 0 and initial == drafts
    checked = set.union(*(warn for _, warn in samples), {"indicator_contrast_low"})
    views = []
    for index, (item, (_, expected)) in enumerate(zip(result["items"], samples, strict=True)):
        body = json.loads(Path(item["prepared_request"]["artifact_path"]).read_bytes())
        site.registry.validate("createWizardChart", body)
        views.append(body["data"]["visualization"])
        notices = [w for w in item["warnings"] if w["code"] in checked]
        assert {w["code"] for w in notices} == expected, (index, notices)
        assert all(w["path"].startswith(f"drafts/{index}/wizard/") for w in notices)
    assert views[0]["chartSettings"]["metricFontColor"] == "#3685DD"
    for view in views[1:3]:
        assert view["colors"]["settings"]["mountedColors"] == {"Revenue": colors[VALUE], "Orders": colors[VOLUME]}
    for index in (5, 6, 7):
        column = views[index]["columns"]["items"][1]
        assert column["hintSettings"]["text"] == "Amount" and column["barsSettings"]["showLabels"] is (index == 5)
    first, second = views[4]["layers"]
    assert first["y"]["items"][0]["formatting"]["postfix"] == " kg"
    assert second["y2"]["items"][0]["formatting"]["postfix"] == " min"
    if site.config.installation == "yacloud":
        assert views[8]["metricComparison"]["settings"]["positiveColor"]["color"] == "#DEF"
    bad = table({"color": "#99C3D8", "show_labels": "false"})
    rejected = site.invoke("editor_validate", drafts=[bad])
    assert not rejected["ok"] and "show_labels" in str(rejected["items"][0]["errors"]) and not site.calls


def test_ready_percent_and_fraction_use_distinct_formatting(site):
    def share(multiplier, fmt):
        return _example("indicator", {"measures": ["rate"]}, local_fields=[{
            "guid": "rate", "title": "Rate", "type": "MEASURE", "data_type": "float",
            "formula": "[Revenue] / [Orders]" + multiplier}], formats={"rate": fmt})

    percent = {"format": "percent"}
    charts = [
        share(" * 100", percent), share(" * 100", {"postfix": "%"}), share("", percent),
        share("", {**percent, "postfix": "%"})]
    result = site.invoke("editor_validate", drafts=[dict(d, client_ref=f"share-{i}") for i, d in enumerate(charts)])
    assert result["ok"] and not site.calls, [i["errors"] for i in result["items"]]
    assert [any(w["code"] == "percent_scale_review" for w in row["warnings"])
            for row in result["items"]] == [True, False, False, True]


def test_combined_layer_budget_is_separate_from_unit_compatibility():
    from datalens_dev_mcp.authoring.advice import advice

    items = [{"type": "line", "y": f"field-{i}"} for i in range(6)]
    formats = {field["y"]: {"postfix": " kg"} for field in items}
    chart = _example("combined_chart", {"x": [DAY]}, layers=items[:5], formats=formats)
    def issues():
        return {w["code"] for w in advice(chart) if w["path"].startswith("wizard/")}

    assert not issues().intersection({"axis_units_mixed", "combined_layers_review"})
    chart["wizard"]["layers"].append(items[-1])
    assert "combined_layers_review" in issues()
    chart["wizard"]["formats"]["field-5"] = {"postfix": " min"}
    assert {"axis_units_mixed", "combined_layers_review"} <= issues()
