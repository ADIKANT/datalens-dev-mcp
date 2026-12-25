"""SQL Editor API simulations. The fixture has no database connection."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from test_access_bindings import rights, submit

from datalens_dev_mcp.api.errors import DataLensApiError
from datalens_dev_mcp.api.schemas import example
from datalens_dev_mcp.operation_store import OperationStore

RAW = {"action": "raw", "connection_id": "db", "query": "SELECT 1 AS value", "mode": "sync"}
SAVED = {"action": "saved", "sql_query_id": "query", "mode": "sync"}
ASYNC = {**RAW, "mode": "async"}
CREATE = {
    "action": "create",
    "name": "Example",
    "workbook_id": "book",
    "connection_id": "db",
    "query": "SELECT 1 AS value",
}
REFERENCE = {"workbook_id": "book", "sql_query_id": "query", "expected_revision": "v1"}
PERMISSION = {"execute": True, "edit": True, "admin": True, "read": True}
GOOD = {"status": "success", "columns": [{"name": "value"}], "rows": [[1]], "hasMoreRows": False}
FAIL = {"status": "error", "code": "BAD_QUERY", "message": "hidden-sql", "databaseMessage": "do-not-log"}


def phase(state="success", total=1, ready=None, failed=None, expired=False):
    at = datetime.now(UTC) + timedelta(days=-1 if expired else 1)
    return {
        "executedQueryId": "execution",
        "status": state,
        "error": None if failed is None else {k: v for k, v in FAIL.items() if k != "status"},
        "statementCount": total,
        "readyStatementCount": total if ready is None else ready,
        "failedStatementIndex": failed,
        "expiresAt": at.isoformat(),
    }


def prepare(site, kind="trino", level="dashsql", saved=True):
    data = site.sample("getSqlQuery")["entry"]
    data.update(
        entryId="query",
        workbookId="book",
        collectionId=None,
        key="Example",
        revId="v1",
        savedId="v1",
        publishedId=None,
        data={"connectionId": "db", "query": RAW["query"], "statementPositions": [[0, 17]]},
    )
    query = {"entry": data, "permissions": PERMISSION.copy()}
    entries = site.sample("getWorkbookEntries")["entries"][0]
    entries.update(workbookId="book", isLocked=False, mirrored=False)
    db = {**entries, "entryId": "db", "type": kind, "scope": "connection", "key": "Example DB"}
    sql = {**entries, "entryId": "query", "scope": "sql_query", "key": "Example", "savedId": "v1", "revId": "v1"}
    rows = [db, sql] if saved else [db]
    cn = example(site.registry.schemas[kind + "1"], site.registry.schemas)
    cn.update(id="db", type=kind, raw_sql_level=level)
    if site.config.installation == "yacloud":
        cn.update(workbook_id="book", options={"allow_dashsql_usage": True})
    rights(site, workbooks={"book": {"update": True, "limitedView": False, "view": True}})

    def store(body):
        if "sqlQueryId" in body:
            assert rows[-1]["entryId"] == body["sqlQueryId"]
            rows[-1].update(savedId="v2", revId="v2")
            data.update(revId="v2", savedId="v2")
        else:
            rows.append(sql)
        data["data"].update({k: body[k] for k in ["connectionId", "query", "params"] if k in body})
        if "description" in body:
            data["annotation"]["description"] = body["description"]
        return {"entry": data}

    def delete(body):
        assert rows.pop()["entryId"] == body["sqlQueryId"]
        return {}

    sync = {
        **site.sample("runSqlQuery"),
        "id": "executed",
        "connectionId": "db",
        "query": RAW["query"],
        "results": [GOOD.copy()],
    }
    site.routes.update(
        getSqlQuery=query,
        createSqlQuery=store,
        updateSqlQuery=store,
        deleteSqlQuery=delete,
        getEntriesPermissions={"db": {"permissions": PERMISSION.copy()}},
        getEntriesRelations={"relations": []},
        getWorkbookEntries={"entries": rows},
        getConnection=cn,
        runSqlQuery=sync,
        runRawSqlQuery=sync,
        runAsyncSqlQuery={"executedQueryId": "execution", "connectionId": "db", "status": "pending"},
        runAsyncRawSqlQuery={"executedQueryId": "execution", "status": "running"},
        getAsyncSqlQueryStatus=phase(),
        getAsyncSqlQueryResult=GOOD.copy(),
        cancelAsyncSqlQuery=phase("running", ready=0),
    )
    return query, cn


def execute(site, values=ASYNC, operation_id="first", **options):
    plan = site.invoke("sql_preview", **values)
    assert plan["ok"], plan
    return submit(site, plan, "sql_run", operation_id=operation_id, **options)


def starts(site):
    return [(method, body) for method, body in site.calls if method.startswith("run")]


def test_cloud_saved_definition_requires_its_own_delegated_workbook_and_rechecks_grant(installation):
    site = installation()
    _, cn = prepare(site, saved=False)
    cn.update(workbook_id=None, collection_id="parent")
    site.routes["getWorkbookEntries"]["entries"].clear()
    binding = {"entity": "workbook", "workbookId": "book", "collectionId": "parent",
               "collectionTitle": "Folder", "title": "Destination", "isDelegated": False}
    site.routes["getSharedEntryBindings"] = {"items": []}
    grant = {"sourceId": "db", "targetId": "book", "isDelegated": False}
    site.routes["getSharedEntryDelegation"] = grant
    assert not site.invoke("sql_query_preview", **CREATE)["ok"]
    site.routes["getSharedEntryBindings"]["items"].append(binding)
    assert not site.invoke("sql_query_preview", **CREATE)["ok"]
    binding["isDelegated"] = True
    assert not site.invoke("sql_query_preview", **CREATE)["ok"]
    grant["isDelegated"] = True
    plan = site.invoke("sql_query_preview", **CREATE)
    assert plan["ok"] and plan["connection"]["placement"] == "delegated_workbook", plan
    grant["isDelegated"] = binding["isDelegated"] = False
    assert not submit(site, plan, "sql_query_apply")["ok"]
    assert not any(m.startswith(("create", "update", "run")) for m, _ in site.calls)
    grant["isDelegated"] = binding["isDelegated"] = True
    assert submit(site, plan, "sql_query_apply")["readback_verified"]
    assert not starts(site)


def test_sql_dialect_parser_does_not_authorize_unlisted_platform_connectors(installation):
    site = installation()
    prepare(site, "mssql", saved=False)
    assert not site.invoke("sql_query_preview", **CREATE)["ok"]
    assert not site.invoke("sql_preview", **RAW)["ok"]
    assert not starts(site)


def test_all_sql_editor_parameter_types_preserve_defaults_and_names(installation):
    site = installation()
    prepare(site, saved=False)
    start, end = "2026-04-01", "2026-04-02"
    values = {"string": "Весна", "number": 0, "boolean": False, "date": start,
              "datetime": start + "T11:00:00", "date-interval": {"from": start, "to": end},
              "datetime-interval": {"from": start + "T11:00:00", "to": end + "T11:00:00"}}
    params = [{"type": kind, "name": kind.replace("-", "_"), "defaultValue": val} for kind, val in values.items()]
    query = "SELECT " + ", ".join("{{" + p["name"] + "}}" for p in params[:5])
    plan = site.invoke("sql_query_preview", **{**CREATE, "query": query, "parameters": params})
    assert plan["ok"] and not plan["executed"], plan
    assert submit(site, plan, "sql_query_apply")["readback_verified"]
    assert site.invoke("sql_query", sql_query_id="query")["parameters"] == params
    assert site.invoke("sql_preview", **SAVED)["ok"]
    assert not site.invoke("sql_preview", **SAVED, params={"datetime_interval": {"from": start}})["ok"]
    assert not starts(site)


@pytest.mark.parametrize("edition", ["enterprise", "yacloud"])
def test_saved_query_lifecycle_never_runs_sql(installation, edition):
    site = installation(edition)
    query, _ = prepare(site, saved=False)
    create = {
        **CREATE,
        "description": "Description",
        "parameters": [{"name": "day", "type": "date", "defaultValue": "2026-01-01"}],
    }
    plan = site.invoke("sql_query_preview", **create)
    assert plan["ok"], plan
    receipt = submit(site, plan, "sql_query_apply")
    assert receipt["readback_verified"] and receipt["sql_query_id"] == "query", receipt
    result = site.invoke("sql_query", sql_query_id="query", revision_id="v1")
    assert result["query"] == CREATE["query"] and result["revision_id"] == "v1"
    assert not site.invoke("sql_query_preview", **create)["ok"]
    query["entry"]["data"]["future"] = {"a": 1}
    bad = {**REFERENCE, "action": "update", "expected_revision": "stale", "query": "SELECT 2"}
    assert not site.invoke("sql_query_preview", **bad)["ok"]
    edit = site.invoke("sql_query_preview", **{**bad, "expected_revision": "v1"})
    assert edit["ok"], edit
    saved = submit(site, edit, "sql_query_apply")
    assert saved["readback_verified"] and query["entry"]["data"]["query"] == "SELECT 2", saved
    assert query["entry"]["annotation"] == {"description": "Description"}
    sent = next(body for name, body in site.calls if name == "updateSqlQuery")
    assert sent["params"] == create["parameters"] and sent["description"] == "Description"
    assert query["entry"]["data"]["future"] == {"a": 1}
    remove = {"action": "delete", **REFERENCE, "expected_revision": "v2"}
    link = site.sample("getEntriesRelations")["relations"][0]
    site.routes["getEntriesRelations"] = {"relations": [link]}
    assert not site.invoke("sql_query_preview", **remove)["ok"]
    site.routes["getEntriesRelations"] = {"relations": []}
    delete = site.invoke("sql_query_preview", **remove)
    assert not submit(site, delete, "sql_query_apply")["ok"]
    assert submit(site, delete, "sql_query_apply", confirmed_delete="query")["readback_verified"]
    assert not starts(site)


@pytest.mark.parametrize("edition,values", [("yacloud", RAW), ("yacloud", SAVED), ("enterprise", SAVED)])
def test_sync_statements_and_empty_rows(installation, edition, values):
    site = installation(edition)
    prepare(site)
    method = "runSqlQuery" if values == SAVED else "runRawSqlQuery"
    site.routes[method]["results"] = [{**GOOD, "columns": [], "rows": [], "affectedRows": 0}]
    result = execute(site, values)
    assert result["ok"] and result["status"] == "success" and result["results"][0]["affected_rows"] == 0, result
    assert result["results"][0]["rows"] == [] and result["results"][0]["complete"]
    expected = {"sqlQueryId": "query"} if values == SAVED else {"connectionId": "db", "query": values["query"]}
    assert starts(site) == [(method, expected)]
    receipt = execute(site, values)
    assert receipt["reused_receipt"] and len(starts(site)) == 1
    assert "SELECT" not in json.dumps(receipt) and "results" not in receipt


@pytest.mark.parametrize("saved", [False, True])
def test_start_continue_across_runtime_and_get_bounded_pages(installation, saved):
    site = installation()
    query, _ = prepare(site)
    query["entry"]["data"]["params"] = [{"name": "value", "type": "number"}]
    supplied = {"value": 1} if saved else {"value": {"type": "number", "value": 1}}
    values = {**(SAVED if saved else RAW), "mode": "async", "params": supplied}
    result = execute(site, values)
    assert (
        result["status"] in {"pending", "running"}
        and result["connection_id"] == "db"
        and result["executed_query_id"] == "execution"
    ), result
    assert (
        starts(site) == [("runAsyncSqlQuery", {"sqlQueryId": "query", "params": supplied})]
        if saved
        else starts(site)
        == [("runAsyncRawSqlQuery", {"connectionId": "db", "query": RAW["query"], "params": supplied})]
    )
    operation = {"operation_id": "first"}
    pair = {"connection_id": "db", "executed_query_id": "execution"}
    reset = installation()
    prepare(reset)
    assert not reset.invoke("sql_status", **operation, **{**pair, "connection_id": "other"})["ok"]
    assert not reset.calls
    status = reset.invoke("sql_status", **operation, **pair)
    assert status["status"] == "success" and status["ready_statement_count"] == 1, status
    assert reset.invoke("operation_reconcile", **operation)["readback_verified"]
    reset.routes["getAsyncSqlQueryResult"] = {**GOOD, "hasMoreRows": True}
    beginning = reset.invoke("sql_result", **operation, statement_index=0, offset=0, limit=1)
    assert beginning["rows"] == [[1]] and beginning["next_offset"] == 1 and not beginning["complete"], beginning
    reset.routes["getAsyncSqlQueryResult"] = {**GOOD, "rows": [[2]], "affectedRows": 3}
    end = reset.invoke("sql_result", **operation, **pair, statement_index=0, offset=1, limit=1)
    assert end["complete"] and end["affected_rows"] == 3, end
    assert reset.calls[-1] == (
        "getAsyncSqlQueryResult",
        {"connectionId": "db", "executedQueryId": "execution", "offset": 1, "statementIndex": 0, "limit": 1},
    )
    for params in [{"offset": -1}, {"statement_index": -1}, {"statement_index": 1}, {"limit": 0}, {"limit": 10001}]:
        assert not reset.invoke("sql_result", **operation, **{"statement_index": 0, **params})["ok"]
    reset.routes["getAsyncSqlQueryStatus"] = phase(expired=True)
    expired = reset.invoke("sql_result", **operation, statement_index=0)
    assert expired["code"] == "sql_result_expired" and not expired["ok"], expired
    assert not starts(reset)
    other = installation("enterprise")
    for tool_name, extra in [
        ("sql_status", operation),
        ("sql_result", {**operation, "statement_index": 0}),
        ("sql_cancel", {"start_operation_id": "first"}),
        ("operation_reconcile", operation),
    ]:
        assert other.invoke(tool_name, **extra)["code"] == "scope_mismatch"
    assert not other.calls


def test_partial_results_and_no_diagnostic_payloads(installation):
    site = installation()
    prepare(site)
    text = "SELECT 1 AS value; SELECT 2 AS value"
    state = site.routes["runRawSqlQuery"]
    state.update(
        status="partial_success", query=text, results=[GOOD, FAIL], statementPositions=[[0, 17], [19, len(text)]]
    )
    result = execute(site, {**RAW, "query": text}, allow_multiple=True)
    assert not result["ok"] and result["status"] == "partial_success" and result["failed_statement_index"] == 1, result
    assert result["results"][0]["rows"] == [[1]] and result["results"][1]["code"] == "BAD_QUERY"
    execute(site, {**ASYNC, "query": text}, operation_id="next", allow_multiple=True)
    site.routes["getAsyncSqlQueryStatus"] = phase("partial_success", 2, ready=1, failed=1)
    status = site.invoke("sql_status", operation_id="next")
    assert status["failed_statement_index"] == 1 and status["status"] == "partial_success"
    assert site.invoke("sql_result", operation_id="next", statement_index=0)["rows"] == [[1]]
    bad = site.invoke("sql_result", operation_id="next", statement_index=1)
    assert not bad["ok"] and bad["error_code"] == "BAD_QUERY"
    for item in [result, status, bad, *[json.loads(p.read_text()) for p in OperationStore().root.glob("*.json")]]:
        assert (
            "hidden-sql" not in json.dumps(item)
            and "do-not-log" not in json.dumps(item)
            and text not in json.dumps(item)
        )


def test_cancel_wait_is_bounded_and_must_be_verified(installation):
    site = installation()
    prepare(site)
    execute(site)
    site.routes["getAsyncSqlQueryStatus"] = phase("running", ready=0)
    current = site.invoke("sql_status", operation_id="first", wait_seconds=0.005)
    assert current["status"] == "running" and current["executed_query_id"] == "execution"
    assert len([m for m, b in site.calls if m == "getAsyncSqlQueryStatus"]) <= 2
    requested = site.invoke("sql_cancel", start_operation_id="first", operation_id="stop")
    assert not requested["cancellation_verified"] and requested["status"] == "running", requested
    assert [m for m, b in site.calls][-2:] == ["cancelAsyncSqlQuery", "getAsyncSqlQueryStatus"]
    site.routes["getAsyncSqlQueryStatus"] = phase("cancelled", ready=0)
    checked = site.invoke("operation_reconcile", operation_id="stop")
    assert checked["cancellation_verified"] and checked["status"] == "cancelled", checked
    assert site.invoke("sql_cancel", start_operation_id="first")["already_terminal"]
    assert sum(m == "cancelAsyncSqlQuery" for m, b in site.calls) == 1
    assert len(starts(site)) == 1


@pytest.mark.parametrize(
    "values,wire",
    [
        (RAW, "runRawSqlQuery"),
        (SAVED, "runSqlQuery"),
        (ASYNC, "runAsyncRawSqlQuery"),
        ({**SAVED, "mode": "async"}, "runAsyncSqlQuery"),
    ],
)
def test_lost_sql_start_is_not_replayed_or_downgraded(installation, values, wire):
    site = installation()
    prepare(site)
    site.routes[wire] = DataLensApiError(
        "unavailable", http_status=500, response_received=True, method=wire, dispatch_state="dispatched"
    )
    first = execute(site, values)
    assert first["code"] == "write_outcome_unknown" and first["operation_id"] == "first", first
    assert not execute(site, values, operation_id="new")["ok"]
    assert site.invoke("operation_reconcile", operation_id="first")["effect_outcome"] == "unknown"
    assert len(starts(site)) == 1


def test_sql_scope_access_and_contract_guards_precede_dispatch(installation):
    site = installation()
    query, connection = prepare(site)
    plan = site.invoke("sql_preview", **SAVED)
    assert plan["ok"] and plan["revision_id"] == "v1"
    query["entry"]["data"]["query"] = "SELECT 2"
    assert not submit(site, plan, "sql_run")["ok"]
    query["permissions"]["execute"] = False
    assert not site.invoke("sql_preview", **SAVED)["ok"]
    connection["raw_sql_level"] = "off"
    assert not site.invoke("sql_preview", **RAW)["ok"]
    connection["raw_sql_level"] = "dashsql"
    site.routes["getEntriesPermissions"]["db"]["permissions"]["execute"] = False
    assert not site.invoke("sql_preview", **RAW)["ok"]
    assert not starts(site)
    alternate = installation("enterprise")
    prepare(alternate)
    assert not alternate.invoke("sql_preview", **RAW)["ok"]
    assert not alternate.invoke("sql_preview", **{**SAVED, "mode": "async"})["ok"]
    assert not alternate.calls


@pytest.mark.parametrize(
    "query,grants",
    [
        ("SELECT 1; SELECT 2", ["allow_multiple"]),
        ("SELECT * FROM sample", ["allow_heavy"]),
        ("UPDATE sample SET value=2 WHERE id=1", ["allow_data_change", "allow_production_write"]),
        ("CREATE TABLE sample(value INT)", ["allow_structure_change", "allow_production_write"]),
        ("INSERT INTO sample(value) SELECT 3", ["allow_data_change", "allow_production_write"]),
        ("SELECT custom_score(value) FROM sample LIMIT 1", ["allow_external"]),
    ],
)
def test_explicit_sql_authority_is_bound_to_the_review(installation, query, grants):
    site = installation()
    prepare(site, level="readwrite")
    plan = site.invoke("sql_preview", **{**ASYNC, "query": query, "environment": "production"})
    assert plan["ok"] and set(grants) <= set(plan["required_authority"]), plan
    flags = {name: True for name in plan["required_authority"]}
    for name in grants:
        assert not submit(site, plan, "sql_run", **{**flags, name: False})["ok"]
    assert not starts(site)
    assert submit(site, plan, "sql_run", **flags)["executed_query_id"] == "execution"
    assert starts(site)[0][1]["query"] == query


def test_parser_does_not_split_literals_or_normalize_the_query(installation):
    site = installation()
    prepare(site)
    query = "-- комментарий ;\nSELECT 'тест; пример' AS value;"
    assert execute(site, {**ASYNC, "query": query})["ok"]
    assert starts(site)[0][1]["query"] == query
    for text in [" ", "/* empty */", "SELECT (", "DELETE FROM sample WHERE id=1", "INSERT INTO sample SELECT 3"]:
        assert not site.invoke("sql_preview", **{**RAW, "query": text})["ok"], text
    for value in [
        {"type": "number", "value": "invalid"},
        {"type": "date", "value": 3},
        {"type": "boolean", "value": 1},
        {"type": "datetime-interval", "value": {"from": "now"}},
    ]:
        assert not site.invoke("sql_preview", **ASYNC, params={"p": value})["ok"]
    assert len(starts(site)) == 1


def test_async_only_for_trino_and_clickhouse_write_needs_readonly_zero(installation):
    site = installation()
    _, cn = prepare(site, "clickhouse", "readwrite")
    assert not site.invoke("sql_preview", **ASYNC)["ok"]
    cn["readonly"] = 2
    text = {**RAW, "query": "INSERT INTO metrics(value) VALUES (1)"}
    assert not site.invoke("sql_preview", **text)["ok"]
    cn["readonly"] = 0
    assert site.invoke("sql_preview", **text)["ok"]
    assert not starts(site)
