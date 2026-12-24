"""A ranking can restrict visible categories without becoming another series or label."""
import json
from copy import deepcopy
from pathlib import Path

import pytest
from test_native_wizard import draft

from datalens_dev_mcp.authoring.artifacts import artifact_reference, write_private_json


def _ranking(kind, sort, *, visible=False):
    category = {"guid": "group", "title": "Area", "calc_mode": "direct", "source": "area",
                "type": "DIMENSION", "data_type": "string", "cast": "string", "valid": True}
    amount = {"guid": "amount", "title": "Amount", "calc_mode": "direct", "source": "amount",
              "type": "MEASURE", "data_type": "float", "cast": "float", "aggregation": "sum", "valid": True}
    rank = {"guid": "rank", "title": "Position", "type": "MEASURE", "data_type": "integer",
            "formula": 'RANK_UNIQUE([Amount], "desc")'}
    x, y = ("amount", "group") if kind == "bar" else ("group", "amount")
    return {"name": "Areas", "client_ref": "areas", "object_type": "wizard_chart",
            "dataset_fields": [category, amount],
            "wizard": {"dataset_id": "totals", "visualization": kind, "local_fields": [rank],
                       "roles": {"x": [x], "y": [y], "labels": ["amount", "rank"] if visible else ["amount"]},
                       "sort": [{"field_guid": sort, "direction": "desc" if sort == "amount" else "asc"}],
                       "filters": [{"field_guid": "rank", "operation": "LT", "values": ["11"]}],
                       "formats": {"amount": {"precision": 2}}}}


def _data(item):
    assert item["status"] == "valid" and not item["errors"]
    request = item["prepared_request"]
    assert request["method"] == "createWizardChart" and request["provider_writes"] == 0
    return json.loads(Path(request["artifact_path"]).read_bytes())["data"]


@pytest.mark.parametrize("kind,axis,dimension", [("bar", "x", "y"), ("column", "y", "x")])
@pytest.mark.parametrize("sort,direction", [("amount", "DESC"), ("rank", "ASC")])
def test_hidden_rank_in_filter_and_sort(enterprise_26_10, tmp_path, kind, axis, dimension, sort, direction):
    site = enterprise_26_10
    chart = _ranking(kind, sort)
    path = tmp_path / "areas.json"
    write_private_json(path, chart)
    ref = artifact_reference(str(path))
    result = site.invoke("editor_validate", drafts=[ref, draft("indicator")],
                         destination={"workbook_id": "book"}, output_dir=str(tmp_path / "requests"))
    assert result["ok"] and result["provider_writes"] == 0 and not site.calls, result
    first, sibling = result["items"]
    assert _data(sibling)["visualization"]["type"] == "metric"
    data = _data(first)
    view = data["visualization"]
    amount = {"guid": "amount", "datasetId": "totals", "formatting": {"precision": 2, "showRankDelimiter": True}}
    assert view[axis]["items"] == view["labels"]["items"] == [amount]
    assert view[dimension]["items"] == [{"guid": "group", "datasetId": "totals"}]
    assert view["sort"]["items"] == [{"guid": sort, "datasetId": "totals", "direction": direction}]
    assert data["sources"]["filters"] == [{"guid": "rank", "datasetId": "totals",
                                          "filter": {"operation": {"code": "LT"}, "value": ["11"]}}]
    update, = data["sources"]["updates"]
    field = update["field"]
    assert update["action"] == "add_field" and field["local"] is True
    assert (field["guid"], field["type"], field["formula"]) == ("rank", "MEASURE", 'RANK_UNIQUE([Amount], "desc")')
    assert artifact_reference(str(path)) == ref


def test_visible_rank_keeps_explicit_label_format(enterprise_26_10, tmp_path):
    chart = _ranking("bar", "rank", visible=True)
    chart["wizard"]["formats"]["rank"] = {"precision": 0}
    result = enterprise_26_10.invoke("editor_validate", drafts=[chart], destination={"workbook_id": "book"},
                                     output_dir=str(tmp_path))
    assert result["ok"]
    data = _data(result["items"][0])
    labels = data["visualization"]["labels"]["items"]
    assert [(item["guid"], item["formatting"]["precision"]) for item in labels] == [("amount", 2), ("rank", 0)]
    assert data["sources"]["filters"][0]["guid"] == "rank"


def test_local_sum_precedes_rank_and_supplies_default_labels(enterprise_26_10, tmp_path):
    chart = _ranking("bar", "rank")
    chart["dataset_fields"][1].update(guid="gross", title="Gross", source="gross", type="DIMENSION", aggregation="none")
    wizard = chart["wizard"]
    del wizard["formats"], wizard["roles"]["labels"]
    wizard["local_fields"].insert(0, {"guid": "amount", "title": "Amount", "formula": "SUM([Gross])",
                                      "type": "MEASURE", "data_type": "float"})
    result = enterprise_26_10.invoke("editor_validate", drafts=[chart], destination={"workbook_id": "book"},
                                     output_dir=str(tmp_path))
    assert result["ok"]
    data = _data(result["items"][0])
    assert [item["field"]["formula"] for item in data["sources"]["updates"]] == [
        "SUM([Gross])", 'RANK_UNIQUE([Amount], "desc")',
    ]
    assert [item["guid"] for item in data["visualization"]["labels"]["items"]] == ["amount"]
    assert data["sources"]["filters"][0]["guid"] == "rank"
    assert data["visualization"]["sort"]["items"][0]["guid"] == "rank"


def test_invalid_hidden_format_and_sdk_rejection_are_local_to_each_draft(enterprise_26_10, tmp_path):
    site = enterprise_26_10
    bad_format = _ranking("column", "amount")
    bad_format["wizard"]["formats"]["rank"] = {"precision": 0}
    bad_palette = _ranking("bar", "rank", visible=True)
    bad_palette["client_ref"] = "palette"
    bad_palette["wizard"]["palette"] = "private-marker"
    bad_filter = _ranking("bar", "amount")
    bad_filter["client_ref"] = "filter"
    bad_filter["wizard"]["filters"][0]["field_guid"] = "absent"
    charts = [bad_format, bad_palette, bad_filter, draft("indicator")]
    original = deepcopy(charts)
    result = site.invoke("editor_validate", drafts=charts, destination={"workbook_id": "book"},
                         output_dir=str(tmp_path))
    assert not result["ok"] and "items" in result and "private-marker" not in str(result), result
    assert not site.calls and result["provider_writes"] == 0 and charts == original
    invalid, sdk, unknown, sibling = result["items"]
    for index, item in enumerate((invalid, sdk, unknown)):
        assert (item["index"], item["client_ref"]) == (index, charts[index]["client_ref"])
        assert item["status"] == "invalid" and "prepared_request" not in item
        assert item["errors"][0]["code"] == "wizard_compilation_invalid"
    assert "wizard/formats" in invalid["errors"][0]["message"]
    assert "absent from Dataset readback" in unknown["errors"][0]["message"]
    assert _data(sibling)["visualization"]["type"] == "metric"


def test_validate_rank_before_schema_discovery_and_dataset_binding(installation):
    site = installation("enterprise")
    chart = _ranking("column", "rank")
    assert site.invoke("editor_validate", drafts=[chart])["ok"]
    del chart["dataset_fields"]
    assert site.invoke("editor_validate", drafts=[chart])["ok"]
    chart["wizard"]["formats"]["rank"] = {"precision": 0}
    result = site.invoke("editor_validate", drafts=[chart])
    assert not result["ok"] and "wizard/formats" in result["items"][0]["errors"][0]["message"]
    assert site.runtime.capabilities.status == "unverified" and not site.calls
