"""An execution-stage date type risk is advisory and must never rewrite the measured value."""
import json
from copy import deepcopy
from pathlib import Path

import pytest
from test_native_wizard import draft

from datalens_dev_mcp.authoring.artifacts import artifact_reference, write_private_json


def example():
    guide = Path(__file__).parents[2] / "skills/datalens-dataset-wizard/references/window-date-parameters.md"
    return json.loads(guide.read_text(encoding="utf-8").split("```json")[1].split("```")[0])


def warnings(item):
    return [w for w in item["warnings"] if w["code"] == "window_date_parameter_unverified"]


def test_lag_and_two_parameter_dates_warn_without_rewriting_either(enterprise_26_10, tmp_path):
    site = enterprise_26_10
    chart = example()
    original = deepcopy(chart)
    path = tmp_path / "window.json"
    write_private_json(path, chart)
    ref = artifact_reference(str(path))
    result = site.invoke("editor_validate", drafts=[ref, draft("indicator")], destination={"workbook_id": "book"},
                         output_dir=str(tmp_path / "requests"))
    assert result["ok"] and result["provider_writes"] == 0 and not site.calls, result
    first, other = result["items"]
    assert first["status"] == other["status"] == "valid" and not warnings(other)
    body = json.loads(Path(first["prepared_request"]["artifact_path"]).read_bytes())
    site.registry.validate("createWizardChart", body)
    updates = {op["field"]["guid"]: op["field"] for op in body["data"]["sources"]["updates"]}
    assert updates["previous"]["formula"] == original["wizard"]["local_fields"][0]["formula"]
    for field in original["dataset_fields"][2:]:
        param = updates[field["guid"]]
        assert param["calc_mode"] == "parameter" and param["cast"] == param["data_type"] == "date"
        assert param["default_value"] == field["default_value"] and param["datasetId"] == "daily"
    assert artifact_reference(str(path)) == ref and chart == original
    warning, = warnings(first)
    assert warning["path"] == "drafts/0/wizard/local_fields/0/formula"
    assert "DATETRUNC" in warning["message"] and "LAG" in warning["message"]
    assert "Window start" not in str(warning) and "2024-" not in str(warning)


@pytest.mark.parametrize("formula,expected", [
    ('IF DATETRUNC([Window start], "month") = [Day] THEN LAG([Amount]) ELSE [Amount] END', True),
    ('case datetrunc( /*date*/ [Window end], "month") when [Day] then lag ([Amount]) else [Amount] end', True),
    ('LAG(IF(DATETRUNC([Window start], "month") = [Day], [Amount], 0))', True),
    ('IF(DATETRUNC(DATE([Window start]), "month") = [Day], LAG([Amount]), [Amount])', False),
    ('IF(DATETRUNC([Day], "month") = [Window start], LAG([Amount]), [Amount])', False),
    ('IF(DATETRUNC(DATE([Window start]), "month") = DATETRUNC([Window end], "month"), LAG([Amount]), 0)', True),
    ('IF(DATETRUNC([Window start], "month") = [Day], [Amount], 0) /* LAG([Amount]) */', False),
    ('IF("DATETRUNC([Window start], month)" = "", LAG([Amount]), [Amount])', False),
    ('IF(1 = 1, LAG([Amount]), DAY(DATETRUNC([Window start], "month")))', False),
    ('LAG([Amount] ORDER BY DATETRUNC([Window end], "month"))', False),
])
def test_parameter_is_the_direct_argument_in_a_window_condition(enterprise_26_10, formula, expected):
    chart = example()
    chart["wizard"]["local_fields"][0]["formula"] = formula
    result = enterprise_26_10.invoke("editor_validate", drafts=[chart])
    assert result["ok"] and not enterprise_26_10.calls, result
    assert bool(warnings(result["items"][0])) is expected


def test_only_consumed_measures_and_known_date_parameters(enterprise_26_10):
    site = enterprise_26_10
    chart = example()
    wizard = chart["wizard"]
    wizard["roles"]["y"] = ["amount"]
    assert not warnings(site.invoke("editor_validate", drafts=[chart])["items"][0])
    wizard["local_fields"].append({"guid": "delta", "title": "Delta", "type": "MEASURE", "data_type": "float",
                                   "formula": "[Amount] - [Previous]"})
    wizard["roles"]["y"] = ["delta"]
    warning, = warnings(site.invoke("editor_validate", drafts=[chart])["items"][0])
    assert warning["path"] == "drafts/0/wizard/local_fields/0/formula"
    for field in chart["dataset_fields"][2:]:
        field.update(calc_mode="direct", source=field["guid"])
        del field["default_value"]
    assert not warnings(site.invoke("editor_validate", drafts=[chart])["items"][0])


def test_cloud_does_not_inherit_an_enterprise_engine_assumption(installation):
    result = installation("yacloud").invoke("editor_validate", drafts=[example()])
    assert result["ok"] and not warnings(result["items"][0]), result


def test_readback_measure_filter_untyped_and_ambiguous_names(enterprise_26_10):
    chart = example()
    wizard = chart["wizard"]
    formula = wizard.pop("local_fields")[0]
    chart["dataset_fields"].append(dict(formula, calc_mode="formula", cast="float", valid=True))
    wizard["roles"]["y"] = ["amount"]
    wizard["filters"] = [{"field_guid": "previous", "operation": "GT", "values": ["0"]}]
    for param in chart["dataset_fields"][2:4]:
        del param["cast"], param["data_type"]
    result = enterprise_26_10.invoke("editor_validate", drafts=[chart])
    warning, = warnings(result["items"][0])
    assert warning["path"] == "drafts/0/dataset_fields/4/formula"
    # A field of the same title in incomplete metadata cannot prove a parameter reference.
    for param in chart["dataset_fields"][2:4]:
        chart["dataset_fields"].append(dict(chart["dataset_fields"][0], guid="other-" + param["guid"], title=param["title"]))
    result = enterprise_26_10.invoke("editor_validate", drafts=[chart])
    assert not warnings(result["items"][0])
    assert not enterprise_26_10.calls
