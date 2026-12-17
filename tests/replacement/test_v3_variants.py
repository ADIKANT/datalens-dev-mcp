"""Synthetic v3 installation variants exercise the same typed clients as the packaged SDK."""
from copy import deepcopy

import pytest
from test_enterprise_installation import config, spec
from test_enterprise_swagger import _export, enterprise_spec
from test_navigation import _file_entry
from test_public_provider_writes import _assert_success, _draft, _stub

from datalens_dev_mcp.api.discovery import InstallationCapabilities
from datalens_dev_mcp.api.errors import DataLensApiError, InputContractError
from datalens_dev_mcp.api.schemas import OperationRegistry
from datalens_dev_mcp.config import DataLensConfig

FAMILIES = ("EditorChart", "Dashboard", "WizardChart", "QLChart", "Dataset", "Connection")
METHODS = [verb + family for family in (*FAMILIES, "Report") for verb in ("get", "create", "update")]


def local_spec():
    doc = enterprise_spec(*METHODS, "validateDataset", "getEntries")
    for name in ("createQLChart", "updateQLChart"):
        doc["paths"]["/rpc/" + name]["post"]["x-mcp-disabled"] = True
    definitions = doc["components"]["schemas"]
    where = definitions["EntryLocationIdentifiers"]
    where["required"] = ["workbookId", "name"]
    del where["properties"]["key"]
    for family in ("WizardChartV1", "DashboardV2"):
        del definitions["Get" + family + "Args"]["properties"]["includeFavorite"]["deprecated"]
        del definitions["Get" + family + "Result"]["properties"]["isFavorite"]["deprecated"]
    definitions["DashControlElementV2"]["oneOf"].pop()
    for branch in definitions["DashTabItemV2"]["oneOf"]:
        if "$ref" in branch:
            branch = definitions[branch["$ref"].split("/")[-1]]
        del branch["properties"]["hiddenOnMobile"]
    del definitions["DatasetContentInternal"]["properties"]["rls"]
    definitions["FormulaCalculationSpec"] = definitions["formula1"]
    definitions["CacheInvalidationField"]["properties"]["calc_spec"]["$ref"] = "#/components/schemas/FormulaCalculationSpec"
    charts = definitions["WizardV1ConfigSchema"]["properties"]["visualization"]["oneOf"]
    del charts[0]["properties"]["chartSettings"]["properties"]["legendPosition"]
    for name in ("ConnectionCreate", "ConnectionRead", "ConnectionUpdate", "DataSource", "DataSourceStrict"):
        union = definitions[name]
        tags = union["discriminator"]["mapping"]
        key = "clickhouse" if name.startswith("Connection") else "CH_TABLE"
        union["discriminator"]["mapping"] = {key: tags[key]}
        union["oneOf"] = [{"$ref": tags[key]}]
    for name in ("clickhouse", "clickhouse1", "clickhouse2"):
        fields = definitions[name]["properties"]
        for key in list(fields):
            if key.startswith(("connection_manager_", "mdb_")):
                del fields[key]
    return doc


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("create", [True, False])
def test_local_variants_use_real_sdk_and_saved_readback(installation, monkeypatch, tmp_path, family, create):
    site = installation("enterprise", openapi_file=_export(tmp_path, local_spec()))
    site.http_client.capabilities = caps = site.runtime.capabilities
    caps.refresh(force=True)
    assert not caps.incompatible
    assert caps.state("getChartData") == "not_available_in_installation"
    assert caps.state("runRawSqlQuery") == "not_available_in_installation"
    _stub(site, family, create, monkeypatch)
    draft = _draft(family)
    kind = draft["object_type"]
    if create:
        destination = {"path": "Examples/"} if family == "Connection" else {"workbook_id": "book"}
        result = site.invoke("object_create", operation_id="new", drafts=[draft], destination=destination)
    else:
        change = {"object_type": kind, "object_id": kind, "expected_revision": "saved"}
        change["patch"] = {
            "EditorChart": {"data": {"prepare": "module.exports = [1];"}},
            "Dashboard": {"entry": {"annotation": {"description": "New"}}},
            "Dataset": {"dataset": {"description": "New"}},
            "Connection": {"host": "another.example.invalid"},
        }.get(family, {"annotation": {"description": "New"}})
        if family == "Connection":
            del change["expected_revision"]
        result = site.invoke("object_update", operation_id="edit", changes=[change])
    method = ("create" if create else "update") + family
    _assert_success(site, result, method)
    names = [name for name, _ in site.calls]
    assert "get" + family in names[names.index(method) + 1:]
    payload = dict(site.calls)[method]
    caps.registry.validate(method, payload, connector_type="clickhouse" if method == "updateConnection" else None)
    if create and family in ("Dashboard", "EditorChart"):
        invalid = deepcopy(payload)
        del invalid["entry"]["workbookId"]
        invalid["entry"]["key"] = "invalid"
        with pytest.raises(InputContractError):
            caps.registry.validate(method, invalid)
    if create and family == "Dashboard":
        bad = deepcopy(payload)
        bad["entry"]["data"]["tabs"][0]["items"][0]["hiddenOnMobile"] = True
        with pytest.raises(InputContractError):
            caps.registry.validate(method, bad)
    if create and family == "Dataset":
        with pytest.raises(InputContractError):
            caps.registry.validate(method, {**payload, "dataset": {**payload["dataset"], "rls": {"rule": "user"}}})


def test_unknown_changes_still_stop_each_affected_method():
    doc = local_spec()
    schemas = doc["components"]["schemas"]
    schemas["EntryLocationIdentifiers"]["required"].append("new_field")
    schemas["ConnectionRead"]["discriminator"]["mapping"]["clickhouse"] = "#/components/schemas/mysql1"
    del schemas["DatasetContentInternal"]["properties"]["rls2"]
    schemas["DashControlElementV2"]["oneOf"].pop()
    caps = InstallationCapabilities(config(DATALENS_TOKEN="synthetic"), automatic=False)
    caps.apply(doc)
    for name in ("createEditorChart", "getDashboard", "getConnection", "updateDataset"):
        assert caps.state(name) == "schema_mismatch"
    assert caps.state("getEditorChart") == "available"
    caps.apply(local_spec())
    assert not caps.incompatible
    assert "key" in OperationRegistry.load("enterprise").schemas["EntryLocationIdentifiers"]["properties"]


def test_verified_entries_accept_only_unrequested_omission(installation, tmp_path):
    site = installation("enterprise", openapi_file=_export(tmp_path, local_spec()))
    row = _file_entry()
    site.routes["getEntries"] = {"entries": [row]}
    result = site.invoke("navigation", action="entries", ids=["example"])
    assert result["ok"] and "links" not in result["items"][0]
    assert site.invoke("navigation", action="entries", include_links=True)["code"] == "invalid_response"
    row["links"] = ["bad"]
    assert site.invoke("navigation", action="entries")["code"] == "invalid_response"
    row.pop("meta")
    row.pop("links")
    assert site.invoke("navigation", action="entries")["code"] == "invalid_response"
    with pytest.raises(DataLensApiError):
        site.runtime.capabilities.registry.validate_response("getEntries", {"entries": [_file_entry()]})


def test_exchange_recognizes_only_exact_privileged_token_envelope():
    method = "exchangeServiceAccountToken"
    doc = enterprise_spec(method)
    post = doc["paths"]["/rpc/" + method]["post"]
    post["x-mcp-scope"] = "privileged"
    for name, body in (("Arguments", post["requestBody"]), ("Result", post["responses"]["200"])):
        media = body["content"]["application/json"]
        doc["components"]["schemas"][name] = media["schema"]
        media["schema"] = {"$ref": "#/components/schemas/" + name}
    caps = InstallationCapabilities(config(DATALENS_TOKEN="synthetic"), automatic=False)
    caps.apply(doc)
    assert caps.require(method)["backend"] == "enterprise_credentials"
    assert caps.require(method)["authorization_scope"] == "privileged"
    post["x-mcp-scope"] = "other"
    caps.apply(doc)
    assert caps.state(method) == "schema_mismatch"
    post["x-mcp-scope"] = "privileged"
    doc["components"]["schemas"]["Arguments"]["required"].append("extra")
    caps.apply(doc)
    assert caps.state(method) == "schema_mismatch"


def test_self_managed_ydb_requires_explicit_tls():
    from datalens_dev_mcp.api.connections import connection_parameters

    doc = enterprise_spec("createConnection")
    schema = doc["components"]["schemas"]["ydb"]
    for field in ("cloud_id", "folder_id", "mdb_cluster_id", "mdb_folder_id", "delegation_is_set", "service_account_id"):
        schema["properties"].pop(field)
        if field in schema["required"]:
            schema["required"].remove(field)
    schema["properties"]["ssl_enable"]["default"] = "off"
    caps = InstallationCapabilities(config(DATALENS_TOKEN="synthetic"), automatic=False)
    caps.apply(doc)
    assert caps.state("createConnection") == "available"
    with pytest.raises(InputContractError, match="ssl_enable"):
        connection_parameters({"type": "ydb", "parameters": {}}, "example", caps.registry)


def test_cloud_alternatives_keep_revision_and_content_separate():
    doc = spec("yacloud", "createWizardChart", "getWizardChart", "updateWizardChart", "updateHtmlPage")
    definitions = doc["components"]["schemas"]
    charts = definitions["WizardV1ConfigSchema"]["properties"]["visualization"]["oneOf"]
    for index in (3, 4):
        charts[index]["properties"]["colors"]["properties"]["settings"]["properties"]["fill"] = {
            "type": "object", "required": ["type", "opacity"], "properties": {
                "type": {"type": "string", "enum": ["solid", "gradient"]},
                "opacity": {"type": "number", "minimum": 0, "maximum": 100},
            },
        }
    settings = charts[11]["properties"]["metricComparison"]["properties"]["settings"]["properties"]
    settings["comparisonType"]["enum"][2:2] = ["today-week-ago", "yesterday-week-ago"]
    for key in ("positiveColor", "negativeColor"):
        settings[key]["properties"]["color"]["pattern"] = r"^#(?:[\da-fA-F]{3}|[\da-fA-F]{6})$"
    branches = definitions["UpdateHtmlPageArgs"]["anyOf"]
    branches.reverse()
    revision, content = [branch["properties"] for branch in branches]
    for branch in (revision, content):
        branch["entryId"]["pattern"] = "^[0-9a-z]{13}$"
    for key in ("content", "annotation", "allowedEntryIds"):
        revision[key] = {"type": "object", "not": {}}
    content["revId"] = {"type": "object", "not": {}}
    content["allowedEntryIds"] = {"type": "array", "items": {"type": "string"}, "maxItems": 5}
    caps = InstallationCapabilities(DataLensConfig(), automatic=False)
    caps.apply(doc)
    assert not caps.incompatible
    base = {"entryId": "a" * 13, "mode": "publish"}
    caps.registry.validate("updateHtmlPage", {**base, "revId": "rev"})
    caps.registry.validate("updateHtmlPage", {**base, "content": "sample"})
    with pytest.raises(InputContractError):
        caps.registry.validate("updateHtmlPage", {**base, "content": "sample", "revId": "rev"})
    content["entryId"]["pattern"] = ".*"
    settings["comparisonType"]["enum"].append("other")
    caps.apply(doc)
    assert caps.state("updateHtmlPage") == caps.state("getWizardChart") == "schema_mismatch"
