"""Scope saved SQL definitions and execution inputs to one reviewed source."""

from __future__ import annotations

import re

from datalens_dev_mcp.api.discovery import unavailable, verified_enterprise_v3
from datalens_dev_mcp.api.errors import (
    DataLensApiError,
    DataLensSafetyError,
    InputContractError,
    UncertainWriteError,
    WritePreconditionError,
)
from datalens_dev_mcp.api.private import check_portable
from datalens_dev_mcp.api.sql_analysis import DIALECTS, join_using_warnings
from datalens_dev_mcp.api.sql_sdk import saved_queries
from datalens_dev_mcp.objects.access import effective
from datalens_dev_mcp.objects.inventory import fingerprint, reference_edges, require_right, workbook_entries
from datalens_dev_mcp.objects.navigation import invalid
from datalens_dev_mcp.objects.preview import check_preview, check_scope, preview_result
from datalens_dev_mcp.operation_store import OperationStore

_SAVE = {"create": "createSqlQuery", "update": "updateSqlQuery", "delete": "deleteSqlQuery"}
# The SQL parser knows additional dialects for analysis. These are the five
# connectors declared by Create/UpdateSqlQueryArgs and RunRawSqlQueryArgs.
_EDITOR_CONNECTORS = {"postgres", "clickhouse", "mysql", "greenplum", "trino"}


def require(runtime, method):
    if runtime.api.capabilities:
        return runtime.api.capabilities.require(method)
    if method not in runtime.api.operation_registry.catalog()["operations"]:
        raise unavailable(
            "not_available_in_installation",
            "The selected edition has no reviewed contract for this SQL operation",
            method,
        )
    return runtime.api.operation_registry.get(method)


def safe_definition(text, params):
    if not text.strip():
        raise InputContractError("SQL text must not be empty")
    check_portable([text, params])
    if re.search(
        r"(?i)\b(?:password|client_secret|access_token|private_key|secret_access_key)\s*(?::?=|=>|:)\s*['\"]", text
    ):
        raise DataLensSafetyError("Move credentials out of the SQL definition")


def connection(runtime, identifier, *, async_run=False, execute=False, workbook=None):
    require(runtime, "getConnection")
    # Use the wire view to see actual access levels and the ClickHouse readonly flag.
    opts = {"connectionId": identifier}
    if workbook:
        opts["workbookId"] = workbook
    raw = runtime.api.read("getConnection", opts)
    registry = runtime.api.capabilities.registry if runtime.api.capabilities else runtime.api.operation_registry
    connector = registry.connection_kind(raw, opts)
    if raw.get("id") != identifier:
        raise invalid("The selected connection ID could not be verified")
    if connector not in _EDITOR_CONNECTORS:
        raise DataLensSafetyError("SQL Editor requires PostgreSQL, ClickHouse, MySQL, Greenplum or Trino")
    if async_run and connector != "trino":
        raise DataLensSafetyError("Asynchronous SQL is available only for Trino")
    if workbook and raw.get("workbook_id") not in (workbook, None):
        raise DataLensSafetyError("The selected connection belongs to another workbook")
    placement = {}
    if workbook and not execute and runtime.config.installation == "yacloud":
        if raw.get("workbook_id") == workbook:
            placement["placement"] = "same_workbook"
        else:
            from datalens_dev_mcp.objects.shared import binding_index

            bindings = binding_index(runtime, identifier, workbook, "workbook")
            if bindings.get(workbook) != ("workbook", True):
                raise DataLensSafetyError("Saving SQL from a shared Cloud connection requires an existing delegated "
                                          "binding to this workbook. Do not change delegation automatically.")
            placement["placement"] = "delegated_workbook"
    level = raw.get("raw_sql_level", "off")
    can_run = level in {"dashsql", "readwrite"} and raw.get("options", {}).get("allow_dashsql_usage") is not False
    if execute and not can_run:
        raise DataLensSafetyError(
            "The connection does not enable direct SQL. Do not change its access mode automatically"
        )
    perms = runtime.api.read("getEntriesPermissions", {"entryIds": [identifier]})
    perm = perms.get(identifier, {}).get("permissions", {})
    if set(perms) != {identifier} or perm.get("execute" if execute else "read") is not True:
        raise DataLensSafetyError("Missing permission on the exact SQL connection")
    # Bind the preview to source changes without copying addresses or credentials.
    revision = fingerprint(
        {
            k: raw.get(k)
            for k in (
                "type", "db_type",
                "id",
                "host",
                "port",
                "db_name",
                "username",
                "cluster_entry_id",
                "mdb_cluster_id",
                "folder_id",
                "cloud_id",
                "updated_at",
                "workbook_id",
                "collection_id",
                "options",
                "raw_sql_level",
                "readonly",
            )
        }
    )
    return {
        **placement,
        "connection_id": identifier,
        "connector": connector,
        "access_level": level,
        "readonly": raw.get("readonly"),
        "execute_verified": perm["execute"],
        "source_digest": revision,
    }


def fetch(runtime, sql_query_id, revision_id=None, include_favorite=False):
    require(runtime, "getSqlQuery")
    request = {"sqlQueryId": sql_query_id, "includePermissions": True}
    if revision_id:
        request["revId"] = revision_id
    if include_favorite:
        request["includeFavorite"] = True
    value = saved_queries(runtime).get(request)
    entry = value["entry"]
    if (
        entry["entryId"] != sql_query_id
        or entry["scope"] != "sql_query"
        or revision_id
        and entry["revId"] != revision_id
        or runtime.config.tenant_id
        and entry.get("tenantId") != runtime.config.tenant_id
    ):
        raise invalid("Query identity, tenant or revision mismatch")
    if value.get("permissions", {}).get("read") is False:
        raise DataLensSafetyError("The current identity cannot read the selected query")
    return value


def read(runtime, sql_query_id, revision_id=None, include_favorite=False):
    value = fetch(runtime, sql_query_id, revision_id, include_favorite)
    entry = value["entry"]
    data = entry["data"]
    safe_definition(data["query"], data.get("params", []))
    return {
        "ok": True,
        "sql_query_id": sql_query_id,
        "name": entry["key"],
        "revision_id": entry["revId"],
        "saved_id": entry["savedId"],
        "published_id": entry["publishedId"],
        "workbook_id": entry["workbookId"],
        "permissions": value.get("permissions"),
        "is_favorite": value.get("isFavorite"),
        "description": (entry.get("annotation") or {}).get("description"),
        "connection_id": data["connectionId"],
        "query": data["query"],
        "parameters": data.get("params", []),
        "statement_positions": data["statementPositions"],
        "untrusted_content": True,
        "executed": False,
    }


def current(runtime, key, expected, permission):
    value = fetch(runtime, key)
    entry = value["entry"]
    if not entry.get("savedId") or entry["revId"] != entry["savedId"] or expected and entry["revId"] != expected:
        raise WritePreconditionError("Use the current saved SQL revision")
    if value.get("permissions", {}).get(permission) is not True:
        raise DataLensSafetyError("SQL query access is missing for " + permission)
    return entry


def _review(runtime, change):
    action = change["action"]
    method = _SAVE[action]
    require(runtime, method)
    book = change["workbook_id"]
    require_right(effective(runtime, "workbook", book), "update",
                  enterprise_view=verified_enterprise_v3(runtime.api.capabilities))
    items = workbook_entries(runtime, book)
    key = change.get("sql_query_id")
    current_row = {}
    deps = []
    if key:
        if key not in items or items[key]["scope"] != "sql_query" or items[key].get("mirrored"):
            raise DataLensSafetyError("Select the original saved query in this workbook")
        current_row = current(runtime, key, change["expected_revision"], "edit")
        if current_row["workbookId"] != book:
            raise DataLensSafetyError("The saved query belongs to another workbook")
        if items[key].get("savedId") and items[key]["savedId"] != current_row["savedId"]:
            raise WritePreconditionError("The saved SQL revision moved during preview")
        deps = reference_edges(runtime, [key], "to")
    else:
        name = change["name"]
        if not name.strip() or name.strip() != name or "/" in name:
            raise InputContractError("Use a single nonempty SQL query name within the selected workbook")
        if any(
            (row.get("name") or row.get("key") or "").rsplit("/", 1)[-1].casefold() == name.casefold()
            for row in items.values()
        ):
            raise DataLensSafetyError("A matching workbook object already exists")
    evidence = [current_row, deps, sorted(items)]
    if action == "delete":
        if deps:
            raise DataLensSafetyError("A dependent entry still uses this saved SQL query")
        sources = reference_edges(runtime, [key], "from")
        preserved = sorted(set(items) - {key})
        return (
            preview_result(
                runtime,
                change,
                evidence=[*evidence, sources],
                confirmed_delete=key,
                preserved_ids=preserved,
                dependencies=sources,
                executed=False,
            ),
            {"sqlQueryId": key},
            current_row,
        )

    data = current_row.get("data", {})
    text = change.get("query", data.get("query"))
    params = change.get("parameters", data.get("params"))
    conn = change.get("connection_id", data.get("connectionId"))
    description = change.get("description", (current_row.get("annotation") or {}).get("description"))
    safe_definition(text, params)
    source = connection(runtime, conn, workbook=book)
    body = {"connectionId": conn, "query": text}
    if description is not None:
        body["description"] = description
    if params is not None:
        names = [p["name"] for p in params]
        if len(names) != len(set(names)) or any(not k.strip() for k in names):
            raise InputContractError("Use distinct nonempty query parameter names")
        body["params"] = params
    if key:
        body["sqlQueryId"] = key
        if (
            text == data["query"]
            and params == data.get("params")
            and conn == data["connectionId"]
            and description == (current_row.get("annotation") or {}).get("description")
        ):
            raise InputContractError("This saved query is unchanged")
    else:
        body.update(workbookId=book, name=change["name"])
    registry = runtime.api.capabilities.registry if runtime.api.capabilities else runtime.api.operation_registry
    registry.validate(method, body)
    warnings = []
    if DIALECTS[source["connector"]] == "clickhouse" and (text != data.get("query") or conn != data.get("connectionId")):
        warnings = join_using_warnings(text, "query")
    return (
        preview_result(
            runtime,
            change,
            evidence=[*evidence, source, body],
            **({"warnings": warnings} if warnings else {}),
            connection=source,
            affected_entries=deps,
            executed=False,
            revision_id=current_row.get("revId"),
            revision_check="read_before_write" if key else None,
        ),
        body,
        current_row,
    )


def preview(runtime, **change):
    return _review(runtime, change)[0]


def _matches(row, body, previous):
    data = row["data"]
    return (
        all(data.get(k) == body[k] for k in ("connectionId", "query", "params") if k in body)
        and (row.get("annotation") or {}).get("description") == body.get("description")
        and row["revId"] == row["savedId"]
        and row["revId"] != previous.get("revId")
        and all(
            data.get(k) == v
            for k, v in previous.get("data", {}).items()
            if k not in ("connectionId", "query", "params", "statementPositions")
        )
        and all(
            (row.get("annotation") or {}).get(k) == v
            for k, v in (previous.get("annotation") or {}).items()
            if k != "description"
        )
    )


def apply(runtime, change, provider_scope, preview_digest, operation_id=None, confirmed_delete=None):
    scope = check_scope(runtime, provider_scope)
    plan, body, before = _review(runtime, change)
    check_preview(plan, preview_digest)
    if confirmed_delete != plan.get("confirmed_delete"):
        raise DataLensSafetyError("Use the exact reviewed SQL query ID for deletion")
    action = change["action"]
    book = change["workbook_id"]
    method = _SAVE[action]
    target = change.get("sql_query_id") or "sql-name:" + book + ":" + fingerprint(change["name"])
    store = OperationStore()
    sdk = saved_queries(runtime)
    mutate = {"create": sdk.create, "update": sdk.update, "delete": sdk.delete}[action]
    with store.domain_claim(scope, operation_id, "sql_definition", change, targets=(target,)) as (record, prior):
        if prior:
            return prior
        reply = mutate(body)
        state = {"action": action, "workbook_id": book, "executed": False}
        if action == "delete":
            key = change["sql_query_id"]
        else:
            row = reply["entry"]
            key = row["entryId"]
            if not key or key != body.get("sqlQueryId", key) or row["workbookId"] != book:
                raise UncertainWriteError("Unexpected query identity in save response", method=method)
            state["revision_id"] = row["revId"]
        state["sql_query_id"] = key
        store.finish_domain(record, state, status="accepted")
        try:
            if action == "delete":
                items = workbook_entries(runtime, book)
                ok = key not in items and set(plan["preserved_ids"]) <= set(items)
            else:
                actual = fetch(runtime, key)["entry"]
                ok = (
                    actual["workbookId"] == book
                    and actual["revId"] == state["revision_id"]
                    and _matches(actual, body, before)
                )
                if action == "create":
                    item = workbook_entries(runtime, book).get(key, {})
                    ok = (
                        ok
                        and item.get("scope") == "sql_query"
                        and (item.get("name") or item.get("key", "")).rsplit("/", 1)[-1] == body["name"]
                    )
        except (DataLensApiError, DataLensSafetyError, ValueError, KeyError, TypeError):
            ok = False
        if not ok:
            return store.finish_domain(
                record,
                state,
                status="inconclusive",
                next_action="Verify the saved query and workbook membership. No SQL was executed",
            )
        return store.finish_domain(record, state, verified=True)
