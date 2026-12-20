"""Public regressions at the provider, edition and method boundaries."""
import io
import json
from importlib.resources import files
from urllib import request

import pytest

from datalens_dev_mcp import server
from datalens_dev_mcp.api.client import HttpJsonTransport
from datalens_dev_mcp.api.errors import DataLensApiError
from datalens_dev_mcp.api.schemas import OperationRegistry
from datalens_dev_mcp.config import DataLensConfig


def test_license_contract(installation):
    from test_license_limits import licenses

    site = installation()
    _, stored = licenses(site)
    for inputs in ({"assignments": [{"userId": "sample"}]}, {"user_ids": ["sample"]}):
        stored.clear()
        result = server.call_tool("dl_admin_assign_licenses", inputs)["structuredContent"]
        assert result["ok"]
        assert [row for row in site.calls if row[0] == "assignLicenses"][-1] == ("assignLicenses", {"userIds": ["sample"]})
    before = len(site.calls)
    for invalid in ({"assignments": [{"userId": "sample", "role": "unexpected"}]},
                    {"user_ids": [], "assignments": [{"userId": "sample"}]}):
        assert not server.call_tool("dl_admin_assign_licenses", invalid)["structuredContent"]["ok"]
    assert len(site.calls) == before
    assert len([method for method, _ in site.calls if method == "assignLicenses"]) == 2


def test_array_result_only_for_documented_methods(monkeypatch):
    monkeypatch.setattr(request, "urlopen", lambda *_args, **_kwargs: io.BytesIO(b"[]"))
    transport = HttpJsonTransport("https://example.invalid/prefix")
    assert transport.call("assignLicenses", {}, {}) == []
    with pytest.raises(DataLensApiError, match="response"):
        transport.call("getDashboard", {}, {})


@pytest.mark.parametrize("method", [
    "getChartData", "getChartScreenshot", "getEntryState", "runAsyncSqlQuery", "startWorkbookImport",
    "startWorkbookExport", "getAsyncSqlQueryResult", "createAirflowCluster",
])
def test_documented_contracts(method):
    result = server.dl_method_schema(method, detail=True, installation="yacloud")
    assert result["ok"] and result["full_payload_schema"]
    assert {"request_schema", "response_schema", "schema_digest", "verification_status"} <= result["operation"].keys()


def test_edition_catalogs():
    cloud = OperationRegistry.load("yacloud")
    enterprise = OperationRegistry.load("enterprise")
    index = json.loads(files("datalens_dev_mcp.schemas").joinpath("supported-operations.json").read_bytes())
    assert index["operation_count"] == len(index["operations"])
    assert index["distinct_method_count"] == len({op["method"] for op in index["operations"]})
    for edition, registry in (("yacloud", cloud), ("enterprise", enterprise)):
        published = [op for op in index["operations"] if op["installation"] == edition]
        routes = {op["method"]: (op["endpoint"], op["tool"], op["readonly"]) for op in registry.list()}
        assert len(routes) == len(published) == registry.metadata["path_count"]
        assert routes == {op["method"]: (op["endpoint"], op["tool"], op["readonly"]) for op in published}
        assert routes["getDashboard"] == ("/rpc/getDashboard", "dl_object_get", True)
        assert routes["updateDashboard"] == ("/rpc/updateDashboard", "dl_object_update", False)
        assert routes["getChartData"] == ("/rpc/getChartData", "dl_chart_data", True)
    with pytest.raises(KeyError):
        cloud.get("exchangeServiceAccountToken")
    assert enterprise.get("exchangeServiceAccountToken")["effect"] == "authentication"


def test_key_without_cloud_credentials(tmp_path):
    key = tmp_path / "key.json"
    key.write_text(json.dumps({"id": "sample", "service_account_id": "account", "private_key": "sample"}))
    cfg = DataLensConfig.from_env({"DATALENS_INSTALLATION": "enterprise",
                                   "DATALENS_API_BASE_URL": "https://example.invalid/dl",
                                   "DATALENS_SERVICE_ACCOUNT_KEY_FILE": str(key)})
    assert cfg.credential_report()["authentication"] == "service_account"
    assert cfg.schema_endpoint() == "https://example.invalid/dl/api/docs/swagger/3/json/"
    assert not cfg.org_id and not cfg.iam_token


@pytest.mark.parametrize("field", ["branch", "revision_id", "workbook_id"])
def test_data_revision_fields(field):
    tools = {item["name"]: item for item in server.list_tools()}
    assert field in tools["dl_dataset_preview"]["inputSchema"]["properties"]
    assert {"dl_chart_data", "dl_screenshot", "dl_entry_state_get", "dl_entry_state_create", "dl_capabilities"} <= tools.keys()
