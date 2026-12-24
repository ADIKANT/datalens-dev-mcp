"""Compare the advice with the series present in a serialized chart."""
from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest
from datalens_sdk import DataLensClientYC, EntryLocation
from test_native_wizard import draft

from datalens_dev_mcp.api.schemas import OperationRegistry
from datalens_dev_mcp.authoring.ql import prepare_ql
from datalens_dev_mcp.authoring.validation import validate_drafts
from datalens_dev_mcp.wizard.authoring import resolve_wizard_presentation


def _preview(tmp_path, obj, edition="enterprise"):
    original = deepcopy(obj)
    result = validate_drafts([obj], installation=edition, destination={"workbook_id": "book"},
                             output_dir=str(tmp_path))
    assert result["ok"] and result["provider_writes"] == 0, result
    assert obj == original
    item = result["items"][0]
    request = json.loads(Path(item["prepared_request"]["artifact_path"]).read_text())
    OperationRegistry.load(edition, "3").validate("createWizardChart", request)
    warnings = [w["path"] for w in item["warnings"] if w["code"] == "legend_redundant"]
    return request["data"]["visualization"], warnings


@pytest.mark.parametrize(("kind", "measures", "groups"), [("bar", "x", "y"), ("column", "y", "x")])
@pytest.mark.parametrize("count", [1, 2, 3])
def test_legend_tracks_plotted_measures_and_preserves_explicit_show(tmp_path, kind, measures, groups, count):
    palette = {"revenue-guid": "#1752af", "orders-guid": "#ad5420", "plan": "#4f765b"}
    chosen = list(palette)[:count]
    roles = {groups: ["date-guid"], measures: chosen, "labels": chosen}
    obj = draft(kind, roles=roles, legend="show", measure_colors={key: palette[key] for key in chosen})
    obj["dataset_fields"].append({**obj["dataset_fields"][1], "guid": "plan", "name": "plan",
                                  "title": "Plan", "formula": "SUM([plan])"})
    visual, warnings = _preview(tmp_path, obj)
    assert [i["guid"] for i in visual[measures]["items"]] == chosen
    assert visual["chartSettings"]["legendMode"] == "show"
    assert visual["colors"]["settings"]["mountedColors"] == dict(
        zip(["Revenue", "Orders", "Plan"][:count], [palette[key] for key in chosen], strict=True))
    assert warnings == (["drafts/0/wizard/legend"] if count == 1 else [])
    del obj["wizard"]["legend"]
    automatic, _ = _preview(tmp_path, obj, "yacloud")
    assert automatic["chartSettings"]["legendMode"] == ("hide" if count == 1 else "show")


@pytest.mark.parametrize(("kind", "split", "field"), [
    ("bar", "colors", "region"), ("column", "colors", "region"),
    ("line", "shapes", "region"), ("line", "y2", "orders-guid"),
    ("bar_100p", "x", "orders-guid"), ("column_100p", "y", "orders-guid"),
])
def test_second_measure_or_split_keeps_the_legend(tmp_path, kind, split, field):
    obj = draft(kind, legend="show")
    obj["dataset_fields"].append({"guid": "region", "title": "Region", "type": "DIMENSION",
                                  "data_type": "string", "calc_mode": "direct"})
    obj["wizard"]["roles"].setdefault(split, []).append(field)
    visual, warnings = _preview(tmp_path, obj)
    assert not warnings
    assert visual["chartSettings"]["legendMode"] == "show"
    assert visual[split]["items"][-1]["guid"] == field
    del obj["wizard"]["legend"]
    automatic, _ = _preview(tmp_path, obj)
    assert automatic["chartSettings"]["legendMode"] == "show"


def test_scale_and_slice_legends_are_not_inferred_from_a_single_y_field(tmp_path):
    gradient = draft("column", gradient={"minimum": 0, "maximum": 100}, legend="show")
    scale, warnings = _preview(tmp_path, gradient, "yacloud")
    assert not warnings and scale["colors"]["settings"]["colorMode"] == "gradient"
    pie, warnings = _preview(tmp_path, draft("pie", legend="show"))
    assert not warnings and pie["chartSettings"]["legendMode"] == "show"


def test_incomplete_horizontal_measure_palette_is_still_rejected():
    obj = draft("bar", roles={"x": ["revenue-guid", "orders-guid"], "y": ["date-guid"]},
                legend="show", measure_colors={"revenue-guid": "#1752af"})
    result = validate_drafts([obj], installation="enterprise")
    assert not result["ok"] and not result["provider_writes"]
    assert "assign every x measure" in str(result["items"][0]["errors"])


def test_explicit_and_project_legend_settings_override_automatic_choice(tmp_path):
    config = tmp_path / ".datalens" / "authoring.json"
    config.parent.mkdir()
    config.write_text(json.dumps({"families": {"categorical_bar": {"legend": {"mode": "hidden"}}}}))
    spec = draft("bar", roles={"x": ["revenue-guid", "orders-guid"], "y": ["date-guid"]})["wizard"]
    spec["project_root"] = str(tmp_path)
    assert resolve_wizard_presentation(spec)[0]["legend"] == "hide"
    assert resolve_wizard_presentation({**spec, "legend": "show"})[0]["legend"] == "show"
    spec["presentation"] = {"legend": {"mode": "dynamic_series"}}
    assert resolve_wizard_presentation(spec)[0]["legend"] == "show"
    assert resolve_wizard_presentation({**spec, "legend": "hide"})[0]["legend"] == "hide"


@pytest.mark.parametrize(("kind", "measure", "count", "mode"), [
    ("bar", "x", 1, "hide"), ("bar", "x", 2, "show"), ("bar_100p", "x", 2, "show"),
    ("column", "y", 2, "show"),
])
def test_ql_legend_uses_the_measure_placeholder(kind, measure, count, mode):
    roles = {"x" if measure == "y" else "y": ["region"],
             measure: [{"name": name, "cast": "integer"} for name in ["actual", "target"][:count]]}
    spec = {"connection_id": "source", "language": "sql", "visualization": kind, "roles": roles,
            "query": "SELECT 'A' AS region, 1 AS actual, 2 AS target"}
    _, wire = prepare_ql(DataLensClientYC(http_client=object()), spec, name="Comparison",
                         location=EntryLocation.workbook("book"), registry=OperationRegistry.load("yacloud", "3"))
    data = wire["data"]
    items = next(p["items"] for p in data["visualization"]["placeholders"] if p["id"] == measure)
    assert len(items) == count
    assert data["extraSettings"]["legendMode"] == mode
