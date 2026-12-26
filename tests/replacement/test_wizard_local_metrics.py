"""Calculated fields belong only to the current Wizard chart."""
import hashlib
import json
from copy import deepcopy
from pathlib import Path

import pytest
from datalens_sdk import DataLensClientEnterprise, DataLensClientYC, Dataset, EntryLocation
from private_files import assert_private
from test_native_wizard import DATE, draft, visual

from datalens_dev_mcp.authoring.advice import advice
from datalens_dev_mcp.authoring.validation import validate_drafts
from datalens_dev_mcp.wizard.authoring import prepare_wizard_create

METRIC = {
    "guid": "price-local", "title": "Price per order", "formula": "[Revenue] / [Orders]",
    "type": "MEASURE", "data_type": "float",
}


def example(**change):
    return draft(
        "line", local_fields=[{**METRIC, **change}],
        roles={"x": [DATE["guid"]], "y": [METRIC["guid"]]},
        formats={METRIC["guid"]: {"precision": 2}},
    )


@pytest.mark.parametrize("client_type", [DataLensClientYC, DataLensClientEnterprise])
def test_local_chart_metric_converts_without_editing_dataset(client_type):
    obj = example()
    baseline = deepcopy(obj)
    client = client_type(http_client=object())
    assert validate_drafts([obj], installation=client.INSTALLATION)["ok"]
    dataset = Dataset(id=DATE["datasetId"], result_schema=tuple(obj["dataset_fields"]))
    _, wire = prepare_wizard_create(
        client, dataset, obj["wizard"], name=obj["name"], location=EntryLocation.workbook("synthetic")
    )
    actions = wire["data"]["sources"]["updates"]
    assert len(actions) == 1 and actions[0]["action"] == "add_field"
    field = actions[0]["field"]
    assert field["formula"] == METRIC["formula"] and field["guid"] == METRIC["guid"]
    measure = wire["data"]["visualization"]["y"]["items"][0]
    assert measure["guid"] == field["guid"] and measure["formatting"]["precision"] == 2
    assert obj == baseline and list(dataset.result_schema) == baseline["dataset_fields"]


@pytest.mark.parametrize("bad", [
    {"formula": " "}, {"title": "Revenue"}, {"guid": "date-guid"}, {"type": "PARAMETER"},
    {"formula": "[Missing] + 1"}, {"source": "physical"}, {"data_type": "unsupported"},
])
def test_bad_metric_does_not_reach_provider(bad):
    result = validate_drafts([example(**bad)])
    assert not result["ok"], result


def test_copy_advice_is_local_and_does_not_change_written_text():
    tab = {
        "id": "one", "title": "Численность на конец",
        "hint": "Ось X показывает продажи. Ось Y показывает количество заказов.", "enableHint": True,
    }
    obj = {"data": {"tabs": [{"id": "page", "items": [
        {"id": "widget", "type": "widget", "data": {"tabs": [tab]}},
    ]}]}}
    original = deepcopy(obj)
    warnings = advice(obj)
    assert {w["code"] for w in warnings} == {"widget_title_incomplete", "widget_hint_axes_only"}
    assert not advice(obj, current=original)
    assert obj == original
    tab.update(title="Штат на конец месяца",
               hint="Ось X показывает продажи. Ось Y показывает заказы. Чем выше точка, тем чаще покупают.")
    assert not advice(obj)
    tab.update(hint="Число сотрудников на конец месяца с уч" + chr(1105) + "том стажеров.")
    assert [w["code"] for w in advice(obj)] == ["widget_copy_spelling"]


def test_native_indicator_colors_and_table_bars_follow_the_field():
    color = "#15694B"
    settings = visual("indicator", indicator_style={"color": color, "size": "m"})["chartSettings"]
    assert settings["metricFontColor"] == color and settings["metricFontSize"] == "m"
    one = visual("line", measure_colors={"revenue-guid": color})
    assert one["colors"]["settings"]["mountedColors"] == {"Revenue": color}
    grid = visual(
        "flat_table", roles={"columns": ["date-guid", "revenue-guid"]},
        column_styles={"revenue-guid": {"hint": "After returns.", "bars": {"positive": color, "negative": "#BF3030"}}},
    )
    first, second = grid["columns"]["items"]
    assert "barsSettings" not in first
    assert second["hintSettings"] == {"text": "After returns", "enabled": True}
    assert second["barsSettings"]["colorSettings"]["settings"]["positiveColor"] == color


def test_palette_keys_are_values_and_not_positions():
    source = draft("column", roles={"x": ["date-guid"], "y": ["revenue-guid"], "colors": ["date-guid"]})
    colors = {"2025": "#325635", "2026": "#236456"}
    result = visual("column", roles=source["wizard"]["roles"], dimension_colors=colors)
    assert result["colors"]["settings"]["mountedColors"] == colors


@pytest.mark.parametrize("bad", [
    {"indicator_style": {"color": "rgb(1,2,3)"}}, {"point_size_range": {"minimum": 6, "maximum": 2}},
    {"column_styles": {"missing": {"hint": "Unknown field"}}}, {"dimension_colors": {"A": "#444444"}},
])
def test_do_not_drop_invalid_styles(bad):
    assert not validate_drafts([draft("line", **bad)])["ok"]

@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_wizard_wire_preview_matches_local_fields_without_provider(tmp_path, edition):
    def prepare(obj):
        return validate_drafts([obj], installation=edition, destination={"workbook_id": "synthetic"},
                               output_dir=str(tmp_path))
    valid = prepare(example())
    assert valid["ok"] and valid["provider_writes"] == 0, valid
    item = valid["items"][0]["prepared_request"]
    assert item["method"] == "createWizardChart" and not item["runtime_added_fields"]
    file = Path(item["artifact_path"])
    assert_private(file)
    assert hashlib.sha256(file.read_bytes()).hexdigest() == item["request_sha256"]
    payload = json.loads(file.read_bytes())
    assert payload["workbookId"] == "synthetic"
    assert payload["data"]["sources"]["updates"][0]["field"]["guid"] == METRIC["guid"]
    incomplete = example()
    incomplete.pop("dataset_fields")
    assert not prepare(incomplete)["ok"]
    assert len(list(tmp_path.iterdir())) == 1

def test_measure_name_palette_uses_series_labels_not_physical_ids():
    shape = visual("line", roles={"x": ["date-guid"], "y": ["revenue-guid", "orders-guid"]},
                   measure_colors={"revenue-guid": "#166B52", "orders-guid": "#BC6800"})
    assert shape["colors"]["settings"]["mountedColors"] == {"Revenue": "#166B52", "Orders": "#BC6800"}


@pytest.mark.parametrize("kind, slot", [("bar", "x"), ("column", "y")])
def test_threshold_follows_the_numeric_axis(kind, slot):
    chart = visual(kind, gradient={
        "minimum": 99.99, "midpoint": 100, "maximum": 100.01, "palette": "traffic-light",
    })
    colors = chart["colors"]
    assert colors["items"] == [{"guid": "revenue-guid", "datasetId": DATE["datasetId"]}]
    assert colors["settings"]["fieldGuid"] == chart[slot]["items"][0]["guid"]
    assert colors["settings"]["middleThreshold"] == "100"
    assert colors["settings"]["thresholdsMode"] == "manual"


def test_legend_title_and_color_use_the_same_visible_name():
    chart = visual("line", series_titles={"revenue-guid": "Gross sales"},
                   measure_colors={"revenue-guid": "#226633"})
    assert chart["y"]["items"][0]["fakeTitle"] == "Gross sales"
    assert chart["colors"]["settings"]["mountedColors"] == {"Gross sales": "#226633"}


def test_markup_indicator_uses_the_native_metric_variant():
    markup = {**METRIC, "data_type": "markup", "formula": "COLOR(STR([Revenue]), '#335533')"}
    chart = visual("indicator", local_fields=[markup], roles={"measures": [markup["guid"]]})
    assert chart.get("isMarkup") is True


@pytest.mark.parametrize("change", [
    {"local_fields": [{"title": "Missing formula"}]},
    {"local_fields": [METRIC, METRIC]},
    {"point_size_range": {"minimum": 1, "maximum": 7}},
    {"column_styles": {"orders-guid": {"bars": {"color": "invalid"}}}},
    {"series_titles": {"missing-guid": "Unbound"}},
    {"gradient": {"minimum": 10, "maximum": float("inf")}},
])
def test_malformed_specification_rejected_before_dataset_lookup(change):
    obj = draft("line", **change)
    del obj["dataset_fields"]
    assert not validate_drafts([obj])["ok"]


def test_unresolved_formula_reference_is_deferred_only_without_schema():
    obj = example(formula="[External field]")
    assert not validate_drafts([obj])["ok"]
    del obj["dataset_fields"]
    assert validate_drafts([obj])["ok"]


@pytest.mark.parametrize("kind", ["pie", "donut"])
@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_identical_slice_and_color_role_show_category_once(kind, edition):
    roles = {"dimensions": ["date-guid"], "colors": ["date-guid"], "measures": ["revenue-guid"]}
    palette = {"2026-02-01": "#0C8A61", "2026-02-02": "#36546C"}
    chart = visual(kind, edition, roles=roles, dimension_colors=palette)
    assert chart["colors"]["items"][0]["guid"] == "date-guid"
    assert chart["colors"]["settings"]["mountedColors"] == palette
    assert not chart["dimensions"]["items"]
    assert roles["dimensions"] == ["date-guid"]
    plain = visual(kind, edition, roles={"dimensions": ["date-guid"], "measures": ["revenue-guid"]})
    assert plain["dimensions"]["items"][0]["guid"] == "date-guid"


def test_axis_titles_and_scale_label_precision_leave_data_unchanged():
    spec = {"x": {"title": "Volume", "precision": 1, "limits": [0, 100]},
            "y": {"title": "Share", "precision": 2, "postfix": "%"}}
    chart = visual("scatter", roles={"x": ["revenue-guid"], "y": ["orders-guid"], "points": ["date-guid"]},
                   axis_settings=spec)
    horizontal = chart["x"]["settings"]
    assert horizontal["title"] == "manual" and horizontal["titleValue"] == "Volume"
    assert horizontal["scale"] == "manual" and horizontal["scaleValue"] == ["0", "100"]
    vertical = chart["y"]["settings"]
    assert vertical["axisFormatMode"] == "manual"
    assert vertical["axisLabelFormatting"] == {
        "showRankDelimiter": True, "format": "number", "precision": 2, "postfix": "%"
    }
    assert chart["y"]["items"][0]["guid"] == "orders-guid"
    base = visual("scatter", roles={"x": ["revenue-guid"], "y": ["orders-guid"], "points": ["date-guid"]})
    assert chart["y"]["items"] == base["y"]["items"]
    dated = visual("line", axis_settings={"x": {"date_format": "MMM YY"}})
    assert dated["x"]["settings"]["axisLabelDateFormat"] == "MMM YY"


@pytest.mark.parametrize("bad", [
    {"limits": [100, 0]}, {"limits": [0, float("nan")]}, {"precision": True}, {"title": " "},
    {"date_format": "MMM", "precision": 3}, {"postfix": 5}, {"arbitrary": "value"}, {},
])
def test_inconsistent_or_open_axis_options_rejected(bad):
    assert not validate_drafts([draft("line", axis_settings={"x": bad})])["ok"]


@pytest.mark.parametrize("installation", ["yacloud", "enterprise"])
def test_rebinding_requires_replacing_old_wizard_sort_even_when_only_sources_changed(installation):
    from datalens_dev_mcp.api.schemas import OperationRegistry
    from datalens_dev_mcp.wizard.native import validate_native_change

    registry = OperationRegistry.load(installation)
    previous = {"entry": {"data": {
        "sources": {"datasetsIds": ["alpha", "shared"]},
        "visualization": {
            "type": "line",
            "sort": {"items": [{"guid": "day", "datasetId": "alpha", "direction": "ASC"}]},
            "y": {"items": [{"guid": "amount", "datasetId": "shared"}]},
            "future": {"datasetId": "alpha"},
        },
    }}}
    replacement = deepcopy(previous)
    data = replacement["entry"]["data"]
    data["sources"]["datasetsIds"] = ["beta", "shared"]
    with pytest.raises(ValueError, match="sort/items/0/datasetId"):
        validate_native_change(previous, replacement, registry)
    data["visualization"]["sort"]["items"][0].update(guid="other-date", datasetId="beta")
    validate_native_change(previous, replacement, registry)
    assert data["visualization"]["future"] == {"datasetId": "alpha"}


def test_edited_wizard_role_cannot_reference_a_different_dataset():
    from datalens_dev_mcp.api.schemas import OperationRegistry
    from datalens_dev_mcp.wizard.native import validate_native_change

    previous = {"data": {"sources": {"datasetsIds": ["alpha"]},
                         "visualization": {"type": "line", "x": {"items": []}}}}
    proposed = deepcopy(previous)
    proposed["data"]["visualization"]["x"]["items"] = [{"guid": "date", "datasetId": "unrelated"}]
    with pytest.raises(ValueError, match="x/items/0/datasetId"):
        validate_native_change(previous, proposed, OperationRegistry.load())
