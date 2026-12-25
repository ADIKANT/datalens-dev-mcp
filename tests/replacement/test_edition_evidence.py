"""A client can choose the active API from public MCP results without guessing the edition."""
import json
from copy import deepcopy
from pathlib import Path

import pytest
from test_enterprise_installation import spec
from test_public_provider_objects import _dataset

from datalens_dev_mcp.server import call_tool


@pytest.mark.parametrize("edition,version", [("enterprise", "3"), ("yacloud", "2"), ("yacloud", "7")])
def test_catalog_comparison_never_refreshes_the_active_target(installation, monkeypatch, edition, version):
    site = installation("yacloud")
    caps = site.runtime.capabilities
    site.verify_export(["getChartData"])
    before = caps.info()

    def forbid(*args, **kwargs):
        pytest.fail("A catalog comparison must not contact an installation")

    monkeypatch.setattr(caps, "refresh", forbid)
    args = {"installation": edition, "api_version": version, "method": "getDatasetData"}
    result = site.invoke("capabilities", **args, refresh=True)
    assert not result["ok"] and result["status"] == ("unsupported_version" if version == "7" else "scope_mismatch")
    if version != "7":
        view = site.invoke("capabilities", **args, include_features=True)
        check = view["method_check"]
        assert not view["active"] and check["availability"] == "unverified"
        assert (check["installation"], check["api_version"], check["method"]) == (edition, version, args["method"])
        assert check["schema_revision"] is None and check["schema_status"] == "bundled"
        assert check["tool"] is None and check["schema_source"] == "bundled" and not check["active"]
        assert "revision_selectors" not in check
        assert site.invoke("method_schema", **args)["method_check"] == check
        assert not view["operations"][0]["permission_verified"]
    assert caps.info() == before and not site.calls


@pytest.mark.parametrize("choice,expected", [
    ("unknown", "not_in_catalog"), ("added", "unreviewed"), ("absent", "not_available_in_installation"),
    ("extension", "unverified"), ("candidate", "unverified"),
    ("disabled", "provider_mcp_disabled"), ("incompatible", "schema_mismatch"), ("cold", "unverified"),
])
def test_discovery_does_not_advertise_an_executable_path_on_incomplete_evidence(installation, choice, expected):
    site = installation("enterprise")
    caps = site.runtime.capabilities
    method = "getChartData"
    if choice == "added":
        doc = spec("enterprise", "getDashboard")
        doc["paths"]["/rpc/futureOperation"] = deepcopy(doc["paths"]["/rpc/getDashboard"])
        caps.apply(doc)
        method = "futureOperation"
    elif choice == "extension":
        method = "runRawSqlQuery"
    elif choice == "candidate":
        method = "getTenantDetails"
    elif choice == "unknown":
        method = "runFutureSqlQuery"
    elif choice == "absent":
        site.verify_export(["getDashboard"])
    elif choice == "disabled":
        method = "createQLChart"
        site.verify_export([method])
    elif choice == "incompatible":
        site.verify_export([method], drift=method)
    summary = site.invoke("capabilities", method=method, available=True, include_features=True)
    detail = site.invoke("method_schema", method=method)
    assert not summary["operations"]
    check = summary["method_check"]
    assert check == detail["method_check"] and check["active"] and check["availability"] == expected
    assert not check["tool"] and check["permission_verified"] is None and check["next_action"]
    assert "revision_selectors" not in check
    if expected in {"provider_mcp_disabled", "schema_mismatch", "not_available_in_installation"}:
        assert detail["operation"]["execution_blocked"] and detail["operation"]["tool"] is None
        assert check["compatibility"] == detail["operation"]["compatibility"]
    assert not site.calls


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_guide_can_drive_exact_revision_selection_with_only_returned_tool_contracts(
        installation, edition, pytestconfig, tmp_path):
    from enterprise_contracts import installed_doc
    from test_enterprise_26_10 import _active_site

    if edition == "enterprise":
        site = _active_site(installation, tmp_path, installed_doc(pytestconfig))
    else:
        site = installation()
        site.verify_export(["getChartData", "getDatasetData", "getDataset"])
    page = Path(__file__).resolve().parents[2] / "skills/datalens-inspect/references/installation-and-sdk.md"
    example = page.read_text(encoding="utf8").split("## Choose the active contract")[1].split("```json")[1].split("```")[0]
    checks = {}
    for item in json.loads(example):
        args = item["arguments"]
        result = call_tool(item["name"], args)
        value = result["structuredContent"]
        check = checks[args["method"]] = value["method_check"]
        assert check == json.loads(result["content"][0]["text"])["method_check"]
        assert check == site.invoke("method_schema", method=args["method"])["method_check"]
        assert check["active"] and check["availability"] == "available" and check["permission_verified"] is None
        assert (check["installation"], check["api_version"], check["method"]) == (edition, "3", args["method"])
        assert check["schema_revision"] == value["status"]["schema_revision"] and check["schema_status"] == "verified"
        fields = value["features"][args["method"]]
        assert ("branch" in fields) == ("revId" in fields) == (edition == "yacloud")
        assert check["revision_selectors"] == (["branch", "revision_id"] if edition == "yacloud" else [])
        assert check["without_selector"] == "provider_default"
    assert set(checks) == {"getChartData", "getDatasetData"} and not site.calls
    assert checks["getDatasetData"]["workbook_id_supported"]
    snapshot = _dataset()
    site.routes["getDataset"] = lambda body: dict(snapshot, revId=body.get("rev_id", "saved"))
    site.routes["getChartData"] = {"chartType": "editor", "results": []}
    site.routes["getDatasetData"] = {"schema": [{"guid": "field", "name": "Count", "type": "integer"}], "rows": [[0]]}
    for method, args in (
        ("getChartData", {"chart_id": "chart", "timing_only": True}),
        ("getDatasetData", {"dataset_id": "dataset", "columns": ["field"], "workbook_id": "book"}),
    ):
        check = checks[method]
        can_pin = "revision_id" in check["revision_selectors"]
        for field, value in [("branch", "published"), ("revision_id", "earlier")]:
            site.calls.clear()
            decision = call_tool(check["tool"], {**args, field: value})["structuredContent"]
            if not can_pin:
                assert not decision["ok"] and decision["dispatch_state"] == "not_dispatched"
                assert decision["compatibility"]["reason"] == "unsupported_revision_selector" and not site.calls
                assert field in decision["next_action"] and method in decision["next_action"]
            else:
                assert decision["ok"] and decision["revision_selection"] == field
                assert site.calls[-1][0] == method and site.calls[-1][1]["branch" if field == "branch" else "revId"] == value
        site.calls.clear()
        default = call_tool(check["tool"], args)["structuredContent"]
        assert default["ok"] and default["revision_selection"] == "provider_default"
        assert site.calls[-1][0] == method and not {"revId", "branch"}.intersection(site.calls[-1][1])
        if method == "getDatasetData":
            assert site.calls[-1][1]["workbookId"] == "book" and default["metadata_revision"] == "published"
            assert not default["extract_freshness_verified"] and default["rows"] == [[0]]
        else:
            assert not default["values_verified"] and not default["visual_verified"]


def test_exact_method_evidence_survives_paging_and_large_schemas(installation):
    site = installation("yacloud")
    site.verify_export(["createDashboard"])
    lookup = site.invoke("capabilities", method="createDashboard", offset=1)
    assert lookup["total"] == 1 and not lookup["operations"]
    response = call_tool("dl_method_schema", {"method": "createDashboard", "detail": True})
    text = json.loads(response["content"][0]["text"])
    assert text["method_check"] == lookup["method_check"] == response["structuredContent"]["method_check"]
    assert text["method_check"]["tool"] == "dl_object_create" and "operation" not in text
    assert not site.calls


def test_refresh_rechecks_the_profile_before_schema_io(installation, monkeypatch):
    first = installation("yacloud", configuration_id="first")
    second = installation("yacloud", configuration_id="second")
    monkeypatch.setattr("datalens_dev_mcp.api.catalog.current_capabilities", lambda: first.runtime.capabilities)
    for site in first, second:
        monkeypatch.setattr(site.runtime.capabilities, "refresh", lambda **_: pytest.fail("profile changed"))
    result = call_tool("dl_capabilities", {"method": "getChartData", "refresh": True})["structuredContent"]
    assert result["status"] == "scope_mismatch" and not first.calls and not second.calls


_USING_FAILURE = "Code: 48. DB::Exception: Multiple USING statements are not supported: While processing private-SQL"


@pytest.mark.parametrize("http,document,code,issue,hint", [
    (422, {"exception": _USING_FAILURE}, "source_error", "join_using_unsupported", "JOIN"),
    (422, {"details": {"sources": [{"status": 500, "message": _USING_FAILURE}]}},
     "source_error", "join_using_unsupported", "JOIN"),
    (422, {"code": "ERR.DB", "exception": "Code: 48. DB::Exception: private-SQL"}, "source_error", None, "source"),
    (422, {"code": "ERR.DB", "message": "private-SQL " + _USING_FAILURE}, "source_error", None, "source"),
    (422, {"code": "ERR.DS_API.DB.SOURCE_ERROR.TIMEOUT", "message": _USING_FAILURE},
     "source_error", "query_timeout", "execution"),
    (422, {"details": {"sources": [{"exception": _USING_FAILURE}, {"status": 403}]}},
     "source_error", None, "source"),
    (422, {"code": "ERR.DS_API.DB.SOURCE_CONNECT_ERROR"}, "source_error", "connection", "DNS"),
    (400, {"message": "Data source refused connection"}, "source_error", "connection", "DNS"),
    (400, {"code": "INVALID_ARGUMENT"}, "provider_rejected", None, "request"),
    (422, {"details": {"sources": [{"message": "Data source refused connection", "status": 500}]}},
     "source_error", "connection", "DNS"),
    (422, {"details": {"sources": [{"status": 401, "message": "Data source refused connection"}]}},
     "source_error", "authentication", "401"),
    (422, {"details": {"sources": [{"status": 403}]}}, "source_error", "permission", "403"),
    (422, {"code": "ERR.DS_API.DB.SOURCE_ERROR.TIMEOUT"}, "source_error", "query_timeout", "execution"),
    (422, {"code": "ERR.DS_API.DB.EST_EXEC_TOO_LONG"}, "source_error", "query_estimate", "estimate"),
    (422, {"code": "ERR.DS_API.REQUEST_TIMEOUT"}, "source_error", "backend_timeout", "backend"),
    (422, {"code": "ERR.CHARTS.RUNTIME_TIMEOUT"}, "source_error", "processing_timeout", "processing"),
    (422, {"code": "ERR.DS_API.DB.MEMORY_LIMIT_EXCEEDED", "message": "private-SQL"},
     "source_error", "memory_limit", "background"),
    (422, {"code": "ERR.DB", "message": "Code: 241. DB::Exception: private-SQL MEMORY_LIMIT_EXCEEDED"},
     "source_error", None, "source"),
    (422, {"code": "ERR.DS_API.DB.INVALID_QUERY"}, "source_error", "invalid_sql", "SQL"),
    (422, {"code": "ERR.DS_API.DB.AUTHENTICATION_FAILED"}, "source_error", "authentication", "401"),
    (422, {"code": "ERR.DS_API.ROW_COUNT_LIMIT"}, "data_limit_exceeded", None, "Narrow"),
    (422, {"code": "ERR.DS_API.DB.SOURCE_CONNECT_ERROR_OTHER", "message": "private-SQL Data source refused connection"},
     "source_error", None, "source"),
    (422, {"code": "ERR.DB", "details": {"sources": [{"status": 401}, {"status": 403}]}},
     "source_error", None, "source"),
    (422, {"code": "ERR.DB", "details": {"sources": [{"status": 401}] * 32 + [{"status": 403}]}},
     "source_error", None, "source"),
    (401, {"code": "ERR.DS_API.DB.SOURCE_CONNECT_ERROR"}, "authentication_failed", None, "API"),
    (403, {"code": "ERR.DS_API.DB.SOURCE_CONNECT_ERROR"}, "permission_denied", None, "API"),
    (504, {"code": "ERR.DS_API.DB.SOURCE_CONNECT_ERROR"}, "provider_error", None, "gateway"),
])
def test_timing_returns_only_an_unambiguous_source_hint(enterprise_26_10, monkeypatch, http, document, code, issue, hint):
    from io import BytesIO
    from urllib.error import HTTPError

    from datalens_dev_mcp.api.client import HttpJsonTransport

    site = enterprise_26_10
    site.runtime.api.transport = HttpJsonTransport(site.config.base_url, 5, config=site.config,
                                                  capabilities=site.runtime.capabilities)
    seen = []
    body = dict(document, query="private-SQL", credentials="private-source")

    def reject(req, **kwargs):
        assert req.full_url.endswith("/rpc/getChartData")
        seen.append(json.loads(req.data))
        raise HTTPError(req.full_url, http, "private-response", {}, BytesIO(json.dumps(body).encode()))

    monkeypatch.setattr("datalens_dev_mcp.api.client.request.urlopen", reject)
    reply = call_tool("dl_chart_data", {"chart_id": "example", "params": {"x": "private-filter"}, "timing_only": True})
    info = reply["structuredContent"]
    assert reply["isError"] and info["code"] == code and info["http_status"] == http
    assert info.get("source_issue") == issue and hint in info["next_action"]
    assert not {"provider_code", "provider_diagnostics", "results", "artifact", "error"} & info.keys()
    assert "private-" not in str(reply) and "ERR." not in str(reply)
    assert seen == [{"chartId": "example", "params": {"x": "private-filter"}}]


def test_source_diagnostics_on_dataset_data_keep_positions_and_do_not_change_rows():
    from datalens_dev_mcp.api.client import _data_failure
    from datalens_dev_mcp.api.errors import error_response

    method = "getDatasetData"
    assert _data_failure({"schema": [], "rows": [["Data source refused connection"]]}, method, 200, {}) is None
    doc = {"details": {"sources": [{"code": "ERR.DS_API.DB.SOURCE_CONNECT_ERROR", "message": "private-SQL"}]}}
    info = error_response(_data_failure(doc, method, 200, {}))
    assert info["code"] == "source_error" and info["source_issue"] == "connection" and "DNS" in info["next_action"]
    assert info["provider_diagnostics"]["sources"][0]["index"] == 0 and "private-" not in str(info)


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_metric_and_native_layout_follow_the_active_contract_without_dropping_intent(
        installation, edition, pytestconfig, tmp_path):
    from enterprise_contracts import installed_doc
    from test_enterprise_26_10 import _active_site
    from test_native_wizard import DATE, REVENUE, draft

    if edition == "enterprise":
        site = _active_site(installation, tmp_path, installed_doc(pytestconfig))
    else:
        site = installation()
        site.verify_export(["createWizardChart", "updateWizardChart", "createDashboard", "updateDashboard"])
    request = {"method": "createWizardChart", "visualization": "indicator", "include_features": True}
    info = site.invoke("capabilities", **request)
    assert info["method_check"]["tool"] == "dl_object_create"
    supports = "metricComparison" in info["visualization"]["settings"]
    assert supports == ("metricComparison" in info["features"]["createWizardChart"]) == (edition == "yacloud")
    assert info["visualization"]["type"] == "metric"
    update = site.invoke("capabilities", **{**request, "method": "updateWizardChart"})
    assert update["method_check"]["tool"] == "dl_object_update"
    assert ("metricComparison" in update["features"]["updateWizardChart"]) == supports
    if supports:
        fields = update["visualization"]["settings"]
        assert fields["metricComparison.settings.days"] == "integer"
        assert "days" in fields["metricComparison.settings.period"]
        assert "previous" in fields["metricComparison.settings.comparisonType"]
        assert "absolute" in fields["metricComparison.settings.valueMode"]
    skills = Path(__file__).resolve().parents[2] / "skills"
    documentation = (skills / "datalens-dataset-wizard/references/dataset-wizard-contracts.md").read_text(encoding="utf8")
    example = documentation.split("### Seven days or a calendar week")[1].split("```json")[1].split("```")[0]
    comparison = draft("indicator", **json.loads(example))
    options = {"destination": {"workbook_id": "book"}, "output_dir": str(tmp_path / "static")}
    response = site.invoke("editor_validate", drafts=[comparison], **options)
    assert response["ok"] == supports
    item = response["items"][0]
    if supports:
        body = json.loads(Path(item["prepared_request"]["artifact_path"]).read_bytes())
        settings = body["data"]["visualization"]["metricComparison"]["settings"]
        assert settings["dateField"] == DATE and settings["period"] == "days" and settings["days"] == 7
        assert settings["positiveColor"] == {"type": "negative"}
        assert settings["comparisonType"] == "previous" and settings["valueMode"] == "absolute"
    else:
        assert "native_feature_unavailable" in str(item["errors"]) and "prepared_request" not in item

    for method in ("createDashboard", "updateDashboard"):
        observed = site.invoke("capabilities", method=method, include_features=True)
        assert observed["method_check"]["availability"] == "available"
        assert {"layout", "globalItems", "width", "enableHint", "hint"} <= set(observed["features"][method])
    page = skills / "datalens-dashboard/references/composition.md"
    example = page.read_text(encoding="utf8").split("## Native placement")[1].split("```json")[1].split("```")[0]
    layout = {"object_type": "dashboard", "name": "Overview", "client_ref": "example",
              "dashboard": {"tabs": [{"title": "Overview", "items": json.loads(example)}]}}
    separate = site.invoke("editor_validate", drafts=[draft("indicator"), layout], **options)
    assert separate["ok"], [item["errors"] for item in separate["items"]]
    bodies = {}
    for check in separate["items"]:
        proof = check["prepared_request"]
        assert not proof["provider_scope_verified"] and proof["provider_writes"] == 0
        body = bodies[proof["method"]] = json.loads(Path(proof["artifact_path"]).read_bytes())
        site.runtime.capabilities.registry.validate(proof["method"], body)
    visual = bodies["createWizardChart"]["data"]["visualization"]
    assert visual["measures"]["items"][0]["guid"] == REVENUE["guid"]
    assert ("metricComparison" in visual) == supports
    tab = bodies["createDashboard"]["entry"]["data"]["tabs"][0]
    assert [float(member["width"]) for member in tab["globalItems"][0]["data"]["group"]] == [40, 30, 29]
    assert all(t["enableHint"] and t["hint"] for t in tab["items"][0]["data"]["tabs"])
    assert not site.calls


def test_feature_lookup_separates_create_update_and_nested_parameters_between_schemas():
    from datalens_dev_mcp.api.discovery import feature_summary
    from datalens_dev_mcp.api.schemas import OperationRegistry

    provider = OperationRegistry.load("yacloud")
    # The name of an unrelated parameter inside a nested value is not a revision selector.
    query = dict(provider.get("getChartData"), request_schema={"properties": {
        "chartId": {}, "params": {"properties": {"branch": {}, "revId": {}}}}})
    writes = [dict(provider.get(action + "Dashboard"), request_schema={"properties": {
        name: {}, "options": {"$ref": "#/components/schemas/Options"}}})
        for action, name in [("create", "globalItems"), ("update", "layout")]]
    for visible, absent in [("enableHint", "hint"), ("hint", "enableHint")]:
        catalog = OperationRegistry([query, *writes], schemas={"Options": {"properties": {visible: {}}}},
                                    metadata={"api_version": "3"})
        result = feature_summary(catalog)["features"]
        assert result["getChartData"] == ["chartId", "params"]
        assert set(result["createDashboard"]) == {"globalItems", visible}
        assert set(result["updateDashboard"]) == {"layout", visible} and absent not in result["updateDashboard"]


def test_active_cloud_v2_does_not_borrow_chart_queries_from_v3(installation):
    site = installation(api_version="2")
    chart = site.invoke("capabilities", method="getChartData")["method_check"]
    assert chart["active"] and chart["api_version"] == "2"
    assert chart["availability"] == "not_available_in_installation" and not chart["tool"]
    result = site.invoke("chart_data", chart_id="example", branch="published", timing_only=True)
    assert not result["ok"] and result["dispatch_state"] == "not_dispatched"
    dataset = site.invoke("capabilities", method="getDatasetData")["method_check"]
    assert dataset["availability"] == "available" and dataset["tool"] == "dl_dataset_preview"
    assert dataset["revision_selectors"] == ["branch", "revision_id"] and not site.calls


def test_exchange_credential_route_is_visible_even_when_blocked_rows_are_filtered(enterprise_26_10):
    site = enterprise_26_10
    reply = site.invoke("capabilities", method="exchangeServiceAccountToken", available=True)
    assert reply["ok"] and not reply["operations"]
    check = reply["method_check"]
    assert check["availability"] == "provider_mcp_disabled" and check["credential_provider_only"]
    assert check["tool"] is None and "dl_auth_check" in check["next_action"] and not site.calls
