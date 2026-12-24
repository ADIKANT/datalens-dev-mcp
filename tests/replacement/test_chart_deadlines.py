"""Separate chart transport and worker deadlines from remote HTTP responses."""
from threading import Event, Thread
from urllib.error import URLError

import pytest
from test_l02_api_sdk import SequenceTransport, _config

from datalens_dev_mcp import server
from datalens_dev_mcp.api.budget import check_dispatch
from datalens_dev_mcp.api.client import DataLensApiClient
from datalens_dev_mcp.api.errors import DataLensApiError, error_response


@pytest.mark.parametrize("error", [TimeoutError("private"), URLError(TimeoutError("private"))])
def test_chart_timeout_has_no_gateway_status_or_duplicate_execution(error):
    transport = SequenceTransport([error, {"chartType": "wizard", "results": []}])
    with pytest.raises(DataLensApiError) as caught:
        DataLensApiClient(_config(), transport=transport).read("getChartData", {"chartId": "example"})
    assert len(transport.calls) == 1
    response = error_response(caught.value)
    assert response["code"] == "chart_request_timeout"
    assert "http_status" not in response and "private" not in str(response)
    assert response["response_received"] is False
    assert "DATALENS_REQUEST_TIMEOUT_SEC" in response["next_action"]


def test_chart_read_budget_is_distinct_from_a_remote_gateway(monkeypatch):
    sent, release, cancel = Event(), Event(), Event()
    answers = []

    def read(**kwargs):
        check_dispatch(readonly=True)
        assert release.wait(3)
        return {"ok": True}

    def emit(reply):
        answers.append(reply["result"]["structuredContent"])
        sent.set()

    monkeypatch.setenv("DATALENS_READ_BUDGET_SEC", "0.4")
    monkeypatch.setitem(server.TOOLS, "dl_chart_data", read)
    request = {"id": 23, "method": "tools/call", "params": {
        "name": "dl_chart_data", "arguments": {"chart_id": "synthetic"},
    }}
    worker = Thread(target=server._run_domain_request, args=(request, cancel, emit))
    worker.start()
    try:
        assert sent.wait(2)
        assert answers[0]["code"] == "read_budget_exhausted"
        assert "http_status" not in answers[0] and answers[0]["worker_active"]
        assert "DATALENS_READ_BUDGET_SEC" in answers[0]["next_action"]
        assert "getChartData" == answers[0]["method"]
    finally:
        release.set()
        worker.join(3)
    assert len(answers) == 1
