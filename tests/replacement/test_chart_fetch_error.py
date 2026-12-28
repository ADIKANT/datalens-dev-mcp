"""Only a known chart fetch failure can cross the HTTP 427 timing boundary."""
import json
from io import BytesIO
from urllib.error import HTTPError

import pytest

from datalens_dev_mcp.api.client import HttpJsonTransport
from datalens_dev_mcp.server import call_tool

FETCH = "ERR.CHARTS.DATA_FETCHING_ERROR"


def _reject(site, monkeypatch, status, body):
    site.runtime.api.transport = HttpJsonTransport(site.config.base_url, 5, config=site.config,
                                                   capabilities=site.runtime.capabilities)
    calls = []

    def reject(request, **kwargs):
        calls.append((request.full_url.split("/")[-1], json.loads(request.data)))
        content = body if isinstance(body, bytes) else json.dumps(body).encode()
        raise HTTPError(request.full_url, status, "private-error", {"x-request-id": "request-4",
                        "x-trace-id": "trace-8"}, BytesIO(content))

    monkeypatch.setattr("datalens_dev_mcp.api.client.request.urlopen", reject)
    monkeypatch.setattr("datalens_dev_mcp.api.evidence.scoped_result", lambda *_: pytest.fail("no artifacts"))
    return calls


@pytest.mark.parametrize("wrapped", [False, True])
def test_chart_fetch_427_retains_only_the_outer_code_and_safe_guidance(enterprise_26_10, monkeypatch, wrapped):
    body = {"code": FETCH, "message": "private-SQL", "details": {"query": "private-query",
            "exception": "date_trunc(unknown, unknown)", "cause": {"code": "ERR.DS_API.DB.DB_OPERATIONAL_ERROR"}}}
    calls = _reject(enterprise_26_10, monkeypatch, 427, {"error": body} if wrapped else body)
    params = {"start": "private-date", "end": "private-other"}
    for timing in (True, False):
        result = call_tool("dl_chart_data", {"chart_id": "example", "params": params, "timing_only": timing})
        data = result["structuredContent"]
        assert result["isError"] and not data["ok"] and data["http_status"] == 427
        assert data["code"] == "source_error" and data["provider_code"] == FETCH
        assert data["request_id"] == "request-4" and data["response_received"] is True
        assert data["method"] == "getChartData" and data["dispatch_state"] == "dispatched"
        assert "error details" in data["next_action"] and "request" in data["next_action"]
        assert data["values_verified"] is False and data["visual_verified"] is False
        assert not {"source_issue", "elapsed_ms", "artifact", "results", "rows"} & data.keys()
        assert not any(text in str(result) for text in ("private-", "date_trunc", "DB_OPERATIONAL", "LAG"))
        if timing:
            assert data["failed_after_ms"] >= 0 and data["has_params"] and not data["sql_query_count_verified"]
            assert not {"provider_diagnostics", "error"} & data.keys()
    assert calls == [("getChartData", {"chartId": "example", "params": params})] * 2


_SIZE = "Code: 62. DB::Exception: Max query size exceeded (can be increased with the `max_query_size` setting)"
_MEMORY = "Code: 241. DB::Exception: Memory limit (for query) exceeded: private-value (MEMORY_LIMIT_EXCEEDED)"


@pytest.mark.parametrize("source,issue", [
    ({"exception": _SIZE + ": Syntax error: private-SQL (SYNTAX_ERROR)"}, "query_size_limit"),
    ({"message": _MEMORY + " (version 25.8.1)"}, "memory_limit"),
    ({"exception": "Code: 62. DB::Exception: Syntax error: private-SQL (SYNTAX_ERROR)"}, None),
    ({"message": "private-SQL " + _SIZE}, None),
    ({"message": _SIZE, "exception": _MEMORY}, None),
    ({"code": "ERR.DS_API.DB.INVALID_QUERY", "exception": _SIZE}, "query_size_limit"),
    ({"code": "ERR.DS_API.DB.SOURCE_ERROR.TIMEOUT", "exception": _SIZE}, "query_timeout"),
])
def test_chart_limits_require_specific_source_evidence(enterprise_26_10, monkeypatch, source, issue):
    body = {"code": FETCH, "details": {"sources": [source]}, "message": "private-error"}
    calls = _reject(enterprise_26_10, monkeypatch, 427, body)
    for timing in (False, True):
        reply = call_tool("dl_chart_data", {"chart_id": "example", "timing_only": timing})
        data = reply["structuredContent"]
        assert data.get("source_issue") == issue and data["code"] == "source_error"
        assert data["provider_code"] == FETCH and not data["values_verified"]
        if issue == "query_size_limit":
            assert "max_query_size" in data["next_action"]
        elif issue is None:
            assert "error details" in data["next_action"] and "ExceptionBeforeStart" in data["next_action"]
        assert not any(text in str(reply) for text in ("private-", "DB::Exception", "SYNTAX_ERROR"))
    assert len(calls) == 2


def test_fetch_427_keeps_a_confirmed_nested_issue_distinct_from_a_generic_failure(enterprise_26_10, monkeypatch):
    body = {"code": FETCH, "details": {"sources": [{"status": 403, "message": "private-message"}]}}
    calls = _reject(enterprise_26_10, monkeypatch, 427, body)
    data = enterprise_26_10.invoke("chart_data", chart_id="chart", timing_only=True)
    assert data["provider_code"] == FETCH and data["code"] == "source_error"
    assert data["source_issue"] == "permission" and "source" in data["next_action"]
    assert "private-" not in str(data) and "provider_diagnostics" not in data
    assert calls == [("getChartData", {"chartId": "chart"})]


@pytest.mark.parametrize("status,body", [
    (427, {"code": FETCH + "_EXTRA", "message": "private-message"}),
    (427, {"details": {"code": FETCH}, "message": "private-message"}),
    (427, {"code": FETCH, "results": [{"rows": [["private-row"]]}]}),
    (427, {"code": FETCH, "message": "private-" + "x" * 65536}),
    (427, b'{"code": "ERR.CHARTS.DATA_FETCHING_ERROR", "private-invalid"'),
    (427, {"code": ["private-code"]}),
    (427, {"code": "CHART_RAW_DATA_REQUIRED"}),
    (422, {"code": FETCH}),
    (403, {"code": FETCH}),
])
def test_other_rejections_never_get_fetch_guidance(enterprise_26_10, monkeypatch, status, body):
    calls = _reject(enterprise_26_10, monkeypatch, status, body)
    result = call_tool("dl_chart_data", {"chart_id": "example", "timing_only": True})
    data = result["structuredContent"]
    assert not data["ok"] and data["http_status"] == status and not data.get("provider_code")
    assert FETCH not in str(result) and "private-" not in str(result) and "error details" not in data["next_action"]
    assert data["code"] != "chart_data_unsupported"
    assert calls == [("getChartData", {"chartId": "example"})]


@pytest.mark.parametrize("method", ["getDatasetData", "validateDataset", "getWorkbook"])
def test_http_427_is_read_only_for_chart_data(monkeypatch, method):
    from datalens_dev_mcp.api.errors import DataLensApiError, error_response

    class Unreadable(BytesIO):
        def read(self, *_):
            pytest.fail("An unrelated HTTP 427 body must stay unread")

    def reject(request, **kwargs):
        raise HTTPError(request.full_url, 427, "private-message", {}, Unreadable())

    monkeypatch.setattr("datalens_dev_mcp.api.client.request.urlopen", reject)
    with pytest.raises(DataLensApiError) as err:
        HttpJsonTransport("https://example.invalid").call(method, {}, {})
    result = error_response(err.value)
    assert result["http_status"] == 427 and not result.get("provider_code") and "private-" not in str(result)


def test_cloud_recognizes_the_exact_fetch_response_without_enterprise_timing_fields(installation, monkeypatch):
    site = installation("yacloud")
    calls = _reject(site, monkeypatch, 427, {"code": FETCH, "message": "Data source refused connection"})
    data = site.invoke("chart_data", chart_id="chart", timing_only=True)
    assert data["code"] == "source_error" and data["provider_code"] == FETCH
    assert "source_issue" not in data and "has_params" not in data and "sql_query_count_verified" not in data
    assert data["failed_after_ms"] >= 0 and calls == [("getChartData", {"chartId": "chart"})]


@pytest.mark.parametrize("reason,issue", [
    ("Code: 497. DB::Exception: private-user requires SELECT (ACCESS_DENIED) (version 25.8)", "permission"),
    ("Code: 497. DB::Exception: private-user requires SELECT", None),
    ("private-message (ACCESS_DENIED)", None),
])
def test_nested_clickhouse_permission_requires_source_evidence(enterprise_26_10, monkeypatch, reason, issue):
    body = {"code": FETCH, "details": {"sources": [{"exception": reason}]}}
    calls = _reject(enterprise_26_10, monkeypatch, 427, body)
    result = enterprise_26_10.invoke("chart_data", chart_id="chart", timing_only=True)
    assert result["provider_code"] == FETCH and result.get("source_issue") == issue
    assert len(calls) == 1 and "private-" not in str(result)
