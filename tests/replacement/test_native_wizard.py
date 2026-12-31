"""Wire-level checks of SDK-backed creation without a DataLens connection."""

from copy import deepcopy

import pytest
from datalens_sdk import DataLensClientEnterprise, DataLensClientYC, Dataset, EntryLocation
from test_l04_dataset_wizard import FIELDS
from test_validate_drafts import VALID_WIZARD

from datalens_dev_mcp.authoring.validation import validate_drafts

DATE = {"guid": "date-guid", "datasetId": "synthetic-dataset"}
REVENUE = {"guid": "revenue-guid", "datasetId": DATE["datasetId"]}
SECOND = {"guid": "orders-guid", "datasetId": DATE["datasetId"]}


def draft(kind, **settings):
    roles = {"x": [DATE["guid"]], "y": [REVENUE["guid"]]}
    if kind == "indicator":
        roles = {"measures": [REVENUE["guid"]]}
    if kind in ("bar", "bar_100p"):
        roles = {"x": [REVENUE["guid"]], "y": [DATE["guid"]]}
    spec = {"dataset_id": DATE["datasetId"], "visualization": kind, "roles": roles, **settings}
    return {**deepcopy(VALID_WIZARD), "wizard": spec, "dataset_fields": deepcopy(FIELDS)}


def visual(kind, installation="yacloud", **settings):
    from datalens_dev_mcp.wizard.authoring import prepare_wizard_create

    obj = draft(kind, **settings)
    client_type = DataLensClientEnterprise if installation == "enterprise" else DataLensClientYC
    client = client_type(http_client=object())
    dataset = Dataset(id=DATE["datasetId"], result_schema=tuple(obj["dataset_fields"]))
    _, payload = prepare_wizard_create(client, dataset, obj["wizard"], name=obj["name"],
                                       location=EntryLocation.workbook("synthetic"))
    assert "entryId" not in payload and payload["name"] == obj["name"]
    return payload["data"]["visualization"]


def test_static_enterprise_validation_does_not_require_auth_or_swagger():
    result = validate_drafts([draft("line")], installation="enterprise")
    assert result["ok"], result


def test_comparison_uses_exact_fields_and_semantic_colors():
    opts = {"items": [SECOND], "settings": {
        "dateField": DATE, "period": "days", "days": 7, "position": "bottom",
        "comparisonType": "rolling", "valueMode": "absolute", "labelMode": "text",
        "labelText": "Неделя", "arrow": True,
    }}
    obj = draft("indicator", metricComparison=opts, direction="lower_is_better")
    assert validate_drafts([obj], installation="yacloud")["ok"]
    result = visual("indicator", metricComparison=opts, direction="lower_is_better")
    assert result["type"] == "metric" and result["measures"]["items"] == [
        {**REVENUE, "formatting": {"showRankDelimiter": True}}]
    settings = result["metricComparison"]["settings"]
    assert settings["dateField"] == DATE and settings["days"] == 7 and not settings["background"]
    assert settings["positiveColor"] == {"type": "negative"}
    assert settings["negativeColor"] == {"type": "positive"}
    assert result["metricComparison"]["items"] == [SECOND]
    assert "background" not in opts["settings"]


@pytest.mark.parametrize("settings", [
    {"period": "days", "days": 0}, {"period": "week", "days": 7},
    {"dateField": SECOND, "period": "week"}, {"position": "far"},
    {"dateField": {**DATE, "datasetId": "other"}}, {"labelMode": "text"},
    {"positiveColor": {"type": "custom", "color": "red"}}, {"period": "hour"}, {"typo": True},
])
def test_invalid_comparison(settings):
    obj = draft("indicator", metricComparison={"settings": settings, "items": [SECOND]})
    result = validate_drafts([obj])
    assert not result["ok"] and "metricComparison" in str(result["items"][0]["errors"])


def test_comparison_cannot_use_ungrouped_dimension_or_unsupported_edition():
    obj = draft("indicator", metricComparison={"items": [DATE]})
    assert not validate_drafts([obj])["ok"]
    obj = draft("indicator", metricComparison={"items": [SECOND]})
    result = validate_drafts([obj], installation="enterprise")
    assert not result["ok"] and "native_feature_unavailable" in str(result)


def test_line_legend_and_settings():
    spec = {"lineWidth": 3, "interpolation": "step", "linejoin": "round", "linecap": "butt"}
    result = visual("line", line_settings=spec, legendPosition="top")
    assert result["shapes"]["settings"] == spec
    assert result["chartSettings"]["legendPosition"] == "top"
    assert result["chartSettings"]["legendMode"] == "hide"
    assert visual("line")["shapes"]["settings"]["interpolation"] == "linear"
    assert "interpolation" not in visual("line", "enterprise")["shapes"]["settings"]
    assert visual("line", "enterprise", legendPosition="left")["chartSettings"]["legendPosition"] == "left"


def test_native_totals_and_overlap():
    overlap = {"enabled": True, "width": 67, "opacity": 20}
    horizontal = {"x": ["revenue-guid", "orders-guid"], "y": ["date-guid"]}
    result = visual("bar", roles=horizontal, bar_overlap=overlap, legend_position="right")
    assert result["chartSettings"]["barSettings"]["overlap"] == overlap
    assert result["chartSettings"]["legendPosition"] == "right"
    assert result["labels"]["items"][0]["title"] == "Measure Values"
    assert result["x"]["items"][0]["guid"] == REVENUE["guid"]
    assert visual("column", stack_totals="on")["labels"]["settings"]["totals"] == "on"
    for bad in ({"width": 101}, {"enabled": 1}, {"opacity": 0}, {"unexpected": False}):
        assert not validate_drafts([draft("bar", bar_overlap=bad)])["ok"]
    assert not validate_drafts([draft("column_100p", stack_totals="on")])["ok"]


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_native_column_spacing_preserves_grouping_and_normalization(edition):
    from datalens_dev_mcp.api.schemas import OperationRegistry
    from datalens_dev_mcp.wizard.native import validate_native_change, wizard_features

    registry = OperationRegistry.load(edition)
    for kind in ("bar", "column", "bar_100p", "column_100p"):
        axis = "x" if kind.startswith("bar") else "y"
        roles = draft(kind)["wizard"]["roles"]
        roles[axis].append(SECOND["guid"])
        original = visual(kind, edition, roles=roles)
        native = {"barPadding": 0, "groupPadding": 24.5}
        result = visual(kind, edition, roles=roles, bar_padding=0, group_padding=24.5)
        assert result == visual(kind, edition, roles=roles, chartSettings={"barSettings": native})
        assert result["chartSettings"].pop("barSettings") == native and result == original
        features = wizard_features(kind, registry)["settings"]
        assert features["chartSettings.barSettings.groupPadding"] == [
            {"minimum": 0, "maximum": 100, "type": "number"}, {"enum": ["auto"], "type": "string"}
        ]
        assert ("chartSettings.barSettings.overlap" in features) == ("100p" not in kind)
    overlap = {"enabled": True, "width": 70, "opacity": 40}
    options = {"roles": {"x": [DATE["guid"]], "y": [REVENUE["guid"], SECOND["guid"]]},
               "bar_overlap": overlap, "bar_padding": "auto", "group_padding": 100}
    bars = visual("column", edition, **options)
    settings = bars["chartSettings"]["barSettings"]
    assert settings == {"barPadding": "auto", "groupPadding": 100, "overlap": overlap}
    settings["future"] = {"opaque": 1}
    before = {"data": {"visualization": deepcopy(bars)}}
    settings["groupPadding"] = 30
    validate_native_change(before, {"data": {"visualization": bars}}, registry)
    for bad in (-1, 101, True, "25%", None):
        settings["groupPadding"] = bad
        with pytest.raises(ValueError, match="groupPadding"):
            validate_native_change(before, {"data": {"visualization": bars}}, registry)
    assert not validate_drafts([draft("line", group_padding=5)], registry=registry)["ok"]
    duplicate = draft("bar", bar_padding=4, chartSettings={"barSettings": {"barPadding": 4}})
    assert not validate_drafts([duplicate], registry=registry)["ok"]


@pytest.mark.parametrize("color", ["#efC", "#aaBBcc", "#000", "#abcd", "#a!b", "red"])
def test_custom_metric_color_is_checked_as_hex(color):
    opts = {"items": [SECOND], "settings": {"negativeColor": {"type": "custom", "color": color}}}
    result = validate_drafts([draft("indicator", metricComparison=opts)])
    assert result["ok"] is (color in {"#efC", "#aaBBcc", "#000"})


def test_native_combination_preserves_layer_axes_and_settings():
    result = visual("combined_chart", roles={"x": [DATE["guid"]]}, layers=[
        {"type": "column", "y": REVENUE["guid"], "stack_totals": "on"},
        {"type": "line", "y2": SECOND["guid"], "line_settings": {"interpolation": "step"}},
    ])
    left, right = result["layers"]
    assert left["labels"]["settings"]["totals"] == "on"
    assert right["shapes"]["settings"]["interpolation"] == "step"
    assert right["y2"]["items"][0]["guid"] == SECOND["guid"]


def test_native_gradient_and_percent_precision():
    result = visual("line", gradient={"minimum": 0, "maximum": 1, "palette": "blue"},
                    formats={REVENUE["guid"]: {"format": "percent"}})
    colors = result["colors"]
    assert colors["items"][0]["title"] == "Measure Values"
    assert colors["settings"]["colorMode"] == "gradient"
    assert colors["settings"]["rightThreshold"] == "1"
    assert result["y"]["items"][0]["formatting"] == {
        "precision": 0, "format": "percent", "showRankDelimiter": True}
    pct = visual("line", presentation={"labels": {"unit": "%"}})["y"]["items"][0]["formatting"]
    assert pct["postfix"] == "%" and "format" not in pct
    assert not validate_drafts([draft("line", gradient={"minimum": 10, "maximum": 1})])["ok"]


@pytest.mark.parametrize("kind", ["area", "area_100p", "column_100p", "bar_100p"])
def test_normalized_labels_without_stack_totals(kind):
    result = visual(kind)
    assert result["labels"]["items"][0]["guid"] == REVENUE["guid"]
    assert "totals" not in result["labels"].get("settings", {})


def test_table_pagination_and_measure_filters():
    for n, expected in [(12, False), (5000, True)]:
        result = visual("flat_table", roles={"columns": [DATE["guid"], REVENUE["guid"]]},
                        row_count=n, filters=[{"field_guid": DATE["guid"], "operation": "EQ",
                                               "values": ["2025-05-01"]}])
        assert result["chartSettings"]["pagination"] == ("on" if expected else "off")


def test_unrelated_patch_preserves_legacy_and_unrecognized_fields():
    from datalens_dev_mcp.api.schemas import OperationRegistry
    from datalens_dev_mcp.wizard.native import validate_native_change

    current = {"data": {"visualization": {"type": "line", "future": {"keep": True},
                "shapes": {"settings": {"commonLineSettings": {"lineWidth": 2}}}}}}
    target = deepcopy(current)
    target["data"]["visualization"]["chartSettings"] = {"legendPosition": "bottom"}
    validate_native_change(current, target, OperationRegistry.load("enterprise"))
    assert target["data"]["visualization"]["shapes"] == current["data"]["visualization"]["shapes"]
    assert target["data"]["visualization"]["future"]["keep"]
    target["data"]["visualization"]["shapes"]["settings"]["interpolation"] = "step"
    with pytest.raises(ValueError):
        validate_native_change(current, target, OperationRegistry.load("enterprise"))
    validate_native_change(current, target, OperationRegistry.load())


def test_offline_dashboard_can_be_validated_for_enterprise():
    obj = {"object_type": "dashboard", "client_ref": "dashboard", "name": "Synthetic",
           "dashboard": {"tabs": [{"title": "Overview", "items": [
               {"kind": "chart", "item_id": "c1", "title": "Weekly", "chart_id": "synthetic", "at": [0, 0, 12, 4]}]}]}}
    result = validate_drafts([obj], installation="enterprise")
    assert result["ok"], result


@pytest.mark.parametrize("installation", ["yacloud", "enterprise"])
@pytest.mark.parametrize("kind", ["line", "area", "area_100p", "column", "bar", "column_100p", "bar_100p"])
def test_multiple_measures_use_point_values_for_labels(installation, kind):
    # Binding two ordinary label GUIDs repeats the first value at both points.
    axis, groups = ("x", "y") if kind.startswith("bar") else ("y", "x")
    measures = [REVENUE["guid"], SECOND["guid"]]
    roles = {axis: measures, groups: [DATE["guid"]]}
    chart = visual(kind, installation=installation, roles=roles, presentation={"labels": {"precision": 1}})
    assert [item["guid"] for item in chart[axis]["items"]] == measures
    assert chart["labels"]["items"] == [{
        "title": "Measure Values", "type": "PSEUDO", "data_type": "float",
        "formatting": {"precision": 1, "showRankDelimiter": True},
    }]
    assert roles == {axis: measures, groups: [DATE["guid"]]}


def test_independent_units_and_explicit_labels_are_preserved():
    roles = {"x": [DATE["guid"]], "y": [REVENUE["guid"]], "y2": [SECOND["guid"]]}
    chart = visual("line", roles=roles, formats={REVENUE["guid"]: {"precision": 2}, SECOND["guid"]: {"precision": 0}})
    assert chart["labels"]["items"] == [{"title": "Measure Values", "type": "PSEUDO", "data_type": "float"}]
    assert [chart[k]["items"][0]["formatting"]["precision"] for k in ("y", "y2")] == [2, 0]
    assert not visual("line", roles=roles, presentation={"labels": {"visible": False}})["labels"]["items"]
    explicit = visual("line", roles={**roles, "labels": [SECOND["guid"]]})
    assert explicit["labels"]["items"][0]["guid"] == SECOND["guid"]


@pytest.mark.parametrize("installation", ["yacloud", "enterprise"])
def test_selective_labels_on_supported_charts(installation):
    settings = {"overlap": "off", "labelsDisplayMode": "selective", "labelsSelectionRules": ["last", "max"]}
    labels = {"settings": settings}
    result = visual("line", installation=installation, labels=labels)["labels"]
    assert result["settings"] == settings
    assert result["items"][0]["guid"] == REVENUE["guid"]
    assert not validate_drafts([draft("column_100p", labels=labels)], installation=installation)["ok"]


@pytest.mark.parametrize("settings", [
    {"labelsDisplayMode": "selective"}, {"labelsDisplayMode": "selective", "labelsSelectionRules": []},
    {"labelsDisplayMode": "selective", "labelsSelectionRules": ["first", "first"]},
    {"labelsDisplayMode": "selective", "labelsSelectionRules": ["average"]},
    {"labelsDisplayMode": "all", "labelsSelectionRules": ["last"]}, {"labelsSelectionRules": ["last"]},
    {"overlap": "always"}, {}, {"labelsDisplayMode": "one"},
])
def test_reject_label_selection_mistakes(settings):
    assert not validate_drafts([draft("line", labels={"settings": settings})])["ok"]


def test_validate_label_selection_on_patches_only_when_touched():
    from datalens_dev_mcp.api.schemas import OperationRegistry
    from datalens_dev_mcp.wizard.native import validate_native_change

    registry = OperationRegistry.load()
    settings = {"labelsDisplayMode": "selective", "labelsSelectionRules": ["max"]}
    old = {"data": {"visualization": {"type": "line", "labels": {"settings": settings}}}}
    changed = deepcopy(old)
    changes = changed["data"]["visualization"]["labels"]["settings"]
    changes.pop("labelsSelectionRules")
    with pytest.raises(ValueError, match="labelsSelectionRules"):
        validate_native_change(old, changed, registry)
    changes["labelsSelectionRules"] = ["first", "max"]
    validate_native_change(old, changed, registry)
    changes["labelsSelectionRules"] = ["unknown"]
    with pytest.raises(ValueError, match="labelsSelectionRules"):
        validate_native_change(old, changed, registry)
    kept = deepcopy(changed)
    kept["data"]["visualization"]["chartSettings"] = {"legendPosition": "right"}
    validate_native_change(changed, kept, registry)


def test_cloud_line_markers_follow_the_selected_visualization_contract():
    from datalens_dev_mcp.api.schemas import OperationRegistry
    from datalens_dev_mcp.wizard.native import wizard_features

    markers = {"shape": "diamond", "radius": 2.5, "fillColor": "line",
               "borderWidth": 1, "borderColor": "#234567"}
    settings = visual("line", line_settings={"markers": markers})["shapes"]["settings"]
    assert settings["markers"] == markers and settings["interpolation"] == "linear"
    assert "markers" not in visual("line")["shapes"]["settings"]
    paths = wizard_features("line", OperationRegistry.load())["settings"]
    assert paths["shapes.settings.markers"] == sorted(markers)
    draft1 = draft("line", line_settings={"markers": {"shape": "none"}})
    assert validate_drafts([draft1])["ok"]
    result = validate_drafts([draft1], installation="enterprise")
    assert not result["ok"] and "native_feature_unavailable" in str(result)


@pytest.mark.parametrize("markers", [
    {"shape": "star"}, {"radius": 0}, {"radius": 31}, {"borderWidth": -1},
    {"borderWidth": 13}, {"fillColor": True}, {"colour": "line"}, {"radius": True},
])
def test_invalid_cloud_line_markers_fail_before_writing(markers):
    result = validate_drafts([draft("line", line_settings={"markers": markers})])
    assert not result["ok"] and "markers" in str(result)


def test_indicator_contrast_uses_unrounded_ratios_on_both_sides_of_the_threshold():
    from datalens_dev_mcp.authoring.advice import advice
    from datalens_dev_mcp.authoring.colors import indicator_contrast

    # Each neighboring pair displays as 3.000 at three decimal places.
    for color, minimum, background in [
        ("#009211", 2.999801268685, "темном #343535"),
        ("#009212", 3.000176462627, None),
        ("#00AD21", 3.000261816459, None),
        ("#00AD22", 2.999774287970, "светлом #FFFFFF"),
    ]:
        assert indicator_contrast(color) == pytest.approx(minimum, abs=1e-10)
        warnings = [w for w in advice(draft("indicator", indicator_style={"color": color}))
                    if w["code"] == "indicator_contrast_low"]
        if background is None:
            assert not warnings
        else:
            notice, = warnings
            assert f"2,9998:1 на {background}" in notice["message"]
            assert "3,000:1" not in notice["message"]


def test_label_advice_respects_the_requested_visibility_and_bindings():
    line = draft("line", roles={"x": ["date-guid"], "y": ["revenue-guid", "orders-guid"]})
    quiet = deepcopy(line)
    quiet["wizard"]["presentation"] = {"labels": {"visible": False}}
    stack = draft("bar_100p", presentation={"labels": {"visible": True}})
    drafts = [line, quiet, stack]
    for index, item in enumerate(drafts):
        item["client_ref"] = f"label-{index}"
    batch = validate_drafts(drafts, installation="yacloud")
    assert batch["ok"], batch
    warnings = [{w["code"] for w in item["warnings"]} for item in batch["items"]]
    assert all("indicator_contrast_low" not in row for row in warnings)
    assert "line_labels_review" in warnings[0] and "line_labels_review" not in warnings[1]
    assert "normalized_labels_review" in warnings[2]


def test_label_review_follows_project_visibility_and_explicit_override(tmp_path):
    config = tmp_path / ".datalens"
    config.mkdir()
    setting = config / "authoring.json"
    stack = draft("bar_100p", roles={"x": [REVENUE["guid"]], "y": [DATE["guid"]], "colors": ["category-guid"]},
                    project_root=str(tmp_path))
    stack["dataset_fields"].append({**FIELDS[0], "guid": "category-guid", "title": "Area",
                                    "name": "area", "data_type": "string"})
    line = draft("line", roles={"x": [DATE["guid"]], "y": [REVENUE["guid"], SECOND["guid"]]},
                 project_root=str(tmp_path))
    line["client_ref"] = "two"

    def notices():
        report = validate_drafts([stack, line])
        assert report["ok"], report
        return {w["code"] for row in report["items"] for w in row["warnings"]}

    setting.write_text('{"defaults":{"labels":{"visible":false}}}', encoding="utf-8")
    expected = {"normalized_labels_review", "line_labels_review"}
    assert not notices() & expected
    setting.write_text('{"defaults":{"labels":{"visible":true}}}', encoding="utf-8")
    assert expected <= notices()
    stack["wizard"]["presentation"] = {"labels": {"visible": False}}
    assert notices() & expected == {"line_labels_review"}
