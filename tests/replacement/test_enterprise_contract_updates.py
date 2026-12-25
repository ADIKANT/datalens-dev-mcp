"""Reviewed release deltas on synthetic Swagger. The installation remains authoritative."""
import json
from copy import deepcopy

import pytest
from test_access_bindings import actor, rights, submit
from test_enterprise_26_10 import _capabilities, _permissions_doc
from test_enterprise_connection_read import untagged_clickhouse
from test_enterprise_installation import spec
from test_enterprise_swagger import _export
from test_sql_editor import RAW, execute, prepare, starts
from test_sql_enterprise import OPTIONAL, export
from test_v3_variants import _previous_cloud

from datalens_dev_mcp.api.contracts import dependencies
from datalens_dev_mcp.api.errors import DataLensSafetyError, InputContractError
from datalens_dev_mcp.api.schemas import OperationRegistry, example
from datalens_dev_mcp.cli import main
from datalens_dev_mcp.objects.sql_queries import connection

WIZARD = ("createWizardChart", "updateWizardChart", "getWizardChart")


def _current():
    doc = spec("enterprise", *WIZARD, "getCollectionContent", "getLicenses", "listCatalogs")
    models = doc["components"]["schemas"]
    cloud = OperationRegistry.load("yacloud").schemas
    for name in ("GetStructureItemsResult", "SharedEntryPermissions", "GetLicensesArgs", "LicenseType",
                 "LicenseWithLastLogin", "ListCatalogsArgs", "ListCatalogsResult"):
        models[name] = deepcopy(cloud[name])
    earlier = _previous_cloud().schemas
    for name in ("WizardV1CombinedChartLayerSchema", "WizardV1ConfigSchema"):
        models[name] = deepcopy(earlier[name])
        chart = models[name] if "oneOf" in models[name] else models[name]["properties"]["visualization"]
        opts = chart["oneOf"][0]["properties"]["shapes"]["properties"]["settings"]["properties"]
        del opts["markers"], opts["commonLineSettings"]["properties"]["markers"]
    return doc


def test_newer_enterprise_shapes_do_not_expand_the_installed_contract():
    doc = _current()
    caps = _capabilities(doc)
    assert not caps.incompatible, caps.diagnostics
    assert len(caps.registry.list()) == 6
    assert caps.registry.schemas["GetLicensesArgs"]["properties"]["limit"]["type"] == "integer"
    with pytest.raises(InputContractError):
        caps.registry.validate("getLicenses", {"limit": 1.4})
    assert caps.registry.schemas["ListCatalogsArgs"]["properties"]["filter"]["maxItems"] > 0
    charts = caps.registry.schemas["WizardV1ConfigSchema"]["properties"]["visualization"]["oneOf"]
    assert "markers" not in charts[0]["properties"]["shapes"]["properties"]["settings"]["properties"]
    assert "fill" not in charts[3]["properties"]["colors"]["properties"]["settings"]["properties"]
    assert "today-week-ago" not in str(charts[11])
    defs = doc["components"]["schemas"]
    defs["GetLicensesArgs"]["properties"]["limit"]["type"] = "string"
    shape = defs["WizardV1ConfigSchema"]["properties"]["visualization"]["oneOf"][0]["properties"]["shapes"]
    shape["properties"]["settings"]["properties"]["commonLineSettings"]["writeOnly"] = False
    assert _capabilities(doc).incompatible == {*WIZARD, "getLicenses"}


def _extension(doc, name, *, bearer=False):
    extra = spec("yacloud", name)
    if bearer:
        del extra["paths"]["/rpc/" + name]["post"]["security"]
    doc["paths"].update(extra["paths"])
    doc["components"]["schemas"].update(dependencies(list(extra["paths"].values()), extra["components"]["schemas"]))
    return doc


def test_named_compatibility_check_distinguishes_reviewed_extensions_from_unsupported_calls(
        installation, tmp_path, capsys, monkeypatch):
    shared = "updateSharedEntryAccessBindings"
    sql = ["runRawSqlQuery", *OPTIONAL]
    args = ["check-compatibility", "--enterprise-url", "https://example.invalid", "--openapi-file"]
    for doc, present, absent in [
        (_extension(_permissions_doc(), shared, bearer=True), [shared], sql),
        (_extension(export(), sql[0]), sql, [shared]),
    ]:
        path = _export(tmp_path, doc)
        assert main([*args, path, *present]) == 0
        verified = json.loads(capsys.readouterr().out)["operations"]
        assert [r["availability"] for r in verified] == ["available"] * len(present)
        assert main([*args, path, *present, *absent]) == 1
        rows = json.loads(capsys.readouterr().out)["operations"]
        assert [r["method"] for r in rows] == present + absent
        assert rows[:len(present)] == verified
        assert all(r["availability"] == "not_available_in_installation" for r in rows[len(present):])
    cfg = installation("enterprise", api_version="2").runtime.config
    monkeypatch.setattr("datalens_dev_mcp.config.DataLensConfig.from_env", lambda: cfg)
    assert main(["check-compatibility", shared]) == 2
    assert json.loads(capsys.readouterr().out)["error"] == "unknown_catalog_method"


def test_changed_extension_is_incompatible_and_only_an_unknown_route_is_unreviewed(installation, tmp_path, capsys):
    method = "runRawSqlQuery"
    doc = _extension(export(), method)
    route = doc["paths"]["/rpc/" + method]
    doc["paths"]["/rpc/runFutureSqlQuery"] = deepcopy(route)
    route["post"]["x-mcp-scope"] = "read"
    path = _export(tmp_path, doc)
    args = ["check-compatibility", "--enterprise-url", "https://example.invalid", "--openapi-file", path]
    assert main([*args, method]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["operations"][0]["compatibility"] == {"reason": "scope_changed", "path": "/x-mcp-scope"}
    assert result["unreviewed_operations"] == result["incompatible_operations"] == 1
    assert main([*args, "runFutureSqlQuery"]) == 2
    assert "runFutureSqlQuery" not in capsys.readouterr().out
    site = installation("enterprise", openapi_file=path)
    summary = site.invoke("capabilities", method=method, refresh=True)
    assert summary["new_unreviewed_methods"] == ["runFutureSqlQuery"]
    assert summary["method_check"]["availability"] == "schema_mismatch"
    assert summary["method_check"]["tool"] is None and not site.calls
    del doc["paths"]["/rpc/runFutureSqlQuery"]
    site.runtime.capabilities.apply(doc)
    assert "unreviewed_operations" not in site.runtime.capabilities.info()["compatibility_warnings"]


def test_sync_raw_sql_only_with_matching_enterprise_extension(installation, tmp_path):
    data = _extension(export(), "runRawSqlQuery")
    site = installation("enterprise", openapi_file=_export(tmp_path, data))
    prepare(site)
    result = execute(site, RAW)
    assert result["status"] == "success" and result["results"][0]["rows"] == [[1]]
    assert starts(site) == [("runRawSqlQuery", {"query": RAW["query"], "connectionId": "db"})]
    data["paths"]["/rpc/runRawSqlQuery"]["post"]["x-mcp-scope"] = "read"
    assert _capabilities(data).state("runRawSqlQuery") == "schema_mismatch"
    del data["paths"]["/rpc/runRawSqlQuery"]["post"]["x-mcp-scope"]
    assert _capabilities(data).state("runRawSqlQuery") == "schema_mismatch"


def test_reviewed_shared_role_requires_full_visibility_and_rereads_grants(installation, tmp_path):
    method = "updateSharedEntryAccessBindings"
    doc = _extension(_permissions_doc(), method, bearer=True)
    site = installation("enterprise", openapi_file=_export(tmp_path, doc))
    caps = site.runtime.capabilities
    caps.refresh(force=True)
    assert not caps.incompatible, caps.diagnostics
    site.registry = caps.registry
    claims = rights(site, entries={"source": {"view": True, "limitedView": True, "listAccessBindings": True,
                                               "updateAccessBindings": True}})
    members = []
    site.routes["listSharedEntryAccessBindings"] = {"subjectsWithBindings": members, "nextPageToken": ""}
    role = "datalens.sharedEntries.viewer"

    def update(req):
        assert req == {"entryId": "source", "deltas": [{"action": "ADD", "accessBinding": {
            "roleId": role, "subject": {"type": "group", "id": "group"}}}]}
        members.append(actor("group", role, "GROUP"))
        return {**site.sample(method), "done": True}

    site.routes[method] = update
    args = {"action": "shared_entry", "object_id": "source", "subject_type": "group", "subject_id": "group", "add_role": role}
    plan = site.invoke("access_preview", **args)
    assert plan["ok"], plan
    values = claims["entries"]["source"]["fullPermissions"]
    for key in ("view", "updateAccessBindings", "listAccessBindings"):
        values[key] = False
        assert not submit(site, plan)["ok"]
        values[key] = True
    result = submit(site, plan)
    assert result["readback_verified"] and [m for m, _ in site.calls].count(method) == 1, result
    op = doc["paths"]["/rpc/" + method]["post"]
    for key, value in (("x-mcp-scope", "read"), ("security", []), ("x-mcp-disabled", True)):
        variant = deepcopy(doc)
        variant["paths"]["/rpc/" + method]["post"][key] = value
        assert _capabilities(variant).state(method) != "available"
    del op["x-mcp-scope"]
    assert _capabilities(doc).state(method) != "available"


def test_untagged_connection_reuses_only_the_checked_installation_response(enterprise_26_10):
    site = enterprise_26_10
    raw = untagged_clickhouse()
    site.routes["getConnection"] = raw
    with pytest.raises(DataLensSafetyError, match="direct SQL"):
        connection(site.runtime, "source", execute=True)
    assert [m for m, _ in site.calls] == ["getConnection"]
    raw.update(raw_sql_level="dashsql")
    raw["options"]["allow_dashsql_usage"] = True
    perms = site.registry.get("getEntriesPermissions")["response_schema"]
    shape = site.registry.schemas[perms["$ref"].split("/")[-1]] if "$ref" in perms else perms
    entry = example(shape["additionalProperties"], site.registry.schemas)
    entry["permissions"].update(execute=True)
    site.routes["getEntriesPermissions"] = {"source": entry}
    info = connection(site.runtime, "source", execute=True)
    assert info["connector"] == "clickhouse" and info["execute_verified"] and "type" not in raw
