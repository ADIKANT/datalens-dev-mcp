from __future__ import annotations

from typing import Any

from datalens_sdk import DataLensClientYC, Dataset, WizardLocalField, Workbook
from datalens_sdk.converter.wizard import WizardChartConverter

from datalens_dev_mcp.dataset.contracts import validate_dataset_fields, validate_visualization_fields, wire_fields
from datalens_dev_mcp.dataset.preview import DatasetPreviewService, compile_preview_request
from datalens_dev_mcp.server import list_tools
from datalens_dev_mcp.wizard.authoring import inspect_wizard_shape, wizard_builder

FIELDS = [
    {
        "guid": "date-guid",
        "title": "Day",
        "name": "day",
        "calc_mode": "direct",
        "type": "DIMENSION",
        "data_type": "date",
        "source": "day",
        "unique": True,
    },
    {
        "guid": "revenue-guid",
        "title": "Revenue",
        "name": "revenue",
        "calc_mode": "formula",
        "type": "MEASURE",
        "data_type": "float",
        "aggregation": "sum",
        "formula": "SUM([revenue])",
    },
    {
        "guid": "orders-guid",
        "title": "Orders",
        "name": "orders",
        "calc_mode": "formula",
        "type": "MEASURE",
        "data_type": "integer",
        "aggregation": "sum",
        "formula": "SUM([orders])",
    },
]


class FakeApi:
    def __init__(self, replies: list[dict[str, Any]]) -> None:
        self.replies = list(replies)
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def read(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((method, dict(payload)))
        return self.replies.pop(0)


def test_dataset_validation_preserves_guids_and_measure_levels() -> None:
    result = validate_dataset_fields(FIELDS)
    assert result["ok"] is True
    assert [field["guid"] for field in result["fields"]] == ["date-guid", "revenue-guid", "orders-guid"]
    assert {field["guid"]: field["calculation_level"] for field in result["fields"]} == {
        "date-guid": "row",
        "orders-guid": "aggregate",
        "revenue-guid": "aggregate",
    }


def test_lod_and_time_intelligence_are_rejected_across_fields() -> None:
    fields = [
        {"guid": "lod", "title": "LOD", "type": "MEASURE", "formula": "SUM([x] FIXED [region])"},
        {"guid": "ago", "title": "Previous", "type": "MEASURE", "formula": "AGO([lod], 'year')"},
    ]
    assert validate_dataset_fields(fields)["ok"] is True
    result = validate_visualization_fields(fields, ["lod", "ago"])
    assert result["ok"] is False
    assert any(issue["code"] == "lod_with_time_intelligence" for issue in result["issues"])


def test_preview_requires_real_guids_and_deterministic_multipage_sort() -> None:
    invalid = compile_preview_request(
        dataset_id="dataset-1",
        fields=FIELDS,
        columns=["Revenue"],
        sort=[],
        max_pages=2,
    )
    assert invalid["ok"] is False
    assert "Revenue" not in invalid["request"]["columns"]

    valid = compile_preview_request(
        dataset_id="dataset-1",
        fields=FIELDS,
        columns=["date-guid", "revenue-guid"],
        sort=[{"guid": "date-guid", "direction": "asc"}],
        tie_breaker_guids=["date-guid"],
        max_pages=2,
        limit=2,
    )
    assert valid["ok"] is True
    assert valid["request"]["columns"] == ["date-guid", "revenue-guid"]


def test_preview_executes_bounded_pages_with_stable_offsets(monkeypatch) -> None:
    ticks = iter((0, 2_500_000, 90_000_000, 91_750_000))
    monkeypatch.setattr("datalens_dev_mcp.dataset.preview.perf_counter_ns", lambda: next(ticks))
    schema = [{"guid": "date-guid"}, {"guid": "revenue-guid"}]
    api = FakeApi([
        {"schema": schema, "rows": [["2026-01-01", 10], ["2026-01-02", 20]]},
        {"schema": schema, "rows": []},
    ])
    result = DatasetPreviewService(api, saved_fields=lambda _: FIELDS).preview(
        dataset_id="dataset-1",
        fields=FIELDS,
        columns=["date-guid", "revenue-guid"],
        sort=[{"guid": "date-guid", "direction": "asc"}],
        tie_breaker_guids=["date-guid"],
        max_pages=2,
        limit=2,
    )
    assert result["ok"] is True
    assert result["rows"] == [["2026-01-01", 10], ["2026-01-02", 20]]
    assert [payload["offset"] for _, payload in api.calls] == [0, 2]
    assert result["query_elapsed_ms"] == 4.25


def test_technical_measure_fields_cannot_be_columns_filters_or_dataset_guids() -> None:
    for technical in ("Measure Names", "Measure Values"):
        result = compile_preview_request(
            dataset_id="dataset-1",
            fields=FIELDS,
            columns=["date-guid"],
            filters=[{"guid": technical, "operation": "EQ", "values": ["Revenue"]}],
        )
        assert result["ok"] is False
        assert any("technical" in issue["code"] for issue in result["issues"])


def test_official_sdk_compiles_current_multi_measure_wizard_shape() -> None:
    dataset = Dataset(id="dataset-1", result_schema=tuple(wire_fields(FIELDS)))
    client = DataLensClientYC(auth=None)
    try:
        builder = wizard_builder(client, dataset, {
            "visualization": "line", "roles": {"x": ["date-guid"], "y": ["revenue-guid", "orders-guid"]},
            "title": "Revenue and orders by day",
        }, name="Synthetic", location=Workbook.workbook("workbook-1"))
        builder.add_local_field(WizardLocalField(guid="avg-check-local", title="Average check",
            formula="SUM([revenue]) / SUM([orders])", cast="float", type="MEASURE",
            autoaggregated=False, aggregation="none"))
        payload = WizardChartConverter.from_domain_create(builder.to_spec()).to_payload()
    finally:
        client.close()
    assert payload["data"]["sources"]["datasetsIds"] == ["dataset-1"]
    slots = payload["data"]["visualization"]
    assert [item["guid"] for item in slots["y"]["items"]] == ["revenue-guid", "orders-guid"]
    assert all(item["datasetId"] == "dataset-1" for item in slots["y"]["items"])
    assert "placeholders" not in slots
    assert "datasetsPartialFields" not in payload["data"]
    assert all(field["guid"] != "avg-check-local" for field in dataset.result_schema)
    assert any(update["field"]["guid"] == "avg-check-local" for update in payload["data"]["sources"]["updates"])


def test_existing_wizard_shape_is_detected_not_reinvented() -> None:
    assert inspect_wizard_shape({"datasetsPartialFields": [[{"guid": "a"}]]})["partial_fields_shape"] == "nested"
    assert inspect_wizard_shape({"datasetsPartialFields": [{"guid": "a"}]})["partial_fields_shape"] == "flat"
    assert inspect_wizard_shape({})["update_safe"] is False


def test_l04_public_tools_are_dataset_specific() -> None:
    schemas = {tool["name"]: tool for tool in list_tools()}
    assert schemas["dl_dataset_validate"]["annotations"]["readOnlyHint"] is True
    assert schemas["dl_dataset_preview"]["inputSchema"]["required"] == ["dataset_id", "columns"]


def test_duplicate_titles_rejected_even_with_distinct_guids():
    result = validate_dataset_fields([{"guid": "first", "title": "Same"}, {"guid": "second", "title": "Same"}])
    assert not result["ok"]
    assert result["issues"][0]["code"] == "field_title_duplicate"
