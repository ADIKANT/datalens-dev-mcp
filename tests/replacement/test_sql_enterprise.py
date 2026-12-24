"""An Enterprise SQL extension is eligible only on an exact, independently supplied v3 export."""

import json
from copy import deepcopy

from test_enterprise_installation import spec
from test_sql_editor import ASYNC, execute, prepare

from datalens_dev_mcp.api.contracts import dependencies

OPTIONAL = [
    "runAsyncSqlQuery",
    "runAsyncRawSqlQuery",
    "getAsyncSqlQueryStatus",
    "getAsyncSqlQueryResult",
    "cancelAsyncSqlQuery",
]


def export():
    data = spec("enterprise", "getSqlQuery", "getConnection", "getEntriesPermissions", "runSqlQuery")
    adapter = spec("yacloud", *OPTIONAL)
    # Model a locally exported Swagger that really declares the extension.
    schemas = dependencies(list(adapter["paths"].values()), adapter["components"]["schemas"])
    data["components"]["schemas"].update(schemas)
    data["paths"].update(adapter["paths"])
    return data


def test_enterprise_uses_five_explicit_async_contracts_only_with_confirmed_schema(installation, tmp_path):
    path = tmp_path / "schema.json"
    path.write_text(json.dumps(export()))
    site = installation("enterprise", openapi_file=str(path))
    prepare(site)
    result = execute(site)
    assert result["executed_query_id"] == "execution"
    assert site.invoke("sql_status", operation_id="first")["status"] == "success"
    assert site.invoke("sql_result", operation_id="first", statement_index=0)["rows"] == [[1]]
    for op in OPTIONAL:
        assert site.runtime.capabilities.state(op) == "available"
        desc = site.invoke("method_schema", method=op, detail=True)
        assert desc["operation"]["installation"] == "enterprise", desc
        assert desc["operation"]["availability"] == "available"
        assert desc["operation"]["installation_available"] is True
    assert site.runtime.capabilities.state("runRawSqlQuery") != "available"


def test_no_unreviewed_or_changed_extension(installation, tmp_path):
    data = export()
    data["paths"]["/rpc/runFutureSqlQuery"] = deepcopy(data["paths"]["/rpc/runAsyncSqlQuery"])
    data["paths"]["/rpc/runAsyncRawSqlQuery"]["post"]["x-mcp-scope"] = "read"
    data["paths"]["/rpc/getAsyncSqlQueryResult"]["post"]["responses"]["200"]["content"]["application/json"][
        "schema"
    ] = {"type": "string"}
    path = tmp_path / "schema.json"
    path.write_text(json.dumps(data))
    site = installation("enterprise", openapi_file=str(path))
    prepare(site)
    result = site.invoke("sql_preview", **ASYNC)
    assert result["code"] == "schema_mismatch" and not site.calls, result
    assert site.runtime.capabilities.state("getAsyncSqlQueryResult") == "schema_mismatch"
    assert site.runtime.capabilities.state("runFutureSqlQuery") == "unreviewed"
    assert site.runtime.capabilities.state("getSqlQuery") == "available"
