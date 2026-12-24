"""Synthetic installation checks. No Cloud or Enterprise endpoint is contacted."""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from datalens_dev_mcp.api.contracts import compare, normalize
from datalens_dev_mcp.api.discovery import InstallationCapabilities, feature_summary
from datalens_dev_mcp.api.enterprise import EnterpriseCredential
from datalens_dev_mcp.api.errors import DataLensApiError, error_response
from datalens_dev_mcp.api.runtime import DataLensRuntime, RuntimeRegistry
from datalens_dev_mcp.api.schemas import OperationRegistry
from datalens_dev_mcp.config import DataLensConfig


def config(**extra):
    return DataLensConfig.from_env({"DATALENS_INSTALLATION": "enterprise",
                                   "DATALENS_API_BASE_URL": "https://example.invalid/analytics",
                                   **extra})


def key_file(path):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    path.write_text(json.dumps({
        "id": "key", "service_account_id": "account", "future": True,
        "private_key": key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption()).decode()}))
    return key


def spec(installation, *methods, version="3"):
    registry = OperationRegistry.load(installation)
    paths = {}
    for name in methods:
        op = registry.get(name)
        parameters = deepcopy(op["parameters"])
        for param in parameters:
            if param["name"] == "x-dl-api-version":
                param["schema"]["const"] = version
        paths[op["endpoint"]] = {"post": {
            "parameters": parameters, "security": op["security"], "tags": [op["group"]],
            "x-mcp-scope": op["authorization_scope"], "x-experimental": op["experimental"],
            "requestBody": {"content": {"application/json": {"schema": op["request_schema"]}}},
            "responses": {"200": {"content": {"application/json": {"schema": op["response_schema"]}}}}}}
    return {"info": {"version": version}, "paths": paths, "components": {"schemas": deepcopy(registry.schemas)}}


@pytest.mark.parametrize("prefix", [True, False])
def test_ps256_exchange_cache_rotation_and_expiry(monkeypatch, tmp_path, prefix):
    path = tmp_path / "key.json"
    key = key_file(path)
    base = "https://example.invalid" + ("/with/prefix" if prefix else "")
    cfg = config(DATALENS_SERVICE_ACCOUNT_KEY_FILE=str(path), DATALENS_API_BASE_URL=base)
    calls = []

    def exchange(url, **kwargs):
        assert url == base + "/rpc/exchangeServiceAccountToken"
        assert kwargs["headers"] == {"x-dl-api-version": "3"}
        encoded = kwargs["json"]["saToken"]
        claims = jwt.decode(encoded, key.public_key(), algorithms=["PS256"])
        assert jwt.get_unverified_header(encoded)["kid"] == "key"
        assert claims["iss"] == "account" and claims["exp"] - claims["iat"] == 300
        calls.append(url)
        returned = jwt.encode({"exp": time.time() + 900, "n": len(calls)}, key, algorithm="PS256")
        return httpx.Response(200, request=httpx.Request("POST", url), json={"accessToken": returned})

    monkeypatch.setattr(httpx, "post", exchange)
    runtime = DataLensRuntime(cfg, api_transport=object())
    with ThreadPoolExecutor(max_workers=6) as pool:
        answers = list(pool.map(lambda _: runtime.credential.token(), range(20)))
    assert len(set(answers)) == 1 and len(calls) == 1
    assert runtime.api._headers("getDashboard")["authorization"] == "Bearer " + answers[0]
    assert runtime.sdk._credential is runtime.credential
    assert "x-dl-org-id" not in runtime.api._headers("getDashboard")
    runtime.credential._expiry = time.time() + 58
    assert runtime.credential.token() != answers[0] and len(calls) == 2
    key = key_file(path)
    runtime.credential.token()
    assert len(calls) == 3
    assert all(t not in str(cfg.credential_report()) for t in [str(path), answers[0], "PRIVATE KEY"])
    runtime.close()
    assert not runtime.credential._token


def test_revoked_key_and_failed_exchange_do_not_leak(monkeypatch, tmp_path):
    path = tmp_path / "key.json"
    key_file(path)
    provider = EnterpriseCredential(config(DATALENS_SERVICE_ACCOUNT_KEY_FILE=str(path)))
    def fail(url, **kwargs):
        return httpx.Response(401, request=httpx.Request("POST", url),
                              json={"code": "KEY_REVOKED", "message": "never echo this"})
    monkeypatch.setattr(httpx, "post", fail)
    with pytest.raises(DataLensApiError) as exc:
        provider.token()
    result = error_response(exc.value, effect_possible=True)
    assert "never echo" not in repr(result)
    assert result["code"] == "key_revoked" and result["dispatch_state"] == "not_dispatched"


@pytest.mark.parametrize("extra", [{}, {"DATALENS_SERVICE_ACCOUNT_KEY_FILE": "key", "DATALENS_TOKEN": "token"},
                                   {"DATALENS_TOKEN": "t", "DATALENS_SCHEMA_URL": "https://other.invalid/json/"},
                                   {"DATALENS_TOKEN": "t", "DATALENS_OPENAPI_FILE": "file",
                                    "DATALENS_SCHEMA_URL": "https://example.invalid/schema"},
                                   {"DATALENS_TOKEN": "t", "DATALENS_API_BASE_URL": "https://user:pw@example.invalid"}])
def test_ambiguous_credentials_and_unsafe_endpoints_rejected(extra):
    with pytest.raises(ValueError):
        config(**extra)


def test_offline_export_and_unsupported_candidate(tmp_path):
    path = tmp_path / "swagger.json"
    path.write_text(json.dumps(spec("enterprise", "getChartData", "getDashboard")))
    cfg = config(DATALENS_TOKEN="synthetic", DATALENS_OPENAPI_FILE=str(path),
                 DATALENS_ENTERPRISE_VERSION="26.10.0")
    caps = InstallationCapabilities(cfg)
    assert caps.require("getChartData")["installation"] == "enterprise"
    assert caps.info()["schema_source"] == "export" and caps.info()["product_version"] == "26.10.0"
    with pytest.raises(DataLensApiError) as exc:
        caps.require("getDataset")
    assert exc.value.remote_code == "not_available_in_installation"
    with pytest.raises(DataLensApiError, match="branch"):
        caps.supports_fields("getChartData", {"branch"})
    unknown = InstallationCapabilities(config(DATALENS_TOKEN="synthetic"), automatic=False)
    with pytest.raises(DataLensApiError, match="Swagger"):
        unknown.require("getChartData")


def test_deep_diff_and_per_operation_quarantine():
    before = spec("yacloud", "getLicenses", "assignLicenses", "getDashboard")
    after = deepcopy(before)
    after["components"]["schemas"]["License"]["properties"]["userId"]["type"] = "number"
    after["paths"]["/rpc/unknownFutureAction"] = deepcopy(after["paths"]["/rpc/assignLicenses"])
    changes = compare(normalize(before), normalize(after))
    assert "assignLicenses" in changes["changed"]
    assert changes["new_operations_require_review"] == ["unknownFutureAction"]
    caps = InstallationCapabilities(DataLensConfig(), automatic=False)
    caps.apply(after)
    assert caps.state("assignLicenses") == "schema_mismatch"
    assert caps.require("getDashboard")["method"] == "getDashboard"
    with pytest.raises(DataLensApiError):
        caps.require("unknownFutureAction")


def test_version_pinning_and_legacy_equivalent_wire():
    cfg = config(DATALENS_TOKEN="example", DATALENS_API_VERSION="2")
    caps = InstallationCapabilities(cfg, automatic=False)
    caps.apply(spec("enterprise", "getDashboard"))
    assert caps.status == "unsupported_version"
    caps.apply(spec("enterprise", "getDashboard", version="2"))
    assert caps.require("getDashboard")["api_version"] == "2"
    caps.observe({"x-dl-api-stable-version": "3", "deprecation": "true"})
    assert caps.deprecated and caps.config.api_version == "2" and caps.stable_version == "3"


def test_scope_changes_and_fresh_runtime(tmp_path):
    configs = [config(DATALENS_TOKEN="a"), config(DATALENS_TOKEN="b"),
               config(DATALENS_TOKEN="a", DATALENS_API_VERSION="2"),
               config(DATALENS_TOKEN="a", DATALENS_TENANT_ID="second"),
               DataLensConfig(base_url="https://example.invalid/analytics", iam_token="a")]
    assert len({c.scope_id() for c in configs}) == len(configs)
    registry = RuntimeRegistry(max_entries=1)
    first = registry.get(configs[0])
    registry.get(configs[1])
    assert registry.get(configs[0]) is not first and registry.size == 1


def test_proxy_prefix_for_sdk_and_static_token(monkeypatch):
    cfg = config(DATALENS_TOKEN="static", DATALENS_YC_PROFILE="ignored",
                 DATALENS_ENABLE_TOKEN_REFRESH_ON_401="true", DATALENS_ORG_ID="wrong")
    assert not cfg.refresh_available and not cfg.org_id
    requests = []
    def invoke(transport, request):
        requests.append(request)
        return httpx.Response(403, json={"code": "DENIED"})
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", invoke)
    runtime = DataLensRuntime(cfg, api_transport=object())
    with pytest.raises(DataLensApiError) as exc:
        runtime.sdk.get_object("dashboard", "sample")
    assert error_response(exc.value)["status"] == "permission_denied"
    assert len(requests) == 1
    assert requests[0].url.path == "/analytics/rpc/getDashboard"
    assert "x-dl-org-id" not in requests[0].headers
    with pytest.raises(DataLensApiError, match="static token"):
        runtime.refresh_and_probe()
    runtime.close()


def test_feature_differences_are_measured():
    for edition, connections, sources in (("enterprise", 13, 24), ("yacloud", 29, 42)):
        native = feature_summary(OperationRegistry.load(edition))
        assert len(native["connection_types"]) == connections and len(native["source_types"]) == sources
        assert ("metricComparison" in native["features"]["createWizardChart"]) == (edition == "yacloud")


def test_public_receipt_cannot_cross_the_active_connection(monkeypatch, tmp_path):
    from datalens_dev_mcp import server
    from datalens_dev_mcp.operation_store import OperationStore

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    source = config(DATALENS_TOKEN="one")
    target = config(DATALENS_TOKEN="two")
    store = OperationStore()
    store.put({"operation_id": "same", "status": "completed", "effect": "update",
               "provider_scope": source.scope_id(), "results": [
                   {"object_id": "synthetic-private-object", "status": "completed"}]})
    monkeypatch.setattr(server.DataLensConfig, "from_env", lambda: target)
    result = server.dl_operation_get("same", include_detail=True)
    assert result["status"] == "scope_mismatch"
    assert "synthetic-private-object" not in json.dumps(result)
    assert server.dl_operation_reconcile("same")["status"] == "scope_mismatch"
    monkeypatch.setattr(server.DataLensConfig, "from_env", lambda: source)
    assert server.dl_operation_get("same", include_detail=True)["status"] == "completed"
