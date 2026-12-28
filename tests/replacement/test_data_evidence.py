"""Data evidence remains distinct from saved state and visual acceptance."""
import base64
from pathlib import Path
from types import SimpleNamespace

import pytest
from private_files import assert_private

from datalens_dev_mcp import server
from datalens_dev_mcp.config import DataLensConfig


@pytest.fixture
def fake(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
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


def test_editor_raw_and_multiple_results(fake, monkeypatch):
    ticks = iter([10_000_000, 15_625_000])
    monkeypatch.setattr(server.evidence, "perf_counter_ns", lambda: next(ticks))
    calls, replies, _ = fake
    data = [{"schema": [{"name": "x"}, {"name": "x"}], "rows": [["0001", None]]},
            {"schema": [{"name": "y"}], "rows": [[0]]}, {"rawData": {"data": {"raw": "значение"}}}]
    replies.append({"chartType": "editor", "results": data})
    result = server.call_tool("dl_chart_data", {"chart_id": "test", "branch": "saved",
                                              "params": {"region": ["a", "b"]}})["structuredContent"]
    assert result["ok"] and result["results"] == data and result["statistics"]["cells"] == 3
    assert not result["visual_verified"] and calls[0][1]["branch"] == "saved"
    assert len(calls) == 1 and result["elapsed_ms"] == 5.625


def test_chart_timing_only_never_returns_a_sample_or_writes_an_artifact(fake, monkeypatch):
    calls, replies, _ = fake
    replies.append({"chartType": "editor", "results": [
        {"schema": [{"name": "private-heading"}], "rows": [["private-value"], [0]]},
        {"rawData": {"data": {"private-series": ["raw-value"]}}},
    ]})
    monkeypatch.setattr(server.evidence, "scoped_result", lambda *_: pytest.fail("timing wrote an artifact"))
    ticks = iter([1_000_000, 25_500_000])
    monkeypatch.setattr(server.evidence, "perf_counter_ns", lambda: next(ticks), raising=False)
    result = server.call_tool("dl_chart_data", {"chart_id": "test", "revision_id": "r1",
                              "params": {"group": "private-slice"}, "timing_only": True, "max_rows": 1})
    assert not result["isError"], result
    assert result["structuredContent"] == {"ok": True, "chart_id": "test", "revision_id": "r1", "branch": None,
                                           "revision_selection": "revision_id",
                                           "evidence": "chart_request_timing", "elapsed_ms": 24.5,
                                           "visual_verified": False, "values_verified": False}
    assert "private-" not in str(result) and "raw-value" not in str(result)
    assert calls == [("getChartData", {"chartId": "test", "revId": "r1", "params": {"group": "private-slice"}})]


def test_timing_only_keeps_response_validation_and_rejects_invalid_flags(fake):
    calls, replies, _ = fake
    assert server.call_tool("dl_chart_data", {"chart_id": "test", "timing_only": "false"})["isError"]
    assert not calls
    replies.append({"chartType": "editor", "results": [{"schema": [{"name": "x"}], "rows": [[1, 2]]}]})
    error = server.call_tool("dl_chart_data", {"chart_id": "test", "timing_only": True})
    assert error["isError"] and len(calls) == 1
    assert "elapsed_ms" not in error["structuredContent"]


@pytest.mark.parametrize("kind,status,received", [
    ("gateway", 504, True), ("timeout", None, False), ("throttled", 429, True),
])
def test_failed_chart_waits_never_count_as_successful_timings(fake, monkeypatch, kind, status, received):
    from datalens_dev_mcp.api.errors import DataLensApiError

    calls = []
    ticks = iter((9_500_000, 120_019_750_000))
    monkeypatch.setattr(server.evidence, "perf_counter_ns", lambda: next(ticks))

    def failure(method, _):
        calls.append(method)
        raise DataLensApiError("private-explanation", method=method, http_status=status, response_received=received,
                               remote_code="chart_request_timeout" if kind == "timeout" else "private-code",
                               request_id="sample-429" if status == 429 else None,
                               retry_after_sec=8 if status == 429 else None,
                               provider_diagnostics={"reason": "private-source"})

    monkeypatch.setattr(server.get_runtime().api, "read", failure)
    monkeypatch.setattr(server.evidence, "scoped_result", lambda *_: pytest.fail("unexpected file"))
    reply = server.call_tool("dl_chart_data", {"chart_id": "sample", "branch": "published",
                             "timing_only": True, "params": {"country": "private-selection"}})
    info = reply["structuredContent"]
    assert reply["isError"] and info["ok"] is False and calls == ["getChartData"]
    assert info["failed_after_ms"] == 120010.25
    assert info["response_received"] is received and info.get("http_status") == status
    assert not {"elapsed_ms", "results", "statistics", "artifact", "provider_diagnostics"}.intersection(info)
    assert "private-" not in str(reply)
    if status == 429:
        assert info["code"] == "rate_limited"
        assert info["request_id"] == "sample-429" and info["retry_after_sec"] == 8
    if status == 504:
        assert info["code"] == "provider_error" and info.get("request_id") is None
    if kind == "timeout":
        assert info["code"] == "chart_request_timeout"


def test_unstarted_chart_read_never_contributes_a_duration(fake, monkeypatch):
    from datalens_dev_mcp.api.errors import DataLensApiError

    def unavailable(*_):
        raise DataLensApiError("private-check", method="getChartData", dispatch_state="not_dispatched",
                               stage="compatibility")

    monkeypatch.setattr(server.get_runtime().api, "read", unavailable)
    result = server.call_tool("dl_chart_data", {"chart_id": "test", "timing_only": True})
    assert result["isError"] and "private-check" not in str(result)
    assert not {"elapsed_ms", "failed_after_ms"}.intersection(result["structuredContent"])


@pytest.mark.parametrize("chart_type", ["ql", "wizard"])
def test_chart_samples_keep_exact_artifact(fake, chart_type):
    _, replies, _ = fake
    schema = [{"name": "number", "type": "integer"}]
    replies.append({"chartType": chart_type, "results": [{"schema": schema, "rows": [[1], [2]]}]})
    out = server.call_tool("dl_chart_data", {"chart_id": "chart", "max_rows": 1})["structuredContent"]
    assert out["ok"], out
    assert out["truncated"] and out["results"][0]["rows"] == [[1]]
    assert_private(Path(out["artifact"]["artifact_path"]))


def test_editor_result_limits_and_invalid_arguments(fake):
    calls, replies, _ = fake
    for arg in ({"branch": "saved", "revision_id": "x"}, {"params": {"num": 1}}):
        assert server.call_tool("dl_chart_data", {"chart_id": "test", **arg})["isError"]
    assert not calls
    replies.append({"chartType": "editor", "results": [{"rawData": {"data": "я" * 131072}}]})
    assert server.call_tool("dl_chart_data", {"chart_id": "test"})["isError"]


def test_screenshot_delivery_and_http_200_error(fake):
    calls, replies, _ = fake
    args = {"object_type": "dashboard", "object_id": "board00000001"}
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
    state = {"entryId": "board00000001", "hash": "sample", "data": data, "createdAt": "2026-01-01"}
    replies.extend([{"hash": "sample"}, state, {**state, "entryId": "board00000002"}])
    response = server.call_tool("dl_entry_state_create", {"entry_id": "board00000001", "data": data})
    assert response["structuredContent"]["readback_verified"]
    assert [m for m, _ in calls] == ["createEntryState", "getEntryState"]
    assert server.call_tool("dl_entry_state_get", {"entry_id": "board00000001", "state_hash": "sample"})["isError"]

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

@pytest.mark.parametrize("table", [
    {"schema": [{"name": "access_token"}, {"name": "access_token"}],
     "rows": [["", None], ["", "synthetic-private"]]},
    {"schema": [{"name": "value"}], "rows": [["https://storage.invalid/a?X-Amz-Signature=synthetic-private"]]},
    {"rawData": {"data": {"nested": [{"refreshToken": "synthetic-private"}]}}},
    {"rawData": {"data": {"series": [{"labels": ["Bearer synthetic-private"]}]}}},
    {"rawData": {"data": {"schema": [{"name": "password"}], "rows": [["synthetic-private"]]}}},
])
def test_sensitive_chart_results_never_reach_output_or_artifacts(fake, table, tmp_path):
    calls, replies, _ = fake
    replies.append({"chartType": "editor", "results": [table]})
    result = server.call_tool("dl_chart_data", {"chart_id": "chart", "max_rows": 1})
    assert result["isError"] and result["structuredContent"]["code"] == "sensitive_result"
    assert result["structuredContent"]["dispatch_state"] == "dispatched"
    assert len(calls) == 1 and "synthetic-private" not in str(result)
    assert not list(tmp_path.rglob("result.json"))


@pytest.mark.parametrize("name,value", [
    ("privateKey", "synthetic-private"),
    ("column", "https://example.invalid/path?access_token=synthetic-private"),
])
def test_dataset_rows_are_checked_by_returned_schema_and_value(fake, name, value):
    calls, replies, _ = fake
    replies.append({"schema": [{"guid": "saved", "name": name, "type": "string"}], "rows": [[value]]})
    result = server.call_tool("dl_dataset_preview", {
        "dataset_id": "dataset", "columns": ["saved"], "branch": "saved",
    })
    assert result["isError"] and result["structuredContent"]["code"] == "sensitive_result"
    assert len(calls) == 1 and "synthetic-private" not in str(result)


@pytest.mark.parametrize("raw", [
    None, {"tokens": 12, "access_token": None}, {"name": "password", "title": "empty"},
    {"schema": [{"name": "private_key"}], "rows": [[None]]},
    {"columns": [{"field": "x"}], "data": [["001"], [0], [None]]},
])
def test_raw_data_keeps_benign_metadata_and_empty_values(fake, raw):
    _, replies, _ = fake
    table = {"rawData": {"data": raw}}
    replies.append({"chartType": "editor", "results": [table]})
    result = server.call_tool("dl_chart_data", {"chart_id": "chart"})["structuredContent"]
    assert result["ok"] and result["results"] == [table]

@pytest.mark.parametrize("raw", [
    [["name", "lockToken"], ["one", "synthetic-private"]],
    {"columns": ["key", "accessToken"], "data": [["one", "synthetic-private"]]},
    {"result": {"columns": [{"name": "authorization"}], "rows": [["synthetic-private"]]}},
])
def test_editor_tabular_raw_data_has_the_same_protection(fake, raw):
    _, replies, _ = fake
    replies.append({"chartType": "editor", "results": [{"rawData": {"data": raw}}]})
    result = server.call_tool("dl_chart_data", {"chart_id": "chart"})
    assert result["isError"] and result["structuredContent"]["code"] == "sensitive_result"
    assert "synthetic-private" not in str(result)


def test_dataset_artifact_sample_is_also_byte_bounded(fake):
    _, replies, _ = fake
    replies.append({"schema": [{"guid": "saved", "name": "Value", "type": "string"}],
                    "rows": [["я" * 150000]]})
    result = server.call_tool("dl_dataset_preview", {
        "dataset_id": "dataset", "columns": ["saved"], "branch": "saved",
    })["structuredContent"]
    assert result["ok"] and result["truncated"] and result["rows"] == []
    assert result["artifact"]["bytes"] > 262144 and result["row_count"] == 1
