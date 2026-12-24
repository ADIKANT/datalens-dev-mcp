"""Time, size, acknowledgment and access boundaries for direct SQL."""

import io
import json
from contextlib import redirect_stderr
from types import SimpleNamespace

import pytest
from private_files import assert_private
from test_access_bindings import submit
from test_sql_editor import FAIL, GOOD, RAW, SAVED, execute, phase, prepare, starts

from datalens_dev_mcp.api.budget import RequestBudget, current_budget, operation_budget
from datalens_dev_mcp.api.client import HttpJsonTransport
from datalens_dev_mcp.api.errors import DataLensApiError, InputContractError
from datalens_dev_mcp.operation_store import OperationStore


def test_timeout_belongs_only_to_synchronous_sql_calls(installation, monkeypatch):
    site = installation(sql_timeout_sec=240, request_timeout_sec=10)
    prepare(site)
    transport = HttpJsonTransport(site.config.base_url, timeout_sec=10, config=site.config)
    limits = {}

    def receive(req, timeout):
        method = req.full_url.rsplit("/", 1)[1]
        limits[method] = timeout
        return io.BytesIO(json.dumps(site.routes[method]).encode())

    monkeypatch.setattr("datalens_dev_mcp.api.client.request.urlopen", receive)
    for name in ("runSqlQuery", "runRawSqlQuery", "runAsyncRawSqlQuery", "getAsyncSqlQueryStatus"):
        transport.call(name, site.sample(name, response=False), {})
    assert 235 < limits["runSqlQuery"] <= 240 and 235 < limits["runRawSqlQuery"] <= 240, limits
    assert limits["runAsyncRawSqlQuery"] <= 10 and limits["getAsyncSqlQueryStatus"] <= 10
    with pytest.raises(InputContractError):
        RequestBudget(181)
    # Repeated clock ticks can round an absolute deadline up across a power of two.
    with monkeypatch.context() as clock:
        clock.setattr("datalens_dev_mcp.api.budget.time", SimpleNamespace(monotonic=lambda: 249.2345))
        with operation_budget(15):
            transport.call("runRawSqlQuery", {}, {})
    assert 0 < limits["runRawSqlQuery"] <= 15
    saved = site.routes["runRawSqlQuery"]
    observed = []
    site.routes["runRawSqlQuery"] = lambda _: (observed.append(current_budget.get().seconds), saved)[1]
    assert execute(site, RAW)["ok"]
    assert observed == [240]


def test_nested_read_keeps_response_reserve_and_elapsed_time(monkeypatch):
    now = 249.2345
    monkeypatch.setattr("datalens_dev_mcp.api.budget.time", SimpleNamespace(monotonic=lambda: now))
    parent = RequestBudget(15.25, response_reserve_sec=0.25)
    child = RequestBudget(30, parent=parent, readonly=True)
    assert child.dispatch(readonly=True) == 15
    now += 0.5
    assert child.dispatch(readonly=True) == 14.5
    parent.deadline = now
    with pytest.raises(DataLensApiError) as expired:
        child.dispatch(readonly=True)
    assert expired.value.remote_code == "operation_budget_exhausted"
    assert child.calls == parent.calls == 2


@pytest.mark.parametrize("target", ["async", "sync"])
def test_first_failed_statement_is_visible_without_diagnostic_text(installation, target):
    site = installation()
    prepare(site)
    if target == "sync":
        site.routes["runSqlQuery"].update(status="error", results=[FAIL])
        result = execute(site, SAVED)
    else:
        execute(site)
        site.routes["getAsyncSqlQueryStatus"] = phase("error", ready=0, failed=0)
        result = site.invoke("sql_status", operation_id="first")
    assert result["status"] == "error" and result["failed_statement_index"] == 0 and not result["ok"], result
    assert result["error_code"] == "BAD_QUERY" and "hidden-sql" not in json.dumps(result)


@pytest.mark.parametrize("status", [401, 403, 429, 502])
def test_no_refresh_or_retry_on_sql_dispatch(installation, status):
    site = installation()
    prepare(site)
    site.routes["runSqlQuery"] = DataLensApiError(
        "not logged", method="runSqlQuery", response_received=True, http_status=status, dispatch_state="dispatched"
    )
    reply = execute(site, SAVED)
    assert len(starts(site)) == 1 and not reply["ok"] and "not logged" not in json.dumps(reply)
    assert (reply["code"] == "write_outcome_unknown") == (status == 502)


def test_async_statement_limit_and_malformed_result(installation):
    site = installation()
    prepare(site)
    execute(site)

    def page(**kwargs):
        return site.invoke("sql_result", statement_index=0, operation_id="first", **kwargs)

    first = len(site.calls)
    assert not page(offset=100000)["ok"] and len(site.calls) == first
    site.routes["getAsyncSqlQueryResult"] = {**GOOD, "rows": [[1, 2]]}
    assert not page()["ok"]
    site.routes["getAsyncSqlQueryResult"] = {**GOOD, "hasMoreRows": True, "rows": []}
    assert not page()["ok"]
    site.routes["getAsyncSqlQueryResult"] = {**GOOD, "hasMoreRows": True}
    limit = page(offset=99999, limit=10000)
    assert limit["provider_limit_reached"] and not limit["complete"] and not limit["next_offset"]
    assert site.calls[-1][1]["limit"] == 1
    site.routes["getAsyncSqlQueryStatus"] = {**phase(), "executedQueryId": "other"}
    assert not page()["ok"]
    assert not site.invoke("sql_status", operation_id="first")["ok"]


def test_no_automatic_repeat_if_cancel_ack_is_lost(installation):
    site = installation()
    prepare(site)
    execute(site)
    site.routes["getAsyncSqlQueryStatus"] = phase("running", ready=0)
    site.routes["cancelAsyncSqlQuery"] = TimeoutError()
    first = site.invoke("sql_cancel", start_operation_id="first", operation_id="stop")
    assert first["code"] == "write_outcome_unknown", first
    assert not site.invoke("sql_cancel", start_operation_id="first", operation_id="other")["ok"]
    site.routes["getAsyncSqlQueryStatus"] = phase("cancelled", ready=0)
    verdict = site.invoke("operation_reconcile", operation_id="stop")
    assert verdict["cancellation_verified"] and verdict["status"] == "cancelled", verdict
    assert sum(m == "cancelAsyncSqlQuery" for m, b in site.calls) == 1


def test_provider_limits_large_pages_and_private_results(installation, tmp_path):
    from pathlib import Path

    site = installation()
    prepare(site)
    site.routes["runRawSqlQuery"]["results"] = [{**GOOD, "hasMoreRows": True, "rows": [[i] for i in range(55)]}]
    result = execute(site, RAW, max_rows=4)
    assert result["ok"] and not result["complete"]
    page = result["results"][0]
    assert len(page["rows"]) == 4 and page["preview_only"] and not page["complete"]
    path = Path(page["artifact"]["artifact_path"])
    try:
        assert_private(path)
        assert len(json.loads(path.read_text())) == 55
        receipt = OperationStore().get("first")
        assert "artifact_path" not in json.dumps(receipt) and "SELECT" not in json.dumps(receipt)
    finally:
        path.unlink()


def test_parameters_and_source_changes_rechecked(installation):
    site = installation()
    source, conn = prepare(site)
    source["entry"]["annotation"] = None
    assert site.invoke("sql_query", sql_query_id="query")["description"] is None
    source["entry"]["data"]["params"] = [{"name": "day", "type": "date-interval"}]
    for params in ({}, {"day": {"from": "bad"}}, {"day": True}, {"unknown": 0}):
        assert not site.invoke("sql_preview", **SAVED, params=params)["ok"]
    plan = site.invoke("sql_preview", **SAVED, params={"day": {"from": "2026-01-01", "to": "2026-01-02"}})
    assert plan["ok"], plan
    conn["host"] = "changed.invalid"
    assert not submit(site, plan, "sql_run")["ok"]
    assert not starts(site)


def test_untrusted_statements_are_not_echoed_in_diagnostics(installation, caplog):
    site = installation()
    prepare(site)
    output = io.StringIO()
    with redirect_stderr(output):
        for query in (
            "CALL unknown_function('private-sentinel')",
            "SELECT ('private-sentinel'",
            "SELECT 'private-sentinel' AS password; SET an_option=1",
        ):
            denied = site.invoke("sql_preview", **{**RAW, "query": query})
            assert not denied["ok"] and "private-sentinel" not in json.dumps(denied), denied
    assert "private-sentinel" not in output.getvalue() and "private-sentinel" not in caplog.text


def test_invalid_saved_parameter_type_and_inflight_definition_drift(installation):
    site = installation()
    val, _ = prepare(site)
    val["entry"]["data"]["params"] = [{"name": "value", "type": "number"}]
    assert not site.invoke("sql_preview", **SAVED, params={"value": True})["ok"]
    val["entry"]["data"]["params"] = []
    plan = site.invoke("sql_preview", **SAVED)
    i = 0

    def moved(_):
        nonlocal i
        i += 1
        if i == 2:
            val["entry"]["data"]["query"] = "SELECT 2 AS value"
        return val

    site.routes["getSqlQuery"] = moved
    assert not submit(site, plan, "sql_run")["ok"] and not starts(site)
