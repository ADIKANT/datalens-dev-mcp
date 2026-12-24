"""Run one reviewed SQL request. Only bounded metadata is persisted for continuation."""

from __future__ import annotations

import re
import time
from datetime import UTC, datetime
from itertools import pairwise

from datalens_dev_mcp.api.budget import current_budget
from datalens_dev_mcp.api.errors import DataLensApiError, DataLensSafetyError, InputContractError, UncertainWriteError
from datalens_dev_mcp.api.evidence import json_bytes, scoped_result
from datalens_dev_mcp.api.private import check_result_cells
from datalens_dev_mcp.api.sql_analysis import analyze
from datalens_dev_mcp.api.sql_sdk import saved_queries
from datalens_dev_mcp.objects import sql_queries
from datalens_dev_mcp.objects.inventory import fingerprint
from datalens_dev_mcp.objects.navigation import invalid
from datalens_dev_mcp.objects.preview import check_preview, check_scope, preview_result
from datalens_dev_mcp.operation_store import OperationStore

_RUN = {
    ("raw", "sync"): "runRawSqlQuery",
    ("raw", "async"): "runAsyncRawSqlQuery",
    ("saved", "sync"): "runSqlQuery",
    ("saved", "async"): "runAsyncSqlQuery",
}
_ACTIVE = {"running", "pending"}
_FAILED = {"partial_success", "error"}
_LIMIT = 100_000


def _matches_type(value, kind):
    if kind in ("date-interval", "datetime-interval"):
        return (
            isinstance(value, dict) and set(value) == {"from", "to"} and all(isinstance(v, str) for v in value.values())
        )
    if isinstance(value, list):
        return kind in {"boolean", "string", "number"} and all(_matches_type(item, kind) for item in value)
    if kind == "number":
        return type(value) in (int, float)
    if kind == "boolean":
        return isinstance(value, bool)
    return kind in {"date", "datetime", "string"} and isinstance(value, str)


def _review(runtime, change):
    mode = change["mode"]
    method = _RUN[change["action"], mode]
    sql_queries.require(runtime, method)
    if mode == "async":
        for needed in ("getAsyncSqlQueryStatus", "getAsyncSqlQueryResult"):
            sql_queries.require(runtime, needed)
    revision = None
    book = None
    params = change.get("params", {})
    evidence = {}
    if change["action"] == "saved":
        key = change["sql_query_id"]
        entry = sql_queries.current(runtime, key, change.get("expected_revision"), "execute")
        revision = entry["revId"]
        data = entry["data"]
        evidence = data
        query = data["query"]
        conn = data["connectionId"]
        book = entry["workbookId"]
        declared = {p["name"]: p for p in data.get("params", [])}
        if len(declared) != len(data.get("params", [])) or any(
            k not in declared or not _matches_type(v, declared[k]["type"]) for k, v in params.items()
        ):
            raise InputContractError("Match every parameter name and type to the saved SQL revision")
        if any("defaultValue" not in v and k not in params for k, v in declared.items()):
            raise InputContractError("Supply a value for each saved parameter without a default")
        body = {"sqlQueryId": key}
    else:
        conn, query = change["connection_id"], change["query"]
        body = {"connectionId": conn, "query": query}
    sql_queries.safe_definition(query, params)
    if "params" in change:
        body["params"] = params
    registry = runtime.api.capabilities.registry if runtime.api.capabilities else runtime.api.operation_registry
    registry.validate(method, body)
    source = sql_queries.connection(runtime, conn, workbook=book, async_run=mode == "async", execute=True)
    analysis = analyze(
        query,
        source["connector"],
        environment=change.get("environment", "unknown"),
        writable=source["access_level"] == "readwrite",
        readonly=source["readonly"],
    )
    return preview_result(
        runtime,
        change,
        evidence=[method, evidence, revision, body, book, source,
                  {key: value for key, value in analysis.items() if key != "warnings"}],
        method=method,
        workbook_id=book,
        revision_id=revision,
        connection_id=conn,
        access=source["access_level"],
        permission_verified=True,
        provider_row_limit=_LIMIT if mode == "sync" or change["action"] == "raw" else None,
        query_digest=None
        if params or evidence.get("params")
        else fingerprint(query.strip().removesuffix(";").rstrip()),
        executed=False,
        definition_digest=fingerprint(evidence) if revision else None,
        revision_guard="fresh_read" if revision else None,
        **analysis,
    ), body


def preview(runtime, **change):
    return _review(runtime, change)[0]


def _code(error):
    code = (error or {}).get("code")
    return code if isinstance(code, str) and re.fullmatch("[A-Z0-9][A-Z0-9_.-]{0,94}", code) else "SQL_STATEMENT_ERROR"


def _result(page, index, offset, limit, *, sync=False):
    if page["status"] == "error":
        code = _code(page)
        return {
            "statement_index": index,
            "status": "error",
            "ok": False,
            "code": code,
            "error_code": code,
            "complete": False,
            "message": "The statement failed. Check the selected dialect, source access and query.",
        }
    rows = page["rows"]
    columns = page["columns"]
    if len(rows) > (_LIMIT if sync else limit) or any(len(row) != len(columns) for row in rows):
        raise invalid("SQL row count or column count is outside the statement contract")
    check_result_cells([c["name"] for c in columns], rows)
    more = page["hasMoreRows"]
    if more and not rows:
        raise invalid("A SQL page cannot continue without offset progress")
    result = {
        "ok": True,
        "statement_index": index,
        "status": "success",
        "columns": [{"name": k["name"]} for k in columns],
        "offset": offset,
        "row_count": len(rows),
        "affected_rows": page.get("affectedRows"),
        "has_more_rows": more,
        "next_offset": offset + len(rows) if more and not sync else None,
        "complete": not more,
    }
    if sync and more:
        result["warning"] = (
            "Provider truncated this statement. The synchronous API has no continuation. No automatic rerun."
        )
    return result


def _materialize(runtime, result, page, limit):
    if not result["ok"]:
        return
    rows = page["rows"]
    if len(rows) > limit or len(json_bytes(rows)) > 262144:
        result.update(
            artifact=scoped_result(runtime, rows),
            rows=rows[: min(20, limit)] if len(json_bytes(rows[:20])) <= 8192 else [],
            preview_only=True,
        )
    else:
        result["rows"] = rows


def _view(receipt):
    if receipt.get("query_status") and receipt.get("status") in {"completed", "running", "partial_success", "error"}:
        receipt["status"] = receipt["query_status"]
    return receipt


def _save(store, record, info, *, verified=False):
    actual = info["query_status"]
    is_cancel = record["effect"] == "sql_cancel"
    cancelling = is_cancel and actual in _ACTIVE
    state = "running" if actual in _ACTIVE else actual if actual in _FAILED else "completed"
    if verified:
        record.pop("code", None)
    if is_cancel:
        info["cancellation_verified"] = actual == "cancelled" and verified
    if actual in _ACTIVE:
        advice = (
            "Use dl_sql_status for the start operation. Do not resubmit SQL."
            if info["mode"] == "async"
            else "Provider reports pending. No synchronous status contract. Do not rerun."
        )
    elif is_cancel and actual != "cancelled":
        record["code"] = "sql_completed_before_cancel"
        state = "failed"
        advice = "Execution ended without confirmed cancellation. Check the actual SQL results and any effects."
    elif actual in _FAILED:
        advice = "Inspect the failing statement index and retained successful results without rerunning the query."
    else:
        advice = None
    return _view(
        store.finish_domain(record, info, status=state, verified=verified and not cancelling, next_action=advice)
    )


def _sync(runtime, store, record, response, info, max_rows, query_digest):
    identifier = response["id"]
    status = response["status"]
    if (
        not identifier
        or response["connectionId"] != info["connection_id"]
        or runtime.config.tenant_id
        and runtime.config.tenant_id != response["tenantId"]
    ):
        raise UncertainWriteError("Unexpected synchronous SQL identity")
    info.update(executed_query_id=identifier, query_status=status)
    store.finish_domain(record, info, status="accepted")
    try:
        positions = response["statementPositions"]
        if (
            query_digest is not None
            and fingerprint(response["query"].strip().removesuffix(";").rstrip()) != query_digest
            or status == "success"
            and len(positions) != info["statement_count"]
            or any(len(p) != 2 or p[0] < 0 or p[1] < p[0] for p in positions)
            or any(right[0] < left[1] for left, right in pairwise(positions))
        ):
            raise invalid("SQL source or statement boundaries changed")
        pages = [_result(r, i, 0, max_rows, sync=True) for i, r in enumerate(response["results"])]
        failed = [i for i, r in enumerate(pages) if not r["ok"]]
        if (
            (status == "success" and (failed or len(pages) != info["statement_count"]))
            or status in _FAILED
            and not failed
            or len(pages) > info["statement_count"]
        ):
            raise invalid("Inconsistent statement status or count")
        # Validate the entire response before writing even one result page to disk.
        for page, data in zip(pages, response["results"], strict=True):
            _materialize(runtime, page, data, max_rows)
    except DataLensSafetyError:
        return store.finish_domain(
            record,
            info,
            status="inconclusive",
            next_action="Sensitive SQL result withheld. Review the selected columns. Do not repeat an executed write",
        )
    except (DataLensApiError, ValueError, TypeError, OSError):
        return store.finish_domain(
            record,
            info,
            status="inconclusive",
            next_action="SQL was accepted but the result set could not be verified. Do not repeat the query",
        )
    info.update(
        ready_statement_count=sum(p["ok"] for p in pages),
        failed_statement_index=failed[0] if failed else None,
        affected_rows=[p.get("affected_rows") for p in pages],
        complete=status == "success" and all(r["complete"] for r in pages),
    )
    if failed:
        info["error_code"] = pages[failed[0]]["code"]
    receipt = _save(store, record, info)
    return {**receipt, "results": pages}


def run(runtime, change, provider_scope, preview_digest, operation_id=None, max_rows=1000, **flags):
    scope = check_scope(runtime, provider_scope)
    plan, body = _review(runtime, change)
    check_preview(plan, preview_digest)
    for key in plan["required_authority"]:
        if flags.get(key) is not True:
            raise DataLensSafetyError("Explicit authority required for " + key)
    store = OperationStore()
    method = plan["method"]
    conn = plan["connection_id"]
    info = {
        "mode": change["mode"],
        "connection_id": conn,
        "sql_query_id": change.get("sql_query_id"),
        "revision_id": plan["revision_id"],
        "statement_count": plan["statement_count"],
    }
    # The RPC has no revision argument. Read the selected saved definition again just before dispatch.
    if plan["revision_id"]:
        fresh = sql_queries.current(runtime, change["sql_query_id"], plan["revision_id"], "execute")
        if fresh["workbookId"] != plan["workbook_id"] or fingerprint(fresh["data"]) != plan["definition_digest"]:
            raise DataLensSafetyError("The content of this saved query changed after review")
    with store.domain_claim(scope, operation_id, "sql_run", change, targets=("sql-run:" + conn,)) as (record, prior):
        if prior:
            return _view(prior)
        reply = saved_queries(runtime).run(body) if method == "runSqlQuery" else runtime.api.write(method, body)
        if change["mode"] == "sync":
            return _sync(runtime, store, record, reply, info, max_rows, plan["query_digest"])
        if reply.get("connectionId", conn) != conn or not reply["executedQueryId"]:
            raise UncertainWriteError("Unexpected execution ID or SQL connection in start response", method=method)
        info.update(executed_query_id=reply["executedQueryId"], query_status=reply["status"])
        return _save(store, record, info)


def _continuation(runtime, operation_id, connection_id=None, executed_query_id=None):
    store = OperationStore()
    receipt = store.scoped(operation_id, runtime.config.scope_id(), effect="sql_run")
    info = receipt.get("progress", {})
    if info.get("mode") != "async" or not info.get("executed_query_id") or not info.get("connection_id"):
        raise DataLensSafetyError("This receipt has no confirmed asynchronous execution pair. Do not restart it")
    pair = {"connectionId": info["connection_id"], "executedQueryId": info["executed_query_id"]}
    if (connection_id or executed_query_id) and (connection_id, executed_query_id) != tuple(pair.values()):
        raise DataLensSafetyError("Execution and connection IDs do not match the original SQL run")
    return store, receipt, pair


def _status_info(response, info):
    count = response["statementCount"]
    ready = response["readyStatementCount"]
    failed = response["failedStatementIndex"]
    status = response["status"]
    if (
        response["executedQueryId"] != info["executed_query_id"]
        or not 0 <= ready <= count
        or count != info["statement_count"]
        or (failed is not None and not 0 <= failed < count)
        or (status == "success" and (ready != count or failed is not None or response["error"] is not None))
        or (status == "partial_success" and failed is None)
    ):
        raise invalid("Unexpected SQL state identity or statement counters")
    try:
        expiry = datetime.fromisoformat(response["expiresAt"])
        if expiry.tzinfo is None:
            raise ValueError
    except ValueError:
        raise invalid("SQL expiry needs a complete timestamp with time zone") from None
    return {
        **info,
        "query_status": status,
        "ready_statement_count": ready,
        "failed_statement_index": failed,
        "expires_at": response["expiresAt"],
        "expired": expiry <= datetime.now(UTC),
        "error_code": _code(response["error"]) if response["error"] else None,
    }


def _poll(runtime, pair, info, wait_seconds):
    end = time.monotonic() + wait_seconds
    for index in range(15):
        data = runtime.api.read("getAsyncSqlQueryStatus", pair)
        progress = _status_info(data, info)
        if progress["query_status"] not in _ACTIVE or progress["expired"] or index == 14:
            break
        delay = min(5.0, 1.25 * 1.5**index)
        budget = current_budget.get()
        if time.monotonic() + delay >= end or budget and budget.check() <= delay + 0.25:
            break
        if budget and budget.cancelled is not None:
            if budget.cancelled.wait(delay):
                break
        else:
            time.sleep(delay)
    return progress


def status(runtime, operation_id, connection_id=None, executed_query_id=None, wait_seconds=0):
    store, record, pair = _continuation(runtime, operation_id, connection_id, executed_query_id)
    state = _poll(runtime, pair, record["progress"], wait_seconds)
    if record.get("readback_verified") and record["progress"] == state:
        return _view(store.domain_result(record, reused=True))
    return _save(store, record, state, verified=True)


def result(runtime, operation_id, statement_index, connection_id=None, executed_query_id=None, offset=0, limit=1000):
    store, record, pair = _continuation(runtime, operation_id, connection_id, executed_query_id)
    if info_is_raw(record):
        if offset >= _LIMIT:
            raise InputContractError("The provider retains up to 100000 rows per raw statement")
        limit = min(limit, _LIMIT - offset)
    if not 0 <= statement_index < record["progress"]["statement_count"]:
        raise InputContractError("Use an existing zero-based SQL statement index")
    state = _poll(runtime, pair, record["progress"], 0)
    if state != record["progress"] or not record.get("readback_verified"):
        _save(store, record, state, verified=True)
    response = {
        "operation_id": operation_id,
        "connection_id": pair["connectionId"],
        "executed_query_id": pair["executedQueryId"],
        "statement_index": statement_index,
        "query_status": state["query_status"],
        "expires_at": state["expires_at"],
    }
    if state["expired"]:
        return {
            **response,
            "ok": False,
            "code": "sql_result_expired",
            "complete": False,
            "next_action": "The SQL result has expired. No new execution was started",
        }
    if state.get("failed_statement_index") == statement_index:
        return {
            **response,
            "ok": False,
            "status": "error",
            "complete": False,
            "error_code": state["error_code"] or "SQL_STATEMENT_ERROR",
        }
    if statement_index >= state["ready_statement_count"]:
        return {
            **response,
            "ok": False,
            "code": "sql_statement_unavailable",
            "complete": False,
            "ready_statement_count": state["ready_statement_count"],
        }
    query = {**pair, "statementIndex": statement_index, "offset": offset, "limit": limit}
    try:
        page = runtime.api.read("getAsyncSqlQueryResult", query)
    except DataLensApiError as exc:
        if exc.http_status == 410:
            return {**response, "ok": False, "code": "sql_result_expired", "complete": False}
        raise
    item = _result(page, statement_index, offset, limit)
    _materialize(runtime, item, page, limit)
    if info_is_raw(record) and offset + item.get("row_count", 0) >= _LIMIT and item.get("has_more_rows"):
        item.update(next_offset=None, provider_limit_reached=True, complete=False)
    return {**response, **item}


def info_is_raw(receipt):
    return receipt.get("progress", {}).get("sql_query_id") is None


def cancel(runtime, start_operation_id, operation_id=None, connection_id=None, executed_query_id=None, wait_seconds=0):
    store, start, pair = _continuation(runtime, start_operation_id, connection_id, executed_query_id)
    sql_queries.require(runtime, "cancelAsyncSqlQuery")
    state = _poll(runtime, pair, start["progress"], 0)
    if state["query_status"] not in _ACTIVE:
        return {
            **_save(store, start, state, verified=True),
            "already_terminal": True,
            "cancel_requested": False,
            "cancellation_verified": state["query_status"] == "cancelled",
        }
    if state["expired"]:
        raise DataLensSafetyError("This execution has expired. Check its final state before cancellation")
    key = pair["executedQueryId"]
    intent = {"start_operation_id": start_operation_id, **pair}
    with store.domain_claim(
        runtime.config.scope_id(), operation_id, "sql_cancel", intent, targets=("cancel:" + key,)
    ) as (record, prior):
        if prior:
            return _view(prior)
        # The pair already exists. Retain it before dispatch so a missing cancellation ACK
        # can be reconciled with a status read from the original execution.
        record["progress"] = {**state, "start_operation_id": start_operation_id, "cancellation_verified": False}
        store.put(record)
        reply = runtime.api.write("cancelAsyncSqlQuery", pair)
        if reply["executedQueryId"] != key:
            raise UncertainWriteError("Cancellation acknowledged a different SQL execution")
        pending = {
            **state,
            "start_operation_id": start_operation_id,
            "cancel_requested": True,
            "cancellation_verified": False,
        }
        store.finish_domain(record, pending, status="accepted")
        try:
            after = _poll(runtime, pair, state, wait_seconds)
        except DataLensApiError:
            return store.finish_domain(
                record,
                pending,
                status="inconclusive",
                next_action="Check the original SQL status. Cancellation is not yet verified",
            )
        _save(store, start, after, verified=True)
        return _save(store, record, {**pending, **after}, verified=True)


def reconcile(runtime, record):
    if record["effect"] == "sql_run":
        return status(runtime, record["operation_id"])
    info = record["progress"]
    store, start, pair = _continuation(
        runtime, info["start_operation_id"], info["connection_id"], info["executed_query_id"]
    )
    current = _poll(runtime, pair, start["progress"], 0)
    _save(store, start, current, verified=True)
    if record["status"] in {"uncertain", "pending"} and current["query_status"] in _ACTIVE:
        return {
            **store.domain_result(record, reused=True),
            "query_status": current["query_status"],
            "cancellation_verified": False,
        }
    return _save(store, record, {**info, **current}, verified=True)
