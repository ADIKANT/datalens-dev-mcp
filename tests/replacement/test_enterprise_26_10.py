"""Enterprise v3 contract variants built from public SDK shapes and synthetic values."""
import json
from copy import deepcopy

import httpx
import pytest
from test_enterprise_installation import config, spec
from test_enterprise_swagger import _export, enterprise_spec

from datalens_dev_mcp.api.discovery import InstallationCapabilities
from datalens_dev_mcp.api.errors import DataLensApiError
from datalens_dev_mcp.api.schemas import OperationRegistry
from datalens_dev_mcp.cli import main
from datalens_dev_mcp.config import DataLensConfig

EXCHANGE = "exchangeServiceAccountToken"


def _capabilities(doc):
    caps = InstallationCapabilities(config(DATALENS_TOKEN="synthetic"), automatic=False)
    caps.apply(doc)
    return caps


def _security_doc():
    doc = enterprise_spec(EXCHANGE, "getWorkbooksList")
    op = doc["paths"]["/rpc/" + EXCHANGE]["post"]
    op["x-mcp-disabled"] = True
    for name, body in [("Arguments", op["requestBody"]), ("Result", op["responses"]["200"])]:
        media = body["content"]["application/json"]
        doc["components"]["schemas"][name] = media["schema"]
        media["schema"] = {"$ref": "#/components/schemas/" + name}
    public = spec("yacloud", "getTenantDetails")
    tenant = public["paths"]["/rpc/getTenantDetails"]["post"]
    del tenant["security"]
    doc["paths"]["/rpc/getTenantDetails"] = {"post": tenant}
    doc["components"]["schemas"]["CurrentTenantDetails"] = public["components"]["schemas"]["CurrentTenantDetails"]
    doc["paths"]["/rpc/updateSharedEntryAccessBindings"] = deepcopy(doc["paths"]["/rpc/getWorkbooksList"])
    return doc


def test_enterprise_auth_policy_distinguishes_disabled_from_unknown_and_incompatible():
    doc = _security_doc()
    caps = _capabilities(doc)
    assert not caps.incompatible, caps.diagnostics
    assert caps.require("getTenantDetails")["authorization_scope"] == "read"
    assert caps.require("getTenantDetails")["permission_verified"] is None
    assert caps.state("updateSharedEntryAccessBindings") == "unreviewed"
    assert caps.state(EXCHANGE) == "provider_mcp_disabled"
    assert caps.diagnostic(EXCHANGE) == {"reason": "provider_mcp_disabled", "path": "/x-mcp-disabled"}
    assert caps.info()["available_operations"] == 2
    assert caps.info()["provider_disabled_operations"] == 1
    assert caps.info()["unreviewed_operations"] == 1
    assert EXCHANGE not in caps.registry.catalog()["operations"]
    with pytest.raises(DataLensApiError) as exc:
        caps.require(EXCHANGE)
    assert exc.value.dispatch_state == "not_dispatched"
    doc["components"]["schemas"]["Arguments"]["required"].append("extra")
    doc["paths"]["/rpc/getTenantDetails"]["post"]["x-mcp-scope"] = "write"
    caps.apply(doc)
    assert caps.state(EXCHANGE) == caps.state("getTenantDetails") == "schema_mismatch"
    assert caps.state("getWorkbooksList") == "available"
    assert caps.info()["provider_disabled_operations"] == 0


@pytest.mark.parametrize("drift", ["scheme", "alternative", "scope", "body", "policy"])
def test_no_loosening_of_bearer_scope_or_tenant_contract(drift):
    doc = _security_doc()
    tenant = doc["paths"]["/rpc/getTenantDetails"]["post"]
    auth = doc["paths"]["/rpc/" + EXCHANGE]["post"]
    if drift == "scheme":
        doc["components"]["securitySchemes"]["Access token"]["scheme"] = "basic"
    if drift == "alternative":
        doc["security"].append({})
    if drift == "scope":
        del tenant["x-mcp-scope"]
        auth["x-mcp-scope"] = None
    if drift == "body":
        doc["components"]["schemas"]["CurrentTenantDetails"]["properties"]["extra"] = {"type": "boolean"}
        doc["components"]["schemas"]["Result"]["properties"]["accessToken"]["type"] = "integer"
    if drift == "policy":
        tenant["x-mcp-disabled"] = True
        auth["x-mcp-disabled"] = "true"
    caps = _capabilities(doc)
    assert caps.state(EXCHANGE) == caps.state("getTenantDetails") == "schema_mismatch"


def test_explicit_enterprise_check_never_loads_credentials_or_calls_rpc(monkeypatch, capsys, tmp_path):
    doc = _security_doc()
    path = _export(tmp_path, doc)
    calls = []

    def handle(client, request):
        calls.append((request.method, request.url.path))
        assert not {"authorization", "cookie", "x-dl-org-id"}.intersection(request.headers)
        return httpx.Response(200, request=request, json=doc)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    monkeypatch.setattr(DataLensConfig, "from_env", lambda: pytest.fail("must not load connection files"))
    args = ["check-compatibility", "--enterprise-url", "http://localhost:8888/analytics"]
    assert main([*args, "--openapi-file", path, "getTenantDetails"]) == 0
    text = capsys.readouterr().out
    assert not calls and path not in text and "localhost" not in text
    assert json.loads(text)["api_version"] == "3"
    assert main([*args, "getWorkbooksList", EXCHANGE]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["operations"][1]["availability"] == "provider_mcp_disabled"
    assert result["incompatible_operations"] == 0
    assert main(["check-compatibility", "--enterprise-url", "http://example.invalid"]) == 2
    assert main(["check-compatibility", "--openapi-file", path]) == 2
    assert calls == [("GET", "/analytics/api/docs/swagger/3/json/")]


def _active_site(installation, tmp_path, doc):
    site = installation("enterprise", openapi_file=_export(tmp_path, doc))
    caps = site.http_client.capabilities = site.runtime.capabilities
    caps.refresh(force=True)
    assert caps.status == "verified" and not caps.incompatible, caps.diagnostics
    site.registry = caps.registry
    return site


def _metadata_doc():
    doc = enterprise_spec("getEntries", "getWorkbookEntries", "getEditorChart", "getReport", "getQLChart")
    defs = doc["components"]["schemas"]
    for name in ("GetEditorChartArgs", "GetQLChartArgs", "GetReportV2Args"):
        defs[name]["properties"]["includeFavorite"]["deprecated"] = True
    for name in ("GetEditorChartResult", "GetReportV2Result", "GetWorkbookEntriesEntry"):
        defs[name]["properties"]["isFavorite"]["deprecated"] = True
    defs["GetEntriesV2Result"]["properties"]["entries"]["items"]["anyOf"][1]["properties"]["isFavorite"][
        "deprecated"
    ] = True
    return doc


def test_favorite_metadata_preserves_links_and_original_response_validation(installation, tmp_path):
    from test_navigation import _file_entry

    doc = _metadata_doc()
    site = _active_site(installation, tmp_path, doc)
    row = _file_entry()
    site.routes["getEntries"] = {"entries": [row]}
    result = site.invoke("navigation", action="entries", ids=["example"])
    assert result["ok"] and "links" not in result["items"][0]
    assert site.invoke("navigation", action="entries", include_links=True)["code"] == "invalid_response"
    row["links"] = ["bad"]
    assert site.invoke("navigation", action="entries")["code"] == "invalid_response"
    schema = doc["components"]["schemas"]["GetEditorChartArgs"]
    schema["properties"]["includeFavorite"]["type"] = "string"
    caps = _capabilities(doc)
    assert caps.state("getEditorChart") == "schema_mismatch"
    assert caps.state("getQLChart") == "available"


def _permissions_doc():
    methods = ("listCollectionAccessBindings", "listWorkbookAccessBindings", "listSharedEntryAccessBindings")
    doc = enterprise_spec("getPermissionsBulk", *methods)
    modern = OperationRegistry.load("yacloud")
    defs = doc["components"]["schemas"]
    for method in methods:
        response = doc["paths"]["/rpc/" + method]["post"]["responses"]["200"]["content"]["application/json"]
        response["schema"] = modern.get(method)["response_schema"]
    for name in ["ListAccessBindingsResult", "AccessBinding", "SubjectWithBindings", "SharedEntryPermissions"]:
        defs[name] = deepcopy(modern.schemas[name])
    defs["GetPermissionsBulkResult"]["properties"]["entries"] = deepcopy(
        modern.schemas["GetPermissionsBulkResult"]["properties"]["entries"]
    )
    return doc


def test_binding_list_and_compact_permission_variant_never_supply_missing_grants(installation, tmp_path):
    doc = _permissions_doc()
    site = _active_site(installation, tmp_path, doc)
    grants = dict.fromkeys(("get", "use", "update", "delete", "listAccessBindings", "updateAccessBindings"), False)
    grants["get"] = True
    site.routes["getPermissionsBulk"] = {"entries": {"item": {"fullPermissions": grants}},
                                         "workbooks": {}, "collections": {}}
    result = site.invoke("access", action="bulk", entry_ids=["item", "missing"])
    assert result["ok"] and not result["complete"]
    assert result["entries"]["items"]["item"]["fullPermissions"] == grants
    assert result["entries"]["unverified_ids"] == ["missing"]
    site.routes["listSharedEntryAccessBindings"] = {
        "subjectsWithBindings": [{"subjectClaims": {"subType": "_system", "email": "", "sub": "system"},
                                  "accessBindings": [], "inheritedAccessBindings": []}],
        "nextPageToken": "",
    }
    listing = site.invoke("access", action="shared_entry", object_id="item")
    assert listing["items"][0]["subject_type"] == "system"
    assert all(name.startswith(("get", "list")) for name, _ in site.calls)
    defs = doc["components"]["schemas"]
    defs["SharedEntryPermissions"]["required"].remove("updateAccessBindings")
    defs["AccessBinding"]["properties"]["roleId"]["type"] = "integer"
    caps = _capabilities(doc)
    assert caps.incompatible == {name.rsplit("/", 1)[1] for name in doc["paths"]}


def _data_doc():
    doc = enterprise_spec("getConnection", "createConnection", "updateConnection",
                          "getDataset", "createDataset", "updateDataset", "validateDataset", "getChartData")
    defs = doc["components"]["schemas"]
    public = OperationRegistry.load("yacloud")
    for name in ("ConnectionCreateResponse", "ConnectionOptions", "RequiredParameterInfo", "QueryTypeInfo",
                 "DatasetCreate", "DatasetRead", "ComponentError", "DatasetUpdate"):
        defs[name] = deepcopy(public.schemas[name])
    response = doc["paths"]["/rpc/createConnection"]["post"]["responses"]["200"]["content"]["application/json"]
    response["schema"] = public.get("createConnection")["response_schema"]
    kinds = ["clickhouse", "mysql", "postgres", "starrocks", "trino", "ydb"]
    for union, suffix in [("ConnectionCreate", ""), ("ConnectionRead", "1"), ("ConnectionUpdate", "2")]:
        refs = {kind: "#/components/schemas/" + kind + suffix for kind in kinds}
        if union == "ConnectionUpdate":
            defs[union] = {"anyOf": [{"$ref": v} for v in reversed(list(refs.values()))]}
        else:
            defs[union]["discriminator"]["mapping"] = refs
            defs[union]["oneOf"] = [{"$ref": v} for v in refs.values()]
        for kind in kinds:
            key = kind + suffix
            donor = "mysql" + suffix if kind == "starrocks" else key
            model = defs[key] = deepcopy(public.schemas[donor])
            fields = model["properties"]
            for field in list(fields):
                if field.startswith(("connection_manager_", "mdb_", "dlp_managed_")) or field in {
                    "mode", "variant", "cloud_id", "folder_id", "service_account_id", "delegation_is_set",
                    "cluster_entry_id", "form_fill_mode",
                }:
                    del fields[field]
            if kind == "ydb":
                fields["ssl_enable"]["default"] = "off"
            if kind in {"mysql", "postgres", "starrocks", "trino"}:
                fields["username"]["type"] = "string"
            if kind in {"mysql", "postgres"}:
                fields["password"]["type"] = "string"
            if kind == "trino":
                fields["auth_type"] = {"type": "string", "enum": [
                    "certificate", "header", "jwt", "kerberos", "none", "oauth2", "password",
                ]}
                fields["host"] = {"type": "string"}
                fields["port"] = {"type": "integer"}
            if kind == "starrocks":
                del fields["enforce_collate"]
                fields["listing_sources"] = {"type": "string", "enum": ["off", "on"], "default": "on"}
                if suffix != "2":
                    fields["type"]["const"] = "starrocks"
            if suffix != "2":
                required = {
                    "clickhouse": ["host", "name", "port"],
                    "starrocks": ["host", "name", "port", "username"],
                    "trino": ["auth_type", "host", "listing_sources", "name", "port", "username"],
                    "ydb": ["db_name", "host", "name", "port"],
                }.get(kind, ["host", "name", "password", "port", "username"])
                model["required"] = [*required, "options" if suffix == "1" else "type"]
    del defs["DatasetContentInternal"]["properties"]["rls"]
    for union, suffix in [("DataSource", "1"), ("DataSourceStrict", "")]:
        defs["STARROCKS_TABLE" + suffix] = deepcopy(defs["PG_TABLE" + suffix])
        defs["STARROCKS_TABLE" + suffix]["properties"]["source_type"]["const"] = "STARROCKS_TABLE"
        refs = {kind: "#/components/schemas/" + kind + suffix for kind in ("CH_TABLE", "CH_SUBSELECT", "STARROCKS_TABLE", "YDB_TABLE")}
        defs[union]["discriminator"]["mapping"] = refs
        defs[union]["oneOf"] = [{"$ref": v} for v in refs.values()]
    defs["CompatConnectionTypeListItem"]["properties"]["conn_type"] = {
        "type": "string", "enum": sorted([*kinds, "unknown"]),
    }
    defs["CompatSourceTypeListItem"]["properties"]["source_type"] = {"type": "string", "enum": sorted(refs)}
    return doc


@pytest.mark.parametrize("family", ["Connection", "Dataset"])
def test_modern_enterprise_saved_state_and_minimal_patch(enterprise_26_10, monkeypatch, family):
    from test_public_provider_writes import _assert_success, _draft, _stub

    site = enterprise_26_10
    for create in (True, False):
        site.calls.clear()
        _stub(site, family, create, monkeypatch)
        if create:
            result = site.invoke("object_create", drafts=[_draft(family)], destination={"workbook_id": "book"},
                                 operation_id="create")
            method = "create" + family
        else:
            change = ({"object_type": "connection", "object_id": "connection", "patch": {"host": "other.invalid"}}
                      if family == "Connection" else
                      {"object_type": "dataset", "object_id": "dataset", "expected_revision": "saved",
                       "patch": {"dataset": {"description": "Changed"}}})
            result = site.invoke("object_update", changes=[change], operation_id="update")
            method = "update" + family
        _assert_success(site, result, method)
        calls = [name for name, _ in site.calls]
        assert "get" + family in calls[calls.index(method) + 1:]
        if method == "updateConnection":
            assert dict(site.calls)[method]["data"] == {"host": "other.invalid"}


def test_enterprise_local_connectors_keep_tls_and_discriminator_guards():
    from datalens_dev_mcp.api.connections import connection_parameters, connection_update_fields
    from datalens_dev_mcp.api.errors import InputContractError

    doc = _data_doc()
    caps = _capabilities(doc)
    assert not caps.incompatible, caps.diagnostics
    inputs = {"type": "ydb", "parameters": {"db_name": "example", "host": "ydb.invalid", "port": 2135}}
    with pytest.raises(InputContractError, match="ssl_enable"):
        connection_parameters(inputs, "db", caps.registry)
    inputs["parameters"]["ssl_enable"] = "on"
    assert connection_parameters(inputs, "db", caps.registry)["ssl_enable"] == "on"
    base = {"host": "example.invalid", "username": "reader", "port": 9040}
    assert connection_parameters({"type": "starrocks", "parameters": base}, "db", caps.registry)["port"] == 9040
    with pytest.raises(InputContractError, match="password"):
        connection_parameters({"type": "mysql", "parameters": base}, "db", caps.registry)
    with pytest.raises(InputContractError, match="auth_type"):
        connection_parameters({"type": "trino", "parameters": {**base, "listing_sources": "on"}}, "db", caps.registry)
    current = {"type": "clickhouse", "id": "source", "host": "old.invalid"}
    with pytest.raises(InputContractError):
        connection_update_fields(current, {**current, "ssl_enable": "off"}, caps.registry)
    definitions = doc["components"]["schemas"]
    definitions["ConnectionUpdate"]["anyOf"].append({"$ref": "#/components/schemas/ydb2"})
    definitions["ConnectionRead"]["discriminator"]["mapping"]["clickhouse"] = "#/components/schemas/ydb1"
    definitions["ydb"]["properties"]["ssl_enable"]["default"] = "unsupported"
    definitions["STARROCKS_TABLE"]["properties"]["source_type"]["const"] = "OTHER"
    caps.apply(doc)
    for method in ["getConnection", "createConnection", "updateConnection", "getDataset", "validateDataset"]:
        assert caps.state(method) == "schema_mismatch"
    assert caps.state("getChartData") == "available"


def _parameter_dataset():
    from test_public_provider_objects import _dataset

    row = _dataset()
    row["dataset"]["result_schema"].append({
        "guid": "period", "title": "private-heading", "type": "DIMENSION", "calc_mode": "parameter",
        "data_type": "string", "default_value": "private-default", "valid": True,
    })
    return row


def _secured_dataset():
    row = _parameter_dataset()
    row["dataset"].update(rls={}, rls2={"field": [
        {"subject": {"subject_id": "private-group", "subject_type": "group"}, "allowed_value": "private-rule"}
    ]})
    return row


def test_verified_dataset_round_trip_preserves_policies_and_both_revisions(enterprise_26_10):
    from datalens_dev_mcp.api.errors import InputContractError
    from datalens_dev_mcp.dataset.contracts import validate_provider_dataset

    site = enterprise_26_10
    row = site.routes["getDataset"] = _secured_dataset()
    row["dataset"]["template_enabled"] = True
    row["dataset"]["result_schema"][1].update(
        cast="string", template_enabled=True, default_value="full",
        value_constraint={"type": "regex", "pattern": "^(full|day|week)$"},
    )
    original = deepcopy(row)
    with pytest.raises(InputContractError):
        site.registry.validate("validateDataset", {"datasetId": row["id"], "data": {"dataset": row["dataset"]}})
    expected = deepcopy(row["dataset"])
    del expected["rls"]
    site.routes["validateDataset"] = deepcopy(row)
    read = site.invoke("object_get", object_type="dataset", object_id="dataset")
    assert read["object"] == original
    checked = site.invoke("dataset_validate", dataset_id="dataset", provider=True, include_provider_state=True)
    assert checked["ok"] and checked["validated_dataset"] == original["dataset"]
    assert dict(site.calls)["validateDataset"] == {
        "datasetId": "dataset", "workbookId": "book", "data": {"dataset": expected},
    }
    candidate = {"identity": read["identity"], "object": {**read["object"], "dataset": checked["validated_dataset"]}}
    repeated = validate_provider_dataset(site.runtime.api, candidate, refresh_source_ids=["source"])
    assert repeated["ok"] and "private-" not in str(repeated)
    assert site.calls[-1][1]["workbookId"] == "book"
    assert site.calls[-1][1]["data"] == {
        "dataset": expected, "updates": [{"action": "refresh_source", "source": {"id": "source", "force_update_fields": False}}],
    }
    assert checked["validated_dataset"] == original["dataset"] and row == original

    def update(payload):
        data = payload["data"]
        row["dataset"] = deepcopy(data["dataset"])
        row["dataset"]["revision_id"] = "inner-" + data["mode"]
        row["savedId"] = row["revId"] = "outer-" + data["mode"]
        if data["mode"] == "publish":
            row["publishedId"] = row["revId"]
            row["dataset"]["rls"] = {}
        return row

    site.routes["updateDataset"] = update
    for mode in ("save", "publish"):
        # One read returns the empty placeholder, another omits it.
        revision = row["savedId"]
        expected["revision_id"] = row["dataset"]["revision_id"]
        expected["description"] = mode
        patch = {**checked["validated_dataset"], "description": mode} if mode == "save" else {"description": mode}
        result = site.invoke("object_update", delivery_mode=mode, operation_id=mode, changes=[{
            "object_type": "dataset", "object_id": row["id"], "expected_revision": revision, "patch": {"dataset": patch},
        }])
        assert result["ok"] and result["results"][0]["write_verified"], result
        assert dict(site.calls)["updateDataset"] == {
            "datasetId": "dataset", "workbookId": "book", "data": {"mode": mode, "dataset": expected},
        }
        assert result["results"][0]["observed_revision"] == "outer-" + mode
        if mode == "save":
            assert row["publishedId"] == "published"
            row["dataset"]["rls"] = {}
    assert row["publishedId"] == "outer-publish"
    assert [m for m, _ in site.calls].count("updateDataset") == 2


@pytest.mark.parametrize("legacy", [{"field": "private-policy"}, None, False, [], ""])
def test_unknown_legacy_policy_stops_before_validation_or_write(enterprise_26_10, legacy):
    site = enterprise_26_10
    row = site.routes["getDataset"] = _secured_dataset()
    row["dataset"]["rls"] = deepcopy(legacy)
    validation = site.invoke("dataset_validate", dataset_id="dataset", provider=True)
    assert not validation["ok"] and validation["dispatch_state"] == "not_dispatched"
    assert "private-" not in str(validation) and "rls" in validation["error"]
    result = site.invoke("object_update", delivery_mode="publish", operation_id="publish", changes=[{
        "object_type": "dataset", "object_id": "dataset", "expected_revision": "saved",
        "patch": {"dataset": {"description": "Changed"}},
    }])
    item = result["results"][0]
    assert not result["ok"] and item["dispatch_state"] == "not_dispatched"
    assert "private-" not in item["error"] and "rls" in item["error"]
    assert row["dataset"]["rls"] == legacy and {m for m, _ in site.calls} == {"getDataset"}


@pytest.mark.parametrize("changed", ["missing", "extended", "legacy"])
def test_dataset_publish_detects_rule_drift_after_a_description_edit(enterprise_26_10, changed):
    site = enterprise_26_10
    row = site.routes["getDataset"] = _secured_dataset()
    if changed == "legacy":
        del row["dataset"]["rls"]

    def publish(payload):
        row["savedId"] = row["publishedId"] = row["revId"] = "next"
        row["dataset"] = deepcopy(payload["data"]["dataset"])
        if changed == "missing":
            del row["dataset"]["rls2"]
        elif changed == "extended":
            row["dataset"]["rls2"]["extra"] = deepcopy(row["dataset"]["rls2"]["field"])
        else:
            row["dataset"]["rls"] = {"field": "private-rule"}
        return row

    site.routes["updateDataset"] = publish
    result = site.invoke("object_update", delivery_mode="publish", operation_id="publish", changes=[{
        "object_type": "dataset", "object_id": "dataset", "expected_revision": "saved",
        "patch": {"dataset": {"description": "Changed"}},
    }])
    item = result["results"][0]
    assert not result["ok"] and item["code"] == "readback_mismatch"
    assert item["verification_checks"]["revision"] and not item["verification_checks"]["content"]
    field = "rls" if changed == "legacy" else "rls2"
    assert item["readback_diff"][0]["path"] == f"/dataset/{field}"
    assert "private-" not in str(result) and [m for m, _ in site.calls].count("updateDataset") == 1


def test_new_legacy_rules_on_fresh_fetch_cannot_be_replaced_with_empty_state(enterprise_26_10):
    site = enterprise_26_10
    row = _secured_dataset()
    fresh = deepcopy(row)
    fresh["dataset"]["rls"] = {"field": "private-policy"}
    reads = iter([row, fresh])
    site.routes["getDataset"] = lambda payload: next(reads)
    result = site.invoke("object_update", operation_id="save", changes=[{
        "object_type": "dataset", "object_id": "dataset", "expected_revision": "saved",
        "patch": {"dataset": {"description": "Changed"}},
    }])
    assert not result["ok"] and result["results"][0]["dispatch_state"] == "not_dispatched"
    assert [m for m, _ in site.calls] == ["getDataset", "getDataset"] and "private-" not in str(result)


def test_declared_legacy_policy_is_still_sent_unchanged(installation, tmp_path):
    site = _active_site(installation, tmp_path, enterprise_spec("getDataset", "validateDataset"))
    row = site.routes["getDataset"] = site.routes["validateDataset"] = _secured_dataset()
    for policy in ({}, {"field": "private-policy"}):
        row["dataset"]["rls"] = deepcopy(policy)
        result = site.invoke("dataset_validate", dataset_id="dataset", provider=True)
        assert result["ok"] and "private-" not in str(result)
        assert site.calls[-1][1]["data"]["dataset"]["rls"] == policy


@pytest.mark.parametrize("typed", [True, False])
def test_dataset_creation_does_not_discard_legacy_rules(enterprise_26_10, monkeypatch, typed):
    from test_public_provider_writes import _draft, _stub

    site = enterprise_26_10
    _stub(site, "Dataset", True, monkeypatch)
    validate = site.routes["validateDataset"]
    rules = _secured_dataset()["dataset"]["rls2"]

    def with_rules(payload):
        row = validate(payload)
        row["dataset"].update(rls=deepcopy(legacy), rls2=deepcopy(rules))
        return row

    site.routes["validateDataset"] = with_rules
    for operation, legacy in [("blocked", {"field": "private-policy"}), ("permitted", {})]:
        site.calls.clear()
        draft = _draft("Dataset")
        if not typed:
            del draft["dataset"]
            draft["snapshot"] = _secured_dataset()
            draft["snapshot"]["dataset"]["rls"] = deepcopy(legacy)
        drafts = [draft]
        if legacy and not typed:
            # Preflight an unsafe import before creating even an earlier valid draft.
            drafts.insert(0, {**_draft("Dataset"), "client_ref": "first", "name": "First"})
        result = site.invoke("object_create", drafts=drafts, destination={"workbook_id": "book"}, operation_id=operation)
        if legacy:
            assert not result["ok"] and "createDataset" not in dict(site.calls)
            assert "private-" not in result["results"][-1]["error"]
        else:
            assert result["ok"], result
            if typed:
                assert dict(site.calls)["validateDataset"]["workbookId"] == "book"
            assert dict(site.calls)["createDataset"]["workbook_id"] == "book"
            content = dict(site.calls)["createDataset"]["dataset"]
            assert content["rls2"] == rules and "rls" not in content and "revision_id" not in content


def test_validate_parameter_dataset_separates_invalid_from_missing_evidence(enterprise_26_10):
    from datalens_dev_mcp.server import call_tool

    site = enterprise_26_10
    site.routes["getDataset"] = _parameter_dataset()
    validated = site.routes["validateDataset"] = _parameter_dataset()
    state = validated["dataset"]
    args = {"dataset_id": "dataset", "provider": True}
    good = call_tool("dl_dataset_validate", args)
    assert not good["isError"] and good["structuredContent"]["validation"]["status"] == "valid"
    assert "private-" not in str(good)
    assert dict(site.calls)["validateDataset"]["data"]["dataset"]["result_schema"][1]["default_value"] == "private-default"
    state["component_errors"]["items"] = [{
        "type": "field", "id": "private-id", "errors": [
            {"code": "ERR.DS_API.FORMULA.PARSE", "level": "error", "message": "private-message",
             "details": {"query": "private-query"}},
            {"code": "private-value", "message": "private-details"},
        ],
    }]
    invalid = call_tool("dl_dataset_validate", args)
    detail = invalid["structuredContent"]
    assert invalid["isError"] and detail["status"] == "dataset_invalid"
    assert detail["validation"]["error_count"] == 2
    assert detail["validation"]["error_codes"] == ["ERR.DS_API.FORMULA.PARSE"]
    assert detail["persisted"] is False and detail["provider_writes"] == 0
    assert "private-" not in str(invalid)
    del state["component_errors"]
    incomplete = call_tool("dl_dataset_validate", args)
    assert incomplete["isError"] and incomplete["structuredContent"]["status"] == "dataset_validation_unverified"
    assert "private-" not in str(incomplete)
    assert [name for name, _ in site.calls] == ["getDataset", "validateDataset"] * 3


@pytest.mark.parametrize("status,code,expected", [
    (422, "ERR.DS_API.FORMULA.PARSE", "ERR.DS_API.FORMULA.PARSE"),
    (400, "private-marker", None),
    (403, "ERR.DS_API.FORMULA.PARSE", None),
])
def test_validate_rejections_preserve_safe_metadata_only(enterprise_26_10, monkeypatch, status, code, expected):
    from io import BytesIO
    from urllib.error import HTTPError

    from datalens_dev_mcp.api.client import HttpJsonTransport
    from datalens_dev_mcp.server import call_tool

    site = enterprise_26_10
    site.routes["getDataset"] = _parameter_dataset()
    site.runtime.api.transport = HttpJsonTransport(site.config.base_url, 5, config=site.config,
                                                  capabilities=site.runtime.capabilities)
    attempts = []

    def reject(request, **kwargs):
        assert request.get_header("X-dl-api-version") == "3"
        assert request.full_url.endswith("/rpc/validateDataset")
        attempts.append(request)
        body = {"code": code, "message": "private-explanation", "details": {"sql": "private-query"}}
        raise HTTPError(request.full_url, status, "denied", {"x-request-id": "example"}, BytesIO(json.dumps(body).encode()))

    monkeypatch.setattr("datalens_dev_mcp.api.client.request.urlopen", reject)
    result = call_tool("dl_dataset_validate", {"dataset_id": "dataset", "provider": True})
    row = result["structuredContent"]
    assert result["isError"] and row["request_id"] == "example" and row["http_status"] == status
    assert row["code"] == ("permission_denied" if status == 403 else "provider_rejected")
    assert row.get("provider_code") == expected and row["validation"]["status"] == "unverified"
    assert row["provider_writes"] == 0 and len(attempts) == 1 and "private-" not in str(result)


def test_enterprise_chart_timing_uses_supported_selection_only(enterprise_26_10, monkeypatch):
    from datalens_dev_mcp.server import call_tool

    site = enterprise_26_10
    monkeypatch.setattr("datalens_dev_mcp.api.evidence.scoped_result", lambda *_: pytest.fail("unexpected file"))
    support = site.invoke("capabilities", method="getChartData", include_features=True)
    assert support["features"]["getChartData"] == ["chartId", "params"]
    args = {"chart_id": "chart", "params": {"period": "private-period"}, "timing_only": True}
    for option, value, field in [("branch", "saved", "branch"), ("branch", "published", "branch"),
                                 ("revision_id", "private-revision", "revId")]:
        unsupported = call_tool("dl_chart_data", {**args, option: value})
        assert unsupported["isError"] and not site.calls and "private-" not in str(unsupported)
        info = unsupported["structuredContent"]
        assert info["code"] == "schema_mismatch" and info["dispatch_state"] == "not_dispatched"
        assert info["method"] == "getChartData" and option in info["next_action"]
        assert info["compatibility"] == {"reason": "unsupported_revision_selector",
                                         "path": "/request_schema/properties/" + field}
        assert not {"elapsed_ms", "failed_after_ms", "error", "results"} & info.keys()
    site.routes["getChartData"] = {"chartType": "editor", "results": [
        {"schema": [{"name": "private-field"}], "rows": [["private-value"]]},
    ]}
    passed = call_tool("dl_chart_data", args)
    info = passed["structuredContent"]
    assert info["ok"] and info["elapsed_ms"] >= 0 and not info["values_verified"]
    assert info["revision_selection"] == "provider_default" and info["branch"] is info["revision_id"] is None
    assert not info["visual_verified"] and "private-" not in str(passed)
    assert site.calls == [("getChartData", {"chartId": "chart", "params": args["params"]})]
    assert info["has_params"] is True and info["sql_query_count_verified"] is False
    # Omission and an empty override are distinct wire shapes with no effective
    # parameters. Neither the table count nor the API call count is a SQL count.
    site.routes["getChartData"]["results"] *= 2
    for extra in ({}, {"params": {}}):
        default = call_tool("dl_chart_data", {"chart_id": "chart", "timing_only": True, **extra})
        baseline = default["structuredContent"]
        assert baseline["ok"] and baseline["has_params"] is False
        assert baseline["sql_query_count_verified"] is False and "private-" not in str(default)
        assert site.calls[-1] == ("getChartData", {"chartId": "chart", **extra})
    site.routes["getChartData"] = DataLensApiError(
        "private-error", method="getChartData", response_received=True, http_status=422,
        provider_diagnostics={"sql": "private-sql"},
    )
    failed = call_tool("dl_chart_data", args)
    info = failed["structuredContent"]
    assert failed["isError"] and info["failed_after_ms"] >= 0 and "elapsed_ms" not in info
    assert info["has_params"] is True and info["sql_query_count_verified"] is False
    assert len(site.calls) == 4 and "private-" not in str(failed)


def test_credential_exchange_stays_out_of_mcp_dispatch(monkeypatch):
    import jwt

    from datalens_dev_mcp import server
    from datalens_dev_mcp.api import catalog
    from datalens_dev_mcp.api.runtime import DataLensRuntime

    doc = _security_doc()
    calls, tokens = [], []
    monkeypatch.setattr(DataLensConfig, "service_credentials", lambda _: {
        "service_account_id": "synthetic", "id": "test", "private_key": "unused",
    })
    monkeypatch.setattr(jwt, "encode", lambda *args, **kwargs: "test-assertion")
    runtime = DataLensRuntime(config(DATALENS_SERVICE_ACCOUNT_KEY_FILE="unused"))
    monkeypatch.setattr(server, "get_runtime", lambda: runtime)
    monkeypatch.setattr(catalog, "current_capabilities", lambda: runtime.capabilities)

    def respond(transport, request):
        assert "authorization" not in request.headers
        calls.append(request.url.path.rsplit("/", 1)[-1] or "swagger")
        if request.method == "GET":
            assert request.url.path == "/analytics/api/docs/swagger/3/json/"
            return httpx.Response(200, json=doc)
        assert request.method == "POST" and request.url.path == "/analytics/rpc/" + EXCHANGE
        assert request.headers["x-dl-api-version"] == "3" and json.loads(request.content) == {"saToken": "test-assertion"}
        tokens.append("synthetic-" + str(len(tokens) + 1))
        return httpx.Response(200, json={"accessToken": tokens[-1]})

    def probe(method, body, headers, **kwargs):
        assert headers["authorization"] == "Bearer " + tokens[-1]
        assert body == {"pageSize": 1} and "x-dl-org-id" not in headers
        calls.append(method)
        return {"workbooks": []}

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", respond)
    monkeypatch.setattr(runtime.api.transport, "call", probe)
    try:
        check = server.dl_auth_check()
        assert check["status"] == "healthy", check
        assert runtime.sdk._credential.get_headers() == {"Authorization": "Bearer synthetic-1"}
        assert server.dl_auth_check()["ok"]
        renewed = server.dl_auth_refresh(allow_browser=False)
        assert renewed["ok"] and renewed["token_exposed"] is False
        assert not any(s in repr([check, renewed]) for s in ("synthetic-", "test-assertion", "unused"))
        method = server.dl_method_schema(EXCHANGE)["operation"]
        assert method["execution_blocked"] and method["credential_provider_only"] and method["tool"] is None
        assert method["installation_available"] is False
        assert not server.dl_capabilities(method=EXCHANGE, available=True)["operations"]
        rejected = server.call_tool("dl_auth_refresh", {"saToken": "agent-input"})
        assert rejected["isError"] and rejected["structuredContent"]["status"] == "input_error"
        row, = server.dl_capabilities(method=EXCHANGE)["operations"]
        assert row["availability"] == "provider_mcp_disabled" and row["tool"] is None
        assert row["credential_provider_only"] and row["permission_verified"] is None
        for direct in (runtime.api.read, runtime.api.write):
            with pytest.raises(DataLensApiError) as exc:
                direct(EXCHANGE, {"saToken": "agent-input"})
            assert exc.value.remote_code == "provider_mcp_disabled" and exc.value.dispatch_state == "not_dispatched"
        assert calls == ["swagger", EXCHANGE, "getWorkbooksList", "getWorkbooksList", EXCHANGE, "getWorkbooksList"]
        doc["paths"]["/rpc/getWorkbooksList"]["post"]["security"] = []
        runtime.capabilities.refresh(force=True)
        with pytest.raises(DataLensApiError) as exc:
            runtime.refresh_and_probe()
        assert exc.value.remote_code == "schema_mismatch"
        assert calls[-1] == "swagger" and len(tokens) == 2
    finally:
        runtime.close()


@pytest.mark.parametrize("drift", ["account", "alias", "header", "security", "scope", "response", "malformed"])
def test_invalid_exchange_never_reaches_the_credential_provider(monkeypatch, tmp_path, drift):
    from datalens_dev_mcp.api.runtime import DataLensRuntime

    doc = _security_doc()
    op = doc["paths"]["/rpc/" + EXCHANGE]["post"]
    if drift == "account":
        doc["components"]["schemas"]["Arguments"]["required"].append("other")
    elif drift == "alias":
        op["operationId"] = "unrelated"
    elif drift == "header":
        op["parameters"][0]["schema"]["const"] = "4"
    elif drift == "security":
        op["security"] = [{"Access token": []}, {}]
    elif drift == "scope":
        op["x-mcp-scope"] = "read"
    elif drift == "response":
        doc["components"]["schemas"]["Result"]["properties"]["accessToken"]["type"] = "integer"
    else:
        doc["paths"]["/rpc/" + EXCHANGE] = {}
    monkeypatch.setattr(DataLensConfig, "service_credentials", lambda _: {"service_account_id": "synthetic"})
    cfg = config(DATALENS_SERVICE_ACCOUNT_KEY_FILE="unused", DATALENS_OPENAPI_FILE=_export(tmp_path, doc))
    runtime = DataLensRuntime(cfg)
    monkeypatch.setattr(runtime.credential, "_exchange", lambda *args: pytest.fail("unexpected exchange"))
    try:
        for call in (runtime.refresh_and_probe, runtime.probe_auth, runtime.credential.get_headers):
            with pytest.raises(DataLensApiError) as exc:
                call()
            assert exc.value.remote_code == "schema_mismatch"
            assert exc.value.dispatch_state == "not_dispatched"
        assert runtime.capabilities.state("getWorkbooksList") == "available"
    finally:
        runtime.close()


def test_old_workbook_installation_never_substitutes_a_dataset_query_for_chart_timing(installation, tmp_path):
    from test_v3_variants import local_spec

    site = _active_site(installation, tmp_path, local_spec())
    result = site.invoke("chart_data", chart_id="chart", timing_only=True)
    assert result["code"] == "not_available_in_installation"
    assert result["dispatch_state"] == "not_dispatched"
    assert "elapsed_ms" not in result and "failed_after_ms" not in result
    assert site.runtime.capabilities.state("runSqlQuery") == "not_available_in_installation"
    assert not site.calls


def test_chart_timing_requires_installed_raw_result_contract_and_keeps_revision(installation, tmp_path):
    from datalens_dev_mcp.server import call_tool

    doc = enterprise_spec("getChartData")
    site = _active_site(installation, tmp_path, doc)
    data = {"chartType": "editor", "results": [{"rawData": {"data": {"series": ["private-value"]}}}]}
    site.routes["getChartData"] = data
    args = {"chart_id": "chart", "timing_only": True}
    denied = call_tool("dl_chart_data", args)
    assert denied["isError"] and denied["structuredContent"]["code"] == "invalid_response"
    assert "private-" not in str(denied)
    public = OperationRegistry.load("yacloud")
    for name in ("GetChartDataArgs", "GetEditorChartDataResult"):
        doc["components"]["schemas"][name] = deepcopy(public.schemas[name])
    site = _active_site(installation, tmp_path, doc)
    site.routes["getChartData"] = data
    reply = call_tool("dl_chart_data", {**args, "revision_id": "exact"})
    assert not reply["isError"] and reply["structuredContent"]["values_verified"] is False
    assert "private-" not in str(reply)
    assert site.calls == [("getChartData", {"chartId": "chart", "revId": "exact"})]
    conflict = call_tool("dl_chart_data", {**args, "revision_id": "exact", "branch": "published"})
    assert conflict["isError"] and len(site.calls) == 1
    variants = doc["components"]["schemas"]["GetEditorChartDataResult"]["properties"]["results"]["items"]["anyOf"]
    variants.append({})
    assert _capabilities(doc).state("getChartData") == "schema_mismatch"


@pytest.mark.parametrize("code,reason", [
    ("CHART_RAW_DATA_REQUIRED", "Editor.setRawData"),
    ("UNSUPPORTED_CHART_DATA_VISUALIZATION", "visualization"),
    ("ERR.DB.PERMISSION", None),
])
def test_chart_export_restriction_is_distinct_from_source_failure(enterprise_26_10, monkeypatch, code, reason):
    from io import BytesIO
    from urllib.error import HTTPError

    from datalens_dev_mcp.api.client import HttpJsonTransport
    from datalens_dev_mcp.server import call_tool

    site = enterprise_26_10
    site.runtime.api.transport = HttpJsonTransport(site.config.base_url, 5, config=site.config,
                                                  capabilities=site.runtime.capabilities)
    calls = []

    def reject(request, **kwargs):
        assert request.full_url.endswith("/rpc/getChartData")
        calls.append(json.loads(request.data))
        body = {"code": code, "message": "private-sql", "details": {"query": "private-value"}}
        if not reason:
            body["details"]["sources"] = [{"code": code, "status": 403, "message": "private-source"}]
        raise HTTPError(request.full_url, 422, "private-error", {"x-request-id": "example"},
                        BytesIO(json.dumps(body).encode()))

    monkeypatch.setattr("datalens_dev_mcp.api.client.request.urlopen", reject)
    monkeypatch.setattr("datalens_dev_mcp.api.evidence.scoped_result", lambda *_: pytest.fail("unexpected file"))
    for timing in (False, True):
        result = call_tool("dl_chart_data", {"chart_id": "example", "params": {"value": "private-input"},
                                             "timing_only": timing})
        info = result["structuredContent"]
        assert result["isError"] and info["http_status"] == 422 and info["request_id"] == "example"
        assert "private-" not in str(result) and not {"results", "elapsed_ms", "artifact"} & info.keys()
        if reason:
            assert info["code"] == "chart_data_unsupported" and info["provider_code"] == code
            assert reason in info["next_action"] and "browser" in info["next_action"]
            assert not info["visual_verified"] and not info["values_verified"]
        else:
            assert info["code"] == "source_error"
            if timing:
                assert "ERR.DB.PERMISSION" not in str(result)
        if timing:
            assert info["failed_after_ms"] >= 0 and not {"error", "provider_diagnostics"} & info.keys()
    assert calls == [{"chartId": "example", "params": {"value": "private-input"}}] * 2


@pytest.mark.parametrize("method,status,code,details", [
    ("getDatasetData", 422, "CHART_RAW_DATA_REQUIRED", {}),
    ("getChartData", 400, "CHART_RAW_DATA_REQUIRED", {}),
    ("getChartData", 422, "UNSUPPORTED_CHART_DATA_VISUALIZATION_OTHER", {}),
    ("getChartData", 422, "UNSUPPORTED_CHART_DATA_VISUALIZATION", {"sources": [{"code": "ERR.SQL"}]}),
    ("getChartData", 422, "CHART_RAW_DATA_REQUIRED", {"sources": {"message": "private-error"}}),
])
def test_export_limit_classification_is_specific_to_a_clear_chart_rejection(method, status, code, details):
    from datalens_dev_mcp.api.client import _data_failure
    from datalens_dev_mcp.api.evidence import chart_timing_failure

    failure = _data_failure({"code": code, "details": details}, method, status, {})
    result = chart_timing_failure(failure)
    assert result["code"] == "source_error" and "provider_code" not in result
    assert "private-error" not in str(result)
