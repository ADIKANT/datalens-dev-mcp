"""Data evidence remains distinct from saved state and visual acceptance."""
import base64
from pathlib import Path
from types import SimpleNamespace

import pytest

from datalens_dev_mcp import server
from datalens_dev_mcp.config import DataLensConfig


@pytest.fixture
def fake(monkeypatch, tmp_path):
    calls, replies, meta = [], [], []
    def invoke(method, body):
        calls.append((method, body))
        return replies.pop(0)

    def metadata(kind, dataset_id, *, branch, revision_id):
        meta.append((kind, dataset_id, branch, revision_id))
        guid = revision_id or branch
        return {"identity": {"revision_id": guid}, "object": {
            "dataset": {"result_schema": [{"guid": guid, "title": "Value", "data_type": "integer"}]}}}

    rt = SimpleNamespace(api=SimpleNamespace(read=invoke, write=invoke),
                         sdk=SimpleNamespace(get_dataset_data=lambda body: invoke("getDatasetData", body)),
                         config=DataLensConfig(org_id="synthetic", iam_token="test"))
    monkeypatch.setattr(server, "get_runtime", lambda: rt)
    monkeypatch.setattr(server, "_read_service", lambda: SimpleNamespace(object_get=metadata))
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    return calls, replies, meta


@pytest.mark.parametrize("choice", [{"branch": "saved"}, {"branch": "published"}, {"revision_id": "historical"}])
def test_data_revision_and_schema_are_selected_together(fake, choice):
    calls, replies, meta = fake
    column = next(iter(choice.values()))
    replies.append({"schema": [{"guid": column, "name": "Value", "type": "integer"}], "rows": [[0]]})
    result = server.call_tool("dl_dataset_preview", {"dataset_id": "synthetic", "columns": [column],
        "sort": [{"column": column, "direction": "asc"}], "workbook_id": "book", **choice})["structuredContent"]
    assert result["ok"], result
    assert result["rows"] == [[0]] and result["metadata_revision"] == column
    assert meta == [("dataset", "synthetic", choice.get("branch", "saved"), choice.get("revision_id"))]
    assert (result["source_mode"] == "extract_possible") == (column == "published")
    assert calls[0][1].get("branch") == choice.get("branch")
    assert calls[0][1].get("revId") == choice.get("revision_id")
    assert calls[0][1]["sort"] == [{"guid": column, "direction": "asc"}]
    assert calls[0][1]["workbookId"] == "book"


def test_no_cross_revision_guid_or_offset_without_sort(fake):
    calls, _, _ = fake
    for extra in [{"branch": "saved", "revision_id": "both"}, {"branch": "published", "offset": 1},
                  {"branch": "saved", "fields": [{"guid": "published", "title": "Value"}]}]:
        assert server.call_tool("dl_dataset_preview", {"dataset_id": "dataset", "columns": ["published"], **extra})["isError"]
    assert not calls


def test_editor_raw_and_multiple_results(fake):
    calls, replies, _ = fake
    data = [{"schema": [{"name": "x"}, {"name": "x"}], "rows": [["0001", None]]},
            {"schema": [{"name": "y"}], "rows": [[0]]}, {"rawData": {"data": {"raw": "значение"}}}]
    replies.append({"chartType": "editor", "results": data})
    result = server.call_tool("dl_chart_data", {"chart_id": "test", "branch": "saved",
                                              "params": {"region": ["a", "b"]}})["structuredContent"]
    assert result["ok"] and result["results"] == data and result["statistics"]["cells"] == 3
    assert not result["visual_verified"] and calls[0][1]["branch"] == "saved"


@pytest.mark.parametrize("chart_type", ["ql", "wizard"])
def test_chart_samples_keep_exact_artifact(fake, chart_type):
    _, replies, _ = fake
    schema = [{"name": "number", "type": "integer"}]
    replies.append({"chartType": chart_type, "results": [{"schema": schema, "rows": [[1], [2]]}]})
    out = server.call_tool("dl_chart_data", {"chart_id": "chart", "max_rows": 1})["structuredContent"]
    assert out["ok"], out
    assert out["truncated"] and out["results"][0]["rows"] == [[1]]
    assert Path(out["artifact"]["artifact_path"]).stat().st_mode & 0o777 == 0o600


def test_editor_result_limits_and_invalid_arguments(fake):
    calls, replies, _ = fake
    for arg in ({"branch": "saved", "revision_id": "x"}, {"params": {"num": 1}}):
        assert server.call_tool("dl_chart_data", {"chart_id": "test", **arg})["isError"]
    assert not calls
    replies.append({"chartType": "editor", "results": [{"rawData": {"data": "я" * 131072}}]})
    assert server.call_tool("dl_chart_data", {"chart_id": "test"})["isError"]


def test_screenshot_delivery_and_http_200_error(fake):
    calls, replies, _ = fake
    args = {"object_type": "dashboard", "object_id": "synthetic"}
    for invalid in ({"s3": True}, {"width": 6001}, {"format": "svg"}):
        assert server.call_tool("dl_screenshot", {**args, **invalid})["isError"]
    assert not calls
    replies.append({"status": 500, "code": "RENDER_ERROR", "message": "private"})
    response = server.call_tool("dl_screenshot", args)
    assert response["isError"] and "private" not in str(response)
    image = b"\x89PNG\r\n\x1a\nexample"
    replies.append({"data": base64.b64encode(image).decode()})
    response = server.call_tool("dl_screenshot", args)["structuredContent"]
    assert not response["visual_verified"] and Path(response["artifact"]["artifact_path"]).read_bytes() == image
    name, body = calls[-1]
    assert name == "getDashScreenshot" and body["base64"] and not body["s3"]
    replies.append({"data": "https://example.invalid/image?signature=private"})
    response = server.call_tool("dl_screenshot", {**args, "s3": True, "allow_upload": True})
    assert not response["isError"] and "signature" not in str(response["content"])


def test_entry_state_readback_and_identity(fake):
    calls, replies, _ = fake
    data = {"params": {"region": ["north"]}}
    state = {"entryId": "dashboard", "hash": "sample", "data": data, "createdAt": "2026-01-01"}
    replies.extend([{"hash": "sample"}, state, {**state, "entryId": "different"}])
    response = server.call_tool("dl_entry_state_create", {"entry_id": "dashboard", "data": data})
    assert response["structuredContent"]["readback_verified"]
    assert [m for m, _ in calls] == ["createEntryState", "getEntryState"]
    assert server.call_tool("dl_entry_state_get", {"entry_id": "dashboard", "state_hash": "sample"})["isError"]

@pytest.mark.parametrize(("first", "following", "verified"), [
    ([[1], [2], [3]], [[3]], True), ([[1], [2], [3]], [[4]], False),
    ([[1], [2], [3]], [], False), ([[1], [2], [3]], [[2]], False),
])
def test_deterministic_preview_checks_the_next_row_without_an_extra_query(fake, first, following, verified):
    calls, responses, _ = fake
    schema = [{"name": "Value", "guid": "published", "type": "integer"}]
    responses.extend([{"schema": schema, "rows": first}, {"schema": schema, "rows": following}])
    result = server.call_tool("dl_dataset_preview", {"dataset_id": "d", "branch": "published",
        "columns": ["published"], "limit": 2, "max_pages": 2, "tie_breaker_guids": ["published"],
        "sort": [{"column": "published", "direction": "asc"}]})["structuredContent"]
    assert result["ok"], result
    assert [(body["limit"], body["offset"]) for _, body in calls] == [(3, 0), (2, 2)]
    assert result["complete"] == verified
    assert result["rows"] == first[:2] + following
    assert ("pagination_boundary_changed" in str(result["warnings"])) != verified


def test_selected_revision_cannot_silently_discard_a_supplied_calculation(fake):
    calls, responses, _ = fake
    responses.append({"schema": [{"guid": "saved", "name": "Value", "type": "integer"}], "rows": [[7]]})
    result = server.call_tool("dl_dataset_preview", {"dataset_id": "d", "branch": "saved",
        "columns": ["saved"], "fields": [{"title": "Value", "guid": "saved", "formula": "SUM([Value])"}]})
    assert not calls and result["isError"] and "unsaved_calculated_field" in str(result)


def test_repeated_page_no_longer_counts_as_authoritative_even_with_short_last_page(fake):
    calls, responses, _ = fake
    schema = [{"name": "Value", "guid": "published", "type": "integer"}]
    responses.extend([{"schema": schema, "rows": [[10], [20], [20]]}, {"schema": schema, "rows": [[20]]}])
    result = server.call_tool("dl_dataset_preview", {"dataset_id": "d", "branch": "published",
        "columns": ["published"], "limit": 2, "max_pages": 2, "tie_breaker_guids": ["published"],
        "sort": [{"column": "published", "direction": "asc"}]})["structuredContent"]
    assert len(calls) == 2 and result["ok"] and not result["complete"]
    assert "pagination_duplicate" in str(result["warnings"])


def test_preview_detects_workbook_mismatch_in_camel_case_metadata(fake, monkeypatch):
    calls, responses, _ = fake
    fields = [{"name": "Value", "title": "Value", "guid": "saved", "type": "integer"}]
    responses.append({"schema": fields, "rows": [[7]]})
    monkeypatch.setattr(server, "_read_service", lambda: SimpleNamespace(object_get=lambda *a, **k: {
        "object": {"workbookId": "other", "dataset": {"result_schema": fields}}}))
    result = server.call_tool("dl_dataset_preview", {"dataset_id": "d", "branch": "saved",
        "columns": ["saved"], "workbook_id": "target"})
    assert result["isError"] and not calls
