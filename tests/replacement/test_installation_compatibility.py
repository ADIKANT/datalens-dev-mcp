"""Installation discovery must isolate drift and never broaden access."""
from copy import deepcopy

import pytest

from datalens_dev_mcp.api.contracts import compare, normalize
from datalens_dev_mcp.api.discovery import InstallationCapabilities, unavailable
from datalens_dev_mcp.api.errors import DataLensApiError, error_response
from datalens_dev_mcp.api.schemas import OperationRegistry
from datalens_dev_mcp.config import DataLensConfig
from tests.replacement.test_enterprise_installation import spec


@pytest.mark.parametrize("change", ["external", "badref", "badtype", "badmethod", "auth", "version", "flag"])
def test_bad_route_does_not_disable_other_routes(change):
    doc = spec("yacloud", "getDataset", "getDashboard")
    operation = doc["paths"]["/rpc/getDataset"]["post"]
    payload = operation["requestBody"]["content"]["application/json"]
    if change == "external":
        payload["schema"] = {"$ref": "https://example.invalid/schema"}
    if change == "badref":
        payload["schema"] = {"$ref": "#/components/schemas/Missing"}
    if change == "badtype":
        payload["schema"] = {"type": "unknown"}
    if change == "badmethod":
        doc["paths"]["/rpc/getDataset"] = {"put": operation}
    if change == "auth":
        operation["security"] = [{"unknown": []}]
    if change == "version":
        operation["parameters"][0]["schema"] = {"type": "string", "enum": ["7"]}
    if change == "flag":
        operation["x-mcp-disabled"] = True
    caps = InstallationCapabilities(DataLensConfig(), automatic=False)
    caps.apply(doc)
    assert caps.state("getDataset") == "schema_mismatch"
    assert caps.require("getDashboard")["installation_available"] is True
    with pytest.raises(DataLensApiError) as exc:
        caps.require("getDataset")
    assert error_response(exc.value)["status"] == "schema_mismatch"


def test_addition_of_optional_argument_keeps_only_previously_reviewed_methods():
    doc = spec("enterprise", "getDashboard")
    op = doc["paths"]["/rpc/getDashboard"]["post"]
    root = op["requestBody"]["content"]["application/json"]["schema"]
    doc["components"]["schemas"][root["$ref"].split("/")[-1]]["properties"]["includeOptional"] = {"type": "boolean"}
    doc["paths"]["/rpc/newProviderMethod"] = deepcopy(doc["paths"]["/rpc/getDashboard"])
    caps = InstallationCapabilities(DataLensConfig(installation="enterprise", base_url="https://example.invalid"),
                                    automatic=False)
    caps.apply(doc)
    assert "getDashboard" in caps.changed
    assert caps.require("getDashboard")["contract_tested"] is False
    assert caps.state("newProviderMethod") == "unreviewed"
    with pytest.raises(DataLensApiError):
        caps.require("newProviderMethod")


def test_unknown_security_scheme_and_method_experiment_flag_are_separate_changes():
    before = spec("enterprise", "getDashboard")
    before["components"]["securitySchemes"] = {"IAM token": {"type": "http", "scheme": "bearer"}}
    after = deepcopy(before)
    after["components"]["securitySchemes"]["IAM token"]["scheme"] = "basic"
    result = compare(normalize(before), normalize(after))
    assert any("security" in change["path"] for change in result["changed"]["getDashboard"])
    caps = InstallationCapabilities(DataLensConfig(installation="enterprise", base_url="https://example.invalid"),
                                    automatic=False)
    caps.apply(after)
    assert caps.state("getDashboard") == "schema_mismatch"


@pytest.mark.parametrize("reason", [
    "permission_denied", "unsupported_version", "clock_skew", "api_unavailable", "feature_disabled",
    "not_available_in_installation", "unverified", "key_revoked", "account_disabled", "static_token_refresh_required",
])
def test_specific_compatibility_diagnostics_survive_the_mcp_boundary(reason):
    result = error_response(unavailable(reason, "Synthetic scope"))
    assert result["status"] == reason and result["dispatch_state"] == "not_dispatched"


@pytest.mark.parametrize("edition,expected", [("yacloud", 95), ("enterprise", 88)])
def test_pinned_v2_catalog(edition, expected):
    registry = OperationRegistry.load(edition, "2")
    assert len(registry.list()) == expected
    assert registry.get("getDashboard")["api_version"] == "2"
    assert "DashboardV1" in registry.schema("getDashboard", detail=True)["components"]["schemas"]
    for method in ("createDashboard", "updateDashboard", "createWizardChart", "updateWizardChart"):
        op = registry.get(method)
        assert op["implemented"] and op["requires_installation_check"]
        assert op["backend"] == "legacy_document_adapter"
    assert registry.get("getDashboard")["backend"] == "legacy_read_adapter"


@pytest.mark.parametrize("edition,version", [
    ("enterprise", "3"), ("yacloud", "3"), ("enterprise", "2"), ("yacloud", "2"),
])
def test_known_disabled_commands_are_not_dispatchable_even_when_the_contract_matches(installation, edition, version):
    from datalens_dev_mcp import server

    site = installation(edition, api_version=version)
    reference = OperationRegistry.load(edition, version)
    denied = {name for name, op in reference.catalog()["operations"].items() if op["provider_mcp_disabled"]}
    assert {"createQLChart", "updateQLChart"} <= denied
    site.verify_export([*sorted(denied), "getQLChart"])
    caps = site.runtime.capabilities
    assert not caps.incompatible
    assert caps.info()["available_operations"] == 1
    assert caps.info()["provider_disabled_operations"] == len(denied)
    assert caps.require("getQLChart")["readonly"]
    for method in denied:
        assert caps.state(method) == "provider_mcp_disabled"
        assert method not in caps.registry.catalog()["operations"]
        assert not server.dl_capabilities(method=method, available=True)["operations"]
        detail = server.dl_method_schema(method)["operation"]
        assert detail["execution_blocked"] and detail["provider_mcp_disabled"] and detail["tool"] is None
        assert not detail.get("credential_provider_only") and detail["installation_available"] is False
        with pytest.raises(DataLensApiError) as caught:
            site.runtime.api.write(method, {})
        result = error_response(caught.value)
        assert result["code"] == "provider_mcp_disabled" and result["dispatch_state"] == "not_dispatched"
        assert "dl_auth_check" not in result["next_action"]
    assert not site.calls


@pytest.mark.parametrize("marker", [False, "false", 1])
def test_changed_or_malformed_policy_never_enables_a_blocked_command(marker):
    doc = spec("enterprise", "createQLChart", "getQLChart")
    doc["paths"]["/rpc/createQLChart"]["post"]["x-mcp-disabled"] = marker
    caps = InstallationCapabilities(DataLensConfig(installation="enterprise", base_url="https://example.invalid"),
                                    automatic=False)
    caps.apply(doc)
    with pytest.raises(DataLensApiError) as error:
        caps.require("createQLChart")
    assert error.value.compatibility == {"reason": "mcp_policy_changed", "path": "/x-mcp-disabled"}
    assert caps.state("getQLChart") == "available"


def test_unavailable_swagger_cannot_enable_a_disabled_cloud_write(monkeypatch):
    caps = InstallationCapabilities(DataLensConfig())

    def offline():
        raise OSError("offline")

    monkeypatch.setattr(caps, "_load", offline)
    with pytest.raises(DataLensApiError) as caught:
        caps.require("createQLChart")
    assert caps.status == "unavailable" and caught.value.remote_code == "provider_mcp_disabled"
    assert caught.value.dispatch_state == "not_dispatched"
    assert caps.require("getQLChart")["readonly"]
