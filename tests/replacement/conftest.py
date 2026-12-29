"""Offline provider boundary for closed domain tools. Unexpected I/O is a test failure."""

from __future__ import annotations

import json
import os
import tempfile
from copy import deepcopy
from pathlib import Path

import datalens_sdk
import httpx
import pytest

from datalens_dev_mcp.api.errors import DataLensApiError, InputContractError
from datalens_dev_mcp.api.runtime import DataLensRuntime
from datalens_dev_mcp.api.schemas import OperationRegistry, example
from datalens_dev_mcp.api.sdk_adapter import _ConfiguredHTTPClient
from datalens_dev_mcp.config import DataLensConfig
from datalens_dev_mcp.server import call_tool


class SyntheticInstallation:
    def __init__(self, edition, **config):
        self.registry = OperationRegistry.load(edition, config.get("api_version", "3"))
        self.calls = []
        self.routes = {}
        self.validated = set()
        self.connector_types = {}
        self.config = DataLensConfig(
            installation=edition,
            base_url="https://synthetic.invalid/bi",
            org_id="synthetic-org" if edition == "yacloud" else "",
            iam_token="" if config.get("service_account_key_file") else "synthetic-credential",
            read_retries=0,
            **config,
        )
        cls = datalens_sdk.DataLensClientYC if edition == "yacloud" else datalens_sdk.DataLensClientEnterprise
        self.http_client = _ConfiguredHTTPClient(
            self.config,
            auth=None,
            installation=edition,
            sdk_version=datalens_sdk.__version__,
            base_url=self.config.base_url,
            transport=httpx.MockTransport(self.http),
        )
        client = cls(http_client=self.http_client)
        self.runtime = DataLensRuntime(self.config, api_transport=self, sdk_client=client)

    def verify_export(self, routes, *, drift=None, reviewed_writes=()):
        registry = self.registry
        caps = self.runtime.capabilities
        if reviewed_writes:
            # Model an independently reviewed synthetic provider for positive adapter tests.
            # The shipped reference and the disabled-command tests keep their original policy.
            assert set(reviewed_writes) <= set(routes)
            ops = registry.list()
            for op in ops:
                if op["method"] in reviewed_writes:
                    assert op["effect"] == "write" and op["provider_mcp_disabled"]
                    op.update(provider_mcp_disabled=False, authorization_scope="write")
            registry = OperationRegistry(ops, schemas=registry.schemas, metadata=registry.metadata)
        caps.packaged = registry
        paths = {}
        for name in routes:
            op = registry.get(name)
            req = deepcopy(op["request_schema"])
            if drift == name:
                req = {"type": "object", "required": ["unknown"], "properties": {"unknown": {"type": "string"}}}
            paths[op["endpoint"]] = {
                "post": {
                    "parameters": op["parameters"],
                    "security": op["security"],
                    "tags": [op["group"]],
                    "x-mcp-scope": op["authorization_scope"],
                    "x-experimental": op["experimental"],
                    "x-mcp-disabled": op["provider_mcp_disabled"],
                    "requestBody": {"content": {"application/json": {"schema": req}}},
                    "responses": {"200": {"content": {"application/json": {"schema": op["response_schema"]}}}},
                }
            }
        caps.apply(
            {"info": {"version": self.config.api_version}, "paths": paths, "components": {"schemas": registry.schemas}}
        )
        assert not caps.incompatible - {drift}
        self.runtime.api.capabilities = self.runtime.sdk.capabilities = self.http_client.capabilities = caps

    def sample(self, method, *, response=True, variant=0):
        return example(
            self.registry.get(method)["response_schema" if response else "request_schema"],
            self.registry.schemas,
            variant=variant,
        )

    def call(self, method, payload, headers):
        self.calls.append((method, deepcopy(payload)))
        assert headers["x-dl-api-version"] == self.config.api_version
        assert ("x-dl-org-id" in headers) == (self.config.installation == "yacloud")
        return self.answer(method, payload)

    def answer(self, method, payload):
        if method not in self.routes:
            raise AssertionError(f"Unexpected provider method {method}")
        route = self.routes[method]
        value = route(payload) if callable(route) else route
        if isinstance(value, Exception):
            raise value
        if method == "getConnection" and isinstance(value, dict) and value.get("id"):
            self.connector_types[value["id"]] = value.get("type")
        # Partial providers and deliberate negative fixtures remain useful for error
        # tests but never count as contract evidence. No values leave the fixture.
        if method in self.registry.catalog()["operations"]:
            try:
                self.check_request(method, payload)
                self.registry.validate(method, value, response=True)
            except (InputContractError, DataLensApiError):
                pass
            else:
                self.validated.add(method)
        return deepcopy(value)

    def check_request(self, method, payload):
        kind = self.connector_types.get(payload.get("connectionId")) if method == "updateConnection" else None
        self.registry.validate(method, payload, connector_type=kind)

    def http(self, request):
        assert request.headers["x-dl-api-version"] == self.config.api_version
        method = request.url.path.rsplit("/", 1)[-1]
        payload = json.loads(request.content)
        self.calls.append((method, payload))
        return httpx.Response(200, json=self.answer(method, payload))

    def invoke(self, tool, **arguments):
        self.validated.clear()
        name = "dl_" + tool
        before = len(self.calls)
        result = call_tool(name, arguments)["structuredContent"]
        if result.get("ok") is True:
            # A denied-only endpoint must be discoverable but have no public
            # dispatcher. Count this separately from successful wire calls.
            if name == "dl_method_schema" and len(self.calls) == before:
                row = result.get("operation", {})
                if (row.get("execution_blocked") and row.get("availability") == "provider_mcp_disabled"
                        and row.get("provider_mcp_disabled") and not row.get("tool") and not row.get("implemented")):
                    _blocked.add((self.config.installation, self.config.api_version, row["method"], None))
            for method in self.validated:
                if self.registry.get(method)["tool"] == name:
                    _observed.add((self.config.installation, self.config.api_version, method, name))
        return result


@pytest.fixture
def installation(tmp_path, monkeypatch, request):
    instances = []

    def install(edition="yacloud", *, v2_export=None, **config):
        config.setdefault("api_version", getattr(request, "param", "3"))
        site = SyntheticInstallation(edition, **config)
        if config["api_version"] == "2":
            # A targeted export replaces the default schema in this installation.
            site.verify_export(**(v2_export or {"routes": site.registry.catalog()["operations"]}))
        instances.append(site)
        monkeypatch.setattr("datalens_dev_mcp.api.runtime.get_runtime", lambda *args: site.runtime)
        monkeypatch.setattr("datalens_dev_mcp.server.get_runtime", lambda *args: site.runtime)
        monkeypatch.setattr(DataLensConfig, "from_env", lambda *args, **kwargs: site.config)
        monkeypatch.setattr("datalens_dev_mcp.api.catalog.get_runtime", lambda *args: site.runtime)
        monkeypatch.setattr(
            "datalens_dev_mcp.api.catalog.peek_runtime", lambda cfg: site.runtime if cfg == site.config else None
        )
        monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
        return site

    yield install
    for site in instances:
        site.runtime.close()


@pytest.fixture(scope="session")
def verified_export(pytestconfig, tmp_path_factory):
    """Verify the fixed offline 26.10 export once. Drift and HTTP tests still run discovery."""
    from enterprise_contracts import installed_doc
    from test_enterprise_swagger import _export

    from datalens_dev_mcp.api.discovery import InstallationCapabilities

    path = _export(tmp_path_factory.mktemp("enterprise"), installed_doc(pytestconfig))
    config = DataLensConfig(installation="enterprise", base_url="https://synthetic.invalid/bi", openapi_file=path)
    caps = InstallationCapabilities(config, automatic=False)
    caps.refresh(force=True)
    assert caps.status == "verified" and not caps.incompatible, caps.diagnostics
    return caps


@pytest.fixture
def enterprise_26_10(installation, verified_export):
    site = installation("enterprise", openapi_file=verified_export.config.openapi_file)
    caps = site.http_client.capabilities = site.runtime.capabilities
    # Copy only discovery output. A test must own its schemas, permissions,
    # HTTP client, request budget, credentials, locks and operation history.
    for key in ("registry", "source", "status", "revision", "available", "changed", "incompatible",
                "disabled", "diagnostics", "new", "warnings"):
        setattr(caps, key, deepcopy(getattr(verified_export, key)))
    site.registry = caps.registry
    return site


@pytest.fixture
def wire(monkeypatch, pytestconfig, enterprise_26_10):
    from enterprise_contracts import prepare_service_account

    site = enterprise_26_10
    config = prepare_service_account(monkeypatch, pytestconfig, site)
    site.runtime.close()
    site.config = config
    site.runtime = DataLensRuntime(config)
    return site


# Collected only from closed MCP calls that both succeeded and traversed a valid
# request/response pair through their designated public owner.
_observed = set()
_blocked = set()


def pytest_sessionstart(session):
    # Collection, subprocess tests and authoring must not inherit an operator's
    # profile, secrets or receipt store. Tests opt into their own fixtures.
    _observed.clear()
    _blocked.clear()
    home = tempfile.TemporaryDirectory(prefix="datalens-offline-")
    session.config.add_cleanup(home.cleanup)
    isolated = pytest.MonkeyPatch()
    session.config.add_cleanup(isolated.undo)
    for name in list(os.environ):
        if name in {"DATALENS_TEST_PYTHON", "DATALENS_CONTRACT_EVIDENCE_DIR"}:
            continue
        if name.startswith("DATALENS_") or name in {"YC_IAM_TOKEN", "CODEX_PLUGIN_ROOT"}:
            isolated.delenv(name)
    isolated.setenv("XDG_CONFIG_HOME", str(Path(home.name) / "config"))
    isolated.setenv("XDG_STATE_HOME", str(Path(home.name) / "state"))


def pytest_addoption(parser):
    parser.addoption(
        "--enterprise-26-10-openapi",
        metavar="FILE",
        help="Run Enterprise v3 contract tests against a local 26.10 Swagger export. Never connects to that server.",
    )
    parser.addoption(
        "--verify-domain-coverage",
        action="store_true",
        help="Require a successful, schema-valid public-tool exercise for each v3 and v2 contract",
    )


def pytest_sessionfinish(session, exitstatus):
    if exitstatus or not session.config.getoption("--verify-domain-coverage"):
        return
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    if reporter:
        reporter.write_line("")
    for edition, version in (("yacloud", "3"), ("enterprise", "3"), ("yacloud", "2"), ("enterprise", "2")):
        registry = OperationRegistry.load(edition, version)
        expected = {(edition, version, op["method"], op["tool"]) for op in registry.list()}
        from datalens_dev_mcp.api.policy import BLOCKED_JOB_METHODS

        denied = {(edition, version, op["method"], None) for op in registry.list()
                  if (edition, version) == ("yacloud", "3") and op["method"] in BLOCKED_JOB_METHODS
                  and op["provider_mcp_disabled"] and not op["implemented"] and not op["tool"]}
        expected -= denied
        missing = expected - _observed
        absent_denials = denied - _blocked
        if reporter:
            restricted = sum(op["provider_mcp_disabled"] and op["implemented"] for op in registry.list())
            reporter.write_line(
                f"{edition} v{version} offline public-tool round trips: {len(expected) - len(missing)}/{len(expected)}"
                f" ({restricted} provider-disabled operations tested with synthetic permissions)"
            )
            if denied:
                reporter.write_line(f"{edition} v{version} blocked-only contracts: {len(denied & _blocked)}/{len(denied)}")
            for _, _, method, tool in sorted(missing | absent_denials):
                reporter.write_line(f"  No valid {tool} round trip for {method}")
        if missing or absent_denials:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
