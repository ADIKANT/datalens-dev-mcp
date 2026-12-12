"""Safety and state tests for SQL result materialization and alert creation."""

import json

import pytest
from test_access_bindings import submit
from test_sql_editor import GOOD, RAW, SAVED, execute, prepare, starts
from test_subscriptions import CREATE, FLAGS, delivery

from datalens_dev_mcp.api.schemas import example
from datalens_dev_mcp.operation_store import OperationStore


@pytest.mark.parametrize("column,value", [("private_key", "private-sentinel"), ("field", "Bearer private-sentinel")])
def test_sensitive_rows_never_go_to_mcp_or_artifacts(installation, monkeypatch, column, value):
    site = installation()
    prepare(site)
    site.routes["runRawSqlQuery"]["results"] = [{**GOOD, "columns": [{"name": column}], "rows": [[value], [value]]}]
    artifacts = []
    monkeypatch.setattr("datalens_dev_mcp.objects.sql_execution.scoped_result", lambda *a: artifacts.append(a))
    result = execute(site, RAW, max_rows=1)
    assert not result["ok"] and result["status"] == "inconclusive" and not artifacts
    assert "private-sentinel" not in json.dumps([result, OperationStore().get("first")])
    assert len(starts(site)) == 1


def test_sql_alert_authority_is_bound_to_a_verified_source(installation):
    site = installation()
    records = delivery(site)
    cn = example(site.registry.schemas["trino1"], site.registry.schemas)
    cn.update(type="trino", id="connection", workbook_id="book", raw_sql_level="off")
    site.routes.update(
        getConnection=cn,
        getEntriesPermissions={
            "connection": {"permissions": {"read": True, "edit": False, "admin": False, "execute": True}}
        },
    )
    alert = {**CREATE, "trigger": {"type": "sql", "entryId": "connection", "options": {"query": "SELECT TRUE"}}}
    assert not site.invoke("subscription_preview", **alert)["ok"]
    cn.update(raw_sql_level="dashsql")
    plan = site.invoke("subscription_preview", **alert)
    assert plan["ok"] and plan["alert_connection"]["connection_id"] == "connection"
    cn.update(host="changed.invalid")
    assert not submit(site, plan, "subscription_apply", **FLAGS, allow_sql_alert=True)["ok"]
    assert not records and not starts(site)


def test_dialect_specific_state_and_alert_bounds(installation):
    site = installation()
    prepare(site)
    raw = {**RAW, "query": "SELECT 1 AS value"}
    response = site.invoke("sql_preview", **raw)
    assert response["permission_verified"] and response["environment"] == "unknown"
    assert not site.invoke("sql_preview", **{**RAW, "query": "SELECT 1; UPDATE metrics SET x = 1 WHERE id = 2"})["ok"]
    assert not site.invoke("sql_query", sql_query_id="query", revision_id="old")["ok"]
    assert not site.invoke("sql_preview", **{**SAVED, "expected_revision": "old"})["ok"]
    assert not starts(site)


def test_null_or_invalid_ack_and_parameter_correlation(installation):
    site = installation()
    prepare(site)
    site.routes["runRawSqlQuery"] = {**site.sample("runRawSqlQuery"), "connectionId": "other"}
    assert execute(site, RAW)["code"] == "write_outcome_unknown"
    assert len(starts(site)) == 1


def test_marked_admission_cannot_be_crossed_with_another_preview(installation):
    site = installation()
    prepare(site)
    plan = site.invoke("sql_preview", **SAVED)
    other = installation("enterprise")
    assert submit(other, plan, "sql_run")["code"] == "scope_mismatch"
    assert not other.calls


def test_all_statements_checked_before_materializing_any_artifact(installation, monkeypatch):
    site = installation()
    prepare(site)
    text = "SELECT 1 AS value; SELECT 2 AS value"
    site.routes["runRawSqlQuery"].update(
        query=text,
        results=[
            {**GOOD, "rows": [[1], [2]]},
            {**GOOD, "columns": [{"name": "client_secret"}], "rows": [["synthetic-sensitive"]]},
        ],
        statementPositions=[[0, 17], [19, len(text)]],
    )
    writes = []
    monkeypatch.setattr("datalens_dev_mcp.objects.sql_execution.scoped_result", lambda *a: writes.append(True))
    result = execute(site, {**RAW, "query": text}, max_rows=1, allow_multiple=True)
    assert not result["ok"] and result["status"] == "inconclusive"
    assert not writes and "synthetic-sensitive" not in json.dumps(result)
    assert len(starts(site)) == 1


def test_overlapping_statement_positions_fail_closed(installation):
    site = installation()
    prepare(site)
    text = "SELECT 1 AS value; SELECT 2 AS value"
    site.routes["runRawSqlQuery"].update(
        query=text,
        results=[GOOD, GOOD],
        statementPositions=[[0, 17], [3, len(text)]],
    )
    result = execute(site, {**RAW, "query": text}, allow_multiple=True)
    assert not result["ok"] and result["status"] == "inconclusive"
    assert not result.get("results") and len(starts(site)) == 1
