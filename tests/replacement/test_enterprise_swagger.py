"""The Enterprise wire contract is independent of Cloud catalog annotations."""

import json
from copy import deepcopy

import httpx
import pytest
from test_enterprise_installation import config, key_file, spec
from test_public_provider_objects import _install
from test_public_provider_writes import _assert_success, _draft, _stub

from datalens_dev_mcp.api.discovery import InstallationCapabilities
from datalens_dev_mcp.api.errors import DataLensApiError, error_response
from datalens_dev_mcp.api.policy import OBJECTS
from datalens_dev_mcp.api.schemas import OperationRegistry

READ = ("getWorkbooksList", "getWorkbook")
WRITE = ("createEditorChart", "updateEditorChart", "createDashboard", "updateDashboard")
METHODS = (*READ, "createWorkbook", "createDataset", "getEditorChart", "getDashboard", *WRITE)


def enterprise_spec(*methods, bearer=True, omit_scope=True):
    doc = spec("enterprise", *(methods or METHODS))
    if bearer:
        doc["security"] = [{"Access token": []}]
        doc["components"]["securitySchemes"] = {"Access token": {"type": "http", "scheme": "bearer"}}
    for path in doc["paths"].values():
        op = path["post"]
        if bearer:
            del op["security"]
        if omit_scope:
            del op["x-mcp-scope"]
    return doc


def _export(tmp_path, doc):
    path = tmp_path / "schema.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return str(path)


@pytest.mark.parametrize("bearer,omit_scope", [(True, False), (False, True), (True, True)])
def test_reviewed_enterprise_operations_survive_presentation_differences(bearer, omit_scope):
    reviewed = OperationRegistry.load("enterprise")
    doc = enterprise_spec(bearer=bearer, omit_scope=omit_scope)
    caps = InstallationCapabilities(config(DATALENS_TOKEN="synthetic"), automatic=False)
    caps.apply(doc)
    assert caps.info()["available_operations"] == len(METHODS)
    for name in METHODS:
        op = caps.require(name)
        for field in ("authorization_scope", "readonly", "effect", "tool", "experimental"):
            assert op[field] == reviewed.get(name)[field]
        assert op["permission_verified"] is None
    assert caps.state("deleteWorkbook") == "not_available_in_installation"


def test_access_probe_then_workbook_read(installation, monkeypatch, tmp_path):
    path = tmp_path / "key.json"
    key_file(path)
    site = installation("enterprise", service_account_key_file=str(path),
                        openapi_file=_export(tmp_path, enterprise_spec(*READ)))
    site.http_client.capabilities = site.runtime.capabilities
    exchanges = []

    def exchange(url, **kwargs):
        exchanges.append(url)
        assert url.endswith("/bi/rpc/exchangeServiceAccountToken")
        return httpx.Response(200, request=httpx.Request("POST", url), json={"accessToken": "synthetic"})

    monkeypatch.setattr(httpx, "post", exchange)
    site.routes["getWorkbooksList"] = {"workbooks": []}
    _install(site, "Workbook")
    result = site.invoke("auth_check")
    assert result["status"] == "healthy", result
    assert site.calls == [("getWorkbooksList", {"pageSize": 1})]
    assert site.invoke("object_get", object_type="workbook", object_id="workbook")["ok"]
    assert site.calls[-1] == ("getWorkbook", {"workbookId": "workbook", "includePermissionsInfo": True})
    assert len(exchanges) == 1


def _save(site, family, creating, monkeypatch):
    _stub(site, family, creating, monkeypatch)
    if creating:
        result = site.invoke("object_create", drafts=[_draft(family)], destination={"workbook_id": "book"},
                             operation_id="create")
    else:
        patch = ({"entry": {"annotation": {"description": "Changed"}}} if family == "Dashboard"
                 else {"data": {"prepare": "module.exports = [1];"}})
        result = site.invoke("object_update", changes=[{"object_type": OBJECTS[family], "object_id": OBJECTS[family],
                             "expected_revision": "saved", "patch": patch}], operation_id="update")
    return result


@pytest.mark.parametrize("family", ["EditorChart", "Dashboard"])
@pytest.mark.parametrize("creating", [True, False])
def test_enterprise_saves_through_public_sdk_with_readback(installation, monkeypatch, tmp_path, family, creating):
    site = installation("enterprise", openapi_file=_export(tmp_path, enterprise_spec()))
    site.http_client.capabilities = site.runtime.capabilities
    result = _save(site, family, creating, monkeypatch)
    method = ("create" if creating else "update") + family
    _assert_success(site, result, method)
    names = [m for m, _ in site.calls]
    assert "get" + family in names[names.index(method) + 1:]


@pytest.mark.parametrize("name", [*READ, *WRITE])
def test_unreviewed_required_input_blocks_before_dispatch(installation, tmp_path, name):
    doc = enterprise_spec(name, bearer=False, omit_scope=False)
    schema = doc["paths"]["/rpc/" + name]["post"]["requestBody"]["content"]["application/json"]["schema"]
    args = doc["components"]["schemas"][schema["$ref"].split("/")[-1]]
    args.setdefault("required", []).append("private_field")
    args["properties"]["private_field"] = {"type": "string", "default": "private_value"}
    site = installation("enterprise", openapi_file=_export(tmp_path, doc))
    if name == "getWorkbooksList":
        result = site.invoke("auth_check")
    else:
        invoke = site.runtime.api.read if name in READ else site.runtime.api.write
        with pytest.raises(DataLensApiError) as exc:
            invoke(name, site.sample(name, response=False))
        result = error_response(exc.value, effect_possible=name in WRITE)
    assert result["code"] == "schema_mismatch" and result["stage"] == "compatibility"
    assert result["dispatch_state"] == "not_dispatched" and result["effect_outcome"] == "not_applied"
    assert not site.calls
    report = site.invoke("capabilities", method=name)
    diagnostic = report["operations"][0]["compatibility"]
    assert result["compatibility"] == diagnostic == site.invoke("method_schema", method=name)["operation"]["compatibility"]
    assert diagnostic["reason"] == "required_field_added"
    assert diagnostic["path"] == "/request_schema/required"
    assert report["status"]["incompatibility_reasons"] == {"required_field_added": 1}
    assert "private_" not in json.dumps([report, result])


def test_wire_equivalence_still_reports_real_drift(installation, tmp_path):
    doc = enterprise_spec(*READ)
    schemas = doc["components"]["schemas"]
    args = schemas.pop("GetWorkbooksListArgs")
    args["description"] = "private_note"
    args["properties"]["orderField"]["enum"].reverse()
    args["properties"]["collectionId"]["type"].reverse()
    args["properties"]["futureOptional"] = {"type": "boolean"}
    op = doc["paths"]["/rpc/getWorkbooksList"]["post"]
    op["requestBody"]["content"] = {"application/json; charset=utf-8": {"schema": args}}
    op["parameters"][0].update(name="X-DL-API-Version", schema={"type": "string", "enum": ["3"]})
    op["tags"] = ["private_label"]
    schemas["GetWorkbooksListResult"]["properties"]["workbooks"]["items"]["required"].reverse()
    schemas["GetWorkbookResult"]["properties"]["workbookId"]["type"] = "integer"
    site = installation("enterprise", openapi_file=_export(tmp_path, doc))
    checked = site.invoke("capabilities", refresh=True, method="getWorkbooksList")
    assert checked["status"]["available_operations"] == 1
    assert checked["operations"][0]["changed"] and checked["operations"][0]["availability"] == "available"
    assert "private_" not in json.dumps(checked)
    assert site.runtime.capabilities.require("getWorkbooksList")["contract_tested"] is False
    assert site.invoke("capabilities", method="getWorkbook")["operations"][0]["compatibility"] == {
        "reason": "type_changed", "path": "/response_schema/properties/workbookId/type",
    }
    missing = site.invoke("capabilities", method="getDashboard")["operations"][0]
    assert missing["availability"] == "not_available_in_installation"
    assert missing["compatibility"]["reason"] == "method_absent"
    assert not site.calls


@pytest.mark.parametrize("change,reason", [
    ("basic", "security_changed"), ("missing_scheme", "security_changed"),
    ("anonymous", "security_missing"), ("extra_credential", "security_changed"),
    ("scoped", "security_changed"), ("alternative", "security_changed"),
    ("disabled", "mcp_policy_changed"), ("scope", "scope_changed"), ("explicit_null", "scope_changed"),
    ("header", "unexpected_required_parameter"), ("version", "version_header_changed"),
    ("post", "http_method_changed"), ("endpoint", "endpoint_changed"), ("response", "required_field_removed"),
    ("content", "media_type_changed"), ("nested", "type_changed"), ("missing_ref", "invalid_reference"),
])
def test_bad_contract_isolated_and_no_private_values_in_diagnostic(installation, tmp_path, change, reason):
    doc = enterprise_spec(*READ)
    paths = doc["paths"]
    op = paths["/rpc/getWorkbooksList"]["post"]
    components = doc["components"]
    private = "private_marker"
    components["securitySchemes"][private] = {"type": "http", "scheme": "basic"}
    request = components["schemas"]["GetWorkbooksListArgs"]
    response = components["schemas"]["GetWorkbooksListResult"]
    if change == "basic":
        op["security"] = [{private: []}]
    if change == "missing_scheme":
        op["security"] = [{"Undefined": []}]
    if change == "anonymous":
        op["security"] = []
    if change == "extra_credential":
        op["security"] = [{"Access token": [], private: []}]
    if change == "scoped":
        op["security"] = [{"Access token": [private]}]
    if change == "alternative":
        op["security"] = [{"Access token": []}, {}]
    if change == "disabled":
        op["x-mcp-disabled"] = True
    if change in ("scope", "explicit_null"):
        op["x-mcp-scope"] = "privileged" if change == "scope" else None
    if change == "header":
        op["parameters"].append({"name": private, "in": "header", "required": True})
    if change == "version":
        op["parameters"][0]["schema"] = {"type": "string", "const": "4"}
    if change == "post":
        paths["/rpc/getWorkbooksList"] = {"get": op}
    if change == "endpoint":
        paths["/" + private + "/getWorkbooksList"] = paths.pop("/rpc/getWorkbooksList")
    if change == "response":
        response["required"].remove("workbooks")
    if change == "content":
        op["requestBody"]["content"] = {"text/plain": {"schema": request}}
    if change == "nested":
        request["properties"]["pageSize"]["type"] = "string"
    if change == "missing_ref":
        request["properties"]["pageSize"] = {"$ref": "#/components/schemas/" + private}
    site = installation("enterprise", openapi_file=_export(tmp_path, doc))
    result = site.invoke("auth_check")
    assert result["code"] == "schema_mismatch" and not site.calls
    assert result["compatibility"]["reason"] == reason
    if change == "nested":
        assert result["compatibility"]["path"] == "/request_schema/properties/pageSize/type"
    assert private not in json.dumps(result)
    assert site.runtime.capabilities.state("getWorkbook") == "available"
    assert site.runtime.capabilities.state("getDashboard") == "not_available_in_installation"


def test_bearer_exception_is_enterprise_only_and_does_not_allow_new_routes(installation):
    doc = enterprise_spec("getWorkbooksList")
    doc["paths"]["/rpc/newProviderAction"] = deepcopy(doc["paths"]["/rpc/getWorkbooksList"])
    caps = InstallationCapabilities(installation("yacloud").config, automatic=False)
    caps.apply(doc)
    assert caps.state("getWorkbooksList") == "schema_mismatch"
    assert caps.state("newProviderAction") == "unreviewed"


def test_refresh_discards_stale_diagnostic(installation, tmp_path):
    doc = enterprise_spec("getWorkbooksList")
    doc["paths"]["/rpc/getWorkbooksList"]["post"]["security"] = []
    site = installation("enterprise", openapi_file=_export(tmp_path, doc))
    assert site.invoke("auth_check")["code"] == "schema_mismatch"
    _export(tmp_path, enterprise_spec("getWorkbooksList"))
    status = site.invoke("capabilities", refresh=True, method="getWorkbooksList")
    assert status["status"]["incompatibility_reasons"] == {}
    assert "compatibility" not in status["operations"][0]
    assert site.invoke("method_schema", method="getWorkbooksList")["operation"]["availability"] == "available"


def test_safe_cli_checks_swagger_without_credential_or_rpc(monkeypatch, capsys, tmp_path):
    from datalens_dev_mcp.cli import main

    doc = enterprise_spec(*READ)
    paths = doc["paths"]
    paths["/rpc/private_action"] = deepcopy(paths["/rpc/getWorkbook"])
    doc["components"]["schemas"]["GetWorkbookArgs"]["required"].append("private_field")
    path = _export(tmp_path, doc)
    cfg = config(DATALENS_SERVICE_ACCOUNT_KEY_FILE="private_unreadable_key", DATALENS_OPENAPI_FILE=path)
    monkeypatch.setattr("datalens_dev_mcp.config.DataLensConfig.from_env", lambda: cfg)

    def no_network(*args, **kwargs):
        pytest.fail("Unexpected request during local comparison")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", no_network)
    assert main(["check-compatibility"]) == 0
    assert json.loads(capsys.readouterr().out)["operations"] == [
        {"method": "getWorkbooksList", "availability": "available",
         "compatibility_notes": ["enterprise_bearer", "catalog_scope_retained"]}
    ]
    assert main(["check-compatibility", *READ, "getDashboard"]) == 1
    text = capsys.readouterr().out
    result = json.loads(text)
    assert result["incompatibility_reasons"] == {"required_field_added": 1}
    assert result["operations"][2]["compatibility"]["reason"] == "method_absent"
    assert all(value not in text for value in ("private_", "example.invalid", path, "provider_scope", "schema_revision"))
    assert main(["check-compatibility", "private_action"]) == 2
    assert "private_" not in capsys.readouterr().out


@pytest.mark.parametrize("method", WRITE)
def test_incompatible_sdk_save_never_sends_mutation(installation, monkeypatch, tmp_path, method):
    doc = enterprise_spec()
    op = doc["paths"]["/rpc/" + method]["post"]
    op["parameters"].append({"in": "header", "name": "private_header", "required": True})
    site = installation("enterprise", openapi_file=_export(tmp_path, doc))
    site.http_client.capabilities = site.runtime.capabilities
    family = method[6:]
    creating = method.startswith("create")
    result = _save(site, family, creating, monkeypatch)
    assert all(name.startswith("get") for name, _ in site.calls)
    item = result.get("results", [result])[0]
    assert item.get("code") == "schema_mismatch", item
    assert item["compatibility"] == {"reason": "unexpected_required_parameter", "path": "/parameters"}
    assert item["dispatch_state"] == "not_dispatched" and item["effect_outcome"] == "not_applied"
    assert "private_header" not in json.dumps(result)


def test_request_exclusion_only_for_new_optional_fields(installation):
    doc = enterprise_spec("getDatasetData")
    schema = doc["paths"]["/rpc/getDatasetData"]["post"]["requestBody"]["content"]["application/json"]["schema"]
    assert schema["additionalProperties"] is False
    schema["properties"].update(branch={"type": "string"}, revId={"type": "string"})
    schema["not"] = {"required": ["branch", "revId"]}
    caps = InstallationCapabilities(installation("enterprise").config, automatic=False)
    caps.apply(doc)
    assert caps.state("getDatasetData") == "available"
    schema["not"] = {"required": ["datasetId", "columns"]}
    caps.apply(doc)
    assert caps.state("getDatasetData") == "schema_mismatch"


@pytest.mark.parametrize("compatible", [False, True])
def test_online_swagger_precedes_service_account_and_access_probe(monkeypatch, tmp_path, compatible):
    from datalens_dev_mcp import server
    from datalens_dev_mcp.api.runtime import DataLensRuntime

    path = tmp_path / "key.json"
    key_file(path)
    cfg = config(DATALENS_SERVICE_ACCOUNT_KEY_FILE=str(path))
    doc = enterprise_spec("getWorkbooksList")
    if not compatible:
        doc["components"]["schemas"]["GetWorkbooksListArgs"]["properties"]["pageSize"]["type"] = "string"
    calls = []

    def respond(transport, request):
        calls.append((request.method, request.url.path))
        assert "authorization" not in request.headers
        if request.method == "GET":
            assert request.url.path == "/analytics/api/docs/swagger/3/json/"
            return httpx.Response(200, json=doc)
        assert request.url.path == "/analytics/rpc/exchangeServiceAccountToken"
        return httpx.Response(200, json={"accessToken": "synthetic"})

    def probe(method, body, headers, **kwargs):
        calls.append((method, body))
        assert headers["authorization"] == "Bearer synthetic"
        assert headers["x-dl-api-version"] == "3" and "x-dl-org-id" not in headers
        return {"workbooks": []}

    runtime = DataLensRuntime(cfg)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", respond)
    monkeypatch.setattr(runtime.api.transport, "call", probe)
    monkeypatch.setattr(server, "get_runtime", lambda: runtime)
    try:
        result = server.dl_auth_check()
        assert runtime.capabilities.status == "verified" and runtime.capabilities.source == "installation"
        assert calls[0] == ("GET", "/analytics/api/docs/swagger/3/json/")
        if compatible:
            assert result["status"] == "healthy", result
            assert calls[1:] == [("POST", "/analytics/rpc/exchangeServiceAccountToken"),
                                 ("getWorkbooksList", {"pageSize": 1})]
        else:
            assert result["code"] == "schema_mismatch" and len(calls) == 1
            assert result["compatibility"] == {"reason": "type_changed", "path": "/request_schema/properties/pageSize/type"}
    finally:
        runtime.close()


def test_failed_live_refresh_cannot_reuse_old_enterprise_decision(monkeypatch):
    caps = InstallationCapabilities(config(DATALENS_TOKEN="synthetic"))
    caps.apply(enterprise_spec("getWorkbooksList"))
    assert caps.require("getWorkbooksList")["installation_available"]

    def unavailable(*args, **kwargs):
        raise httpx.ConnectError("private_connection_error")

    monkeypatch.setattr(httpx, "stream", unavailable)
    caps.refresh(force=True)
    assert caps.status == "unavailable"
    with pytest.raises(DataLensApiError) as exc:
        caps.require("getWorkbooksList")
    result = error_response(exc.value)
    assert result["dispatch_state"] == "not_dispatched" and result["code"] == "unverified"
    assert "private_" not in json.dumps(result)
