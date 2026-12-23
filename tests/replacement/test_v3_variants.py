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
    if family == "QLChart":
        error = result["results"][0]
        assert not result["ok"] and error["code"] == "provider_mcp_disabled"
        assert error["dispatch_state"] == "not_dispatched" and error["effect_outcome"] == "not_applied"
        assert caps.state("getQLChart") == "available"
        assert all(name.startswith("get") for name, _ in site.calls)
        return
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


def _cloud_alternatives():
    doc = spec("yacloud", "createWizardChart", "getWizardChart", "updateWizardChart", "updateHtmlPage")
    definitions = doc["components"]["schemas"]
    charts = definitions["WizardV1ConfigSchema"]["properties"]["visualization"]["oneOf"]
    layer = definitions["WizardV1CombinedChartLayerSchema"]["oneOf"][2]
    for chart in (charts[3], charts[4], layer):
        chart["properties"]["colors"]["properties"]["settings"]["properties"]["fill"] = {
            "type": "object", "required": ["type", "opacity"], "properties": {
                "type": {"type": "string", "enum": ["solid", "gradient"]},
                "opacity": {"type": "number", "minimum": 0, "maximum": 100},
            },
        }
    settings = charts[11]["properties"]["metricComparison"]["properties"]["settings"]["properties"]
    settings["comparisonType"]["enum"][2:2] = ["today-week-ago", "yesterday-week-ago"]
    for key in ("positiveColor", "negativeColor"):
        settings[key]["properties"]["color"]["pattern"] = r"^#(?:[\da-fA-F]{3}|[\da-fA-F]{6})$"
    return doc


@pytest.fixture
def observed_cloud(monkeypatch):
    from datalens_dev_mcp import server
    from datalens_dev_mcp.api import catalog

    caps = InstallationCapabilities(DataLensConfig(), automatic=False)
    caps.apply(_cloud_alternatives())
    assert not caps.incompatible
    monkeypatch.setattr(catalog, "current_capabilities", lambda: caps)
    monkeypatch.setattr(server, "current_capabilities", lambda: caps)
    return caps


@pytest.mark.parametrize("mode", ["today-week-ago", "yesterday-week-ago"])
def test_cloud_daily_comparisons_require_observed_day_option(observed_cloud, tmp_path, mode):
    import json

    from test_native_wizard import DATE, draft

    from datalens_dev_mcp.authoring.validation import validate_drafts
    from datalens_dev_mcp.server import call_tool
    from datalens_dev_mcp.wizard.native import validate_native_change

    result = call_tool("dl_capabilities", {"visualization": "indicator"})["structuredContent"]
    assert mode in result["visualization"]["settings"]["metricComparison.settings.comparisonType"]
    settings = {"dateField": DATE, "comparisonType": mode, "period": "day",
                "positiveColor": {"type": "custom", "color": "#31aB90"}}
    obj = draft("indicator", metricComparison={"settings": settings})
    assert not validate_drafts([obj])["ok"]
    result = call_tool("dl_editor_validate", {"drafts": [obj], "destination": {"workbook_id": "synthetic"},
                                             "output_dir": str(tmp_path)})["structuredContent"]
    assert result["ok"], result
    with open(result["items"][0]["prepared_request"]["artifact_path"], encoding="utf-8") as stream:
        before = json.load(stream)
    confirmed = before["data"]["visualization"]["metricComparison"]["settings"]
    assert confirmed["comparisonType"] == mode and confirmed["period"] == "day"
    after = deepcopy(before)
    after["data"]["visualization"]["metricComparison"]["settings"]["period"] = "week"
    with pytest.raises(ValueError, match="period=day"):
        validate_native_change(before, after, observed_cloud.registry)
    for interval in ("week", "quarter", None):
        settings["period"] = interval
        if interval is None:
            del settings["period"]
        result = call_tool("dl_editor_validate", {"drafts": [obj]})["structuredContent"]
        assert not result["ok"] and "period=day" in str(result)


@pytest.mark.parametrize("kind", ["area", "area_100p", "combined_chart"])
def test_cloud_area_fill_requires_verified_visualization(observed_cloud, tmp_path, kind):
    import json

    from test_native_wizard import DATE, REVENUE, draft

    from datalens_dev_mcp.authoring.validation import validate_drafts
    from datalens_dev_mcp.server import call_tool
    from datalens_dev_mcp.wizard.native import validate_native_change

    fill = {"type": "gradient", "opacity": 35}
    combined = kind == "combined_chart"
    obj = (draft(kind, roles={"x": [DATE["guid"]]}, layers=[
        {"type": "area", "y": REVENUE["guid"], "area_fill": fill},
    ]) if combined else draft(kind, area_fill=fill))
    assert not validate_drafts([obj])["ok"]
    assert not validate_drafts([obj], installation="enterprise")["ok"]
    result = call_tool("dl_editor_validate", {"drafts": [obj], "destination": {"workbook_id": "synthetic"},
                                             "output_dir": str(tmp_path)})["structuredContent"]
    assert result["ok"], result
    with open(result["items"][0]["prepared_request"]["artifact_path"], encoding="utf-8") as stream:
        before = json.load(stream)
    after = deepcopy(before)
    visual = after["data"]["visualization"]
    if combined:
        visual = visual["layers"][0]
    else:
        features = call_tool("dl_capabilities", {"visualization": kind})["structuredContent"]
        assert features["visualization"]["settings"]["colors.settings.fill.type"] == ["solid", "gradient"]
    actual = visual["colors"]["settings"]["fill"]
    assert actual == fill
    actual["opacity"] = 101
    with pytest.raises(ValueError, match="colors.settings.fill"):
        validate_native_change(before, after, observed_cloud.registry)
    assert not validate_drafts([draft("line", area_fill=fill)], registry=observed_cloud.registry)["ok"]


@pytest.mark.parametrize("fill", [
    {"type": "other", "opacity": 33}, {"type": "solid", "opacity": -1},
    {"type": "solid", "opacity": float("nan")}, {"type": "solid", "opacity": True},
    {"type": "solid", "opacity": 24, "unexpected": 1}, {"type": "solid"},
])
def test_invalid_cloud_fill_rejected_locally(observed_cloud, fill):
    from test_native_wizard import draft

    from datalens_dev_mcp.authoring.validation import validate_drafts

    assert not validate_drafts([draft("area", area_fill=fill)], registry=observed_cloud.registry)["ok"]


def test_area_fill_and_measure_colors_survive_projection(observed_cloud, tmp_path):
    import json

    from test_native_wizard import DATE, REVENUE, SECOND, draft

    from datalens_dev_mcp.authoring.validation import validate_drafts

    fill = {"type": "solid", "opacity": 0}
    colors = {REVENUE["guid"]: "#166B52", SECOND["guid"]: "#BC6800"}
    obj = draft("area", roles={"x": [DATE["guid"]], "y": list(colors)}, measure_colors=colors, area_fill=fill)
    result = validate_drafts([obj], registry=observed_cloud.registry,
                             destination={"workbook_id": "synthetic"}, output_dir=str(tmp_path))
    assert result["ok"], result
    with open(result["items"][0]["prepared_request"]["artifact_path"], encoding="utf-8") as stream:
        settings = json.load(stream)["data"]["visualization"]["colors"]["settings"]
    assert settings["fill"] == fill
    assert settings["mountedColors"] == {"Revenue": "#166B52", "Orders": "#BC6800"}


def _html_revision_alternative(definitions):
    branches = definitions["UpdateHtmlPageArgs"]["anyOf"]
    branches.reverse()
    revision, content = [branch["properties"] for branch in branches]
    for branch in (revision, content):
        branch["entryId"]["pattern"] = "^[0-9a-z]{13}$"
    for key in ("content", "annotation", "allowedEntryIds"):
        revision[key] = {"type": "object", "not": {}}
    content["revId"] = {"type": "object", "not": {}}
    content["allowedEntryIds"] = {"type": "array", "items": {"type": "string"}, "maxItems": 5}
    return content


def test_cloud_alternatives_keep_revision_and_content_separate():
    doc = _cloud_alternatives()
    definitions = doc["components"]["schemas"]
    charts = definitions["WizardV1ConfigSchema"]["properties"]["visualization"]["oneOf"]
    settings = charts[11]["properties"]["metricComparison"]["properties"]["settings"]["properties"]
    content = _html_revision_alternative(definitions)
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

@pytest.mark.parametrize("installation", ["2", "3"], indirect=True, ids=["v2", "v3"])
def test_cloud_segmented_selector_survives_dashboard_edit_without_broadening_other_controls(
    installation, monkeypatch,
):
    site = installation("yacloud")
    version = site.config.api_version
    methods = [verb + family for family in ("Dashboard", "Report") for verb in ("get", "create", "update")]
    doc = spec("yacloud", *methods, version=version)
    if version == "2":
        for method in methods:
            op = site.registry.get(method)
            post = doc["paths"]["/rpc/" + method]["post"]
            post["parameters"] = op["parameters"]
            post["requestBody"]["content"]["application/json"]["schema"] = op["request_schema"]
            post["responses"]["200"]["content"]["application/json"]["schema"] = op["response_schema"]
        doc["components"]["schemas"] = deepcopy(site.registry.schemas)

    control = "DashControlElementV2" if version == "3" else "DashControlElement"
    elements = doc["components"]["schemas"][control]["oneOf"]
    segmented = deepcopy(elements[3])
    segmented["properties"].update(
        elementType={"type": "string", "enum": ["segmented"]},
        defaultValue={"anyOf": [{"type": "string", "minLength": 1},
                                {"type": "array", "items": {"type": "string", "minLength": 1}}]},
        allOption={"type": "string", "enum": ["include"]},
        allOptionIndex={"type": "integer", "minimum": 0},
    )
    elements.insert(1, segmented)
    caps = site.runtime.capabilities
    caps.apply(doc)
    assert not caps.incompatible, caps.diagnostics
    site.runtime.api.capabilities = site.runtime.sdk.capabilities = site.http_client.capabilities = caps
    site.registry = caps.registry
    _stub(site, "Dashboard", False, monkeypatch)
    row = site.routes["getDashboard"]
    tab = row["entry"]["data"]["tabs"][0]
    source = {"elementType": "segmented", "fieldName": "period", "defaultValue": "month",
              "allOption": "include", "allOptionIndex": 0,
              "acceptableValues": [{"title": "Week", "value": "week"}, {"title": "Month", "value": "month"}]}
    tab["items"] = [{"type": "control", "id": "period", "namespace": "default", "defaults": {"period": "month"},
                     "data": {"sourceType": "manual", "source": deepcopy(source), "title": "Period"}}]
    tab["layout"] = [{"i": "period", "h": 2, "w": 12, "x": 0, "y": 0}]
    site.registry.validate_response("getDashboard", row)
    change = {"object_type": "dashboard", "object_id": "dashboard", "expected_revision": "saved",
              "dashboard_patch": {"tabs": [{"id": tab["id"], "patch": {"title": "Updated"}}]}}
    result = site.invoke("object_update", changes=[change], operation_id="edit")
    _assert_success(site, result, "updateDashboard")
    saved = row["entry"]["data"]["tabs"][0]
    assert saved["title"] == "Updated" and saved["items"][0]["data"]["source"] == source
    saved["items"][0]["data"]["source"]["defaultValue"] = ""
    with pytest.raises(DataLensApiError):
        site.registry.validate_response("getDashboard", row)
    segmented["required"].remove("defaultValue")
    caps.apply(doc)
    assert caps.incompatible == set(methods)
    assert len(OperationRegistry.load("yacloud", version).schemas[control]["oneOf"]) == 5


def test_legacy_cloud_html_retains_publish_only_policy_with_current_envelopes(installation):
    from test_public_provider_objects import _install

    site = installation("yacloud", api_version="2")
    methods = ("createHtmlPage", "getHtmlPage", "updateHtmlPage")
    doc = spec("yacloud", *methods, version="2")
    defs = doc["components"]["schemas"] = deepcopy(site.registry.schemas)
    _html_revision_alternative(defs)
    defs["GetHtmlPageArgs"]["properties"]["includeLinks"] = {"type": "boolean"}
    defs["CreateHtmlPageArgs"]["allOf"][0]["properties"]["allowedEntryIds"] = {
        "type": "array", "items": {"type": "string"}, "maxItems": 5,
    }
    caps = site.runtime.capabilities
    caps.apply(doc)
    assert not caps.incompatible, caps.diagnostics
    assert caps.require("updateHtmlPage")["tool"] == "dl_object_publish"
    site.registry = caps.registry
    row = _install(site, "HtmlPage")
    row["entryId"] = "a" * 13
    target = {"object_type": "html_page", "object_id": row["entryId"]}
    change = {**target, "patch": {"content": "<p>Other</p>"}, "expected_revision": "saved"}
    assert not site.invoke("object_update", changes=[change], operation_id="unsafe")["ok"]
    assert not any(m.startswith("update") for m, _ in site.calls)

    def promote(body):
        assert body == {"entryId": row["entryId"], "mode": "publish", "revId": "saved"}
        row.update(publishedId="saved")
        return {"entry": row, "warnings": []}

    site.routes["updateHtmlPage"] = promote
    result = site.invoke("object_publish", targets=[{**target, "expected_saved_revision": "saved"}],
                         operation_id="promote")
    _assert_success(site, result, "updateHtmlPage")
    defs["GetHtmlPageArgs"]["properties"]["other"] = {"type": "boolean"}
    defs["CreateHtmlPageArgs"]["allOf"][0]["properties"]["allowedEntryIds"]["maxItems"] = 6
    defs["UpdateHtmlPageArgs"]["anyOf"][0]["properties"]["content"] = {"type": "string"}
    caps.apply(doc)
    assert caps.incompatible == set(methods)
