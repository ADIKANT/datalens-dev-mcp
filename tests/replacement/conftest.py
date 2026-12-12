"""Offline provider boundary for closed domain tools. Unexpected I/O is a test failure."""

from __future__ import annotations

import json
from copy import deepcopy

import datalens_sdk
import httpx
import pytest

from datalens_dev_mcp.api.errors import DataLensApiError, InputContractError
from datalens_dev_mcp.api.runtime import DataLensRuntime
from datalens_dev_mcp.api.schemas import OperationRegistry, example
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
        client = cls(auth=None, base_url=self.config.base_url, transport=httpx.MockTransport(self.http))
        self.runtime = DataLensRuntime(self.config, api_transport=self, sdk_client=client)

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
        if self.config.api_version == "3" and method in self.registry.catalog()["operations"]:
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
        method = request.url.path.rsplit("/", 1)[-1]
        payload = json.loads(request.content)
        self.calls.append((method, payload))
        return httpx.Response(200, json=self.answer(method, payload))

    def invoke(self, tool, **arguments):
        self.validated.clear()
        name = "dl_" + tool
        result = call_tool(name, arguments)["structuredContent"]
        if result.get("ok") is True:
            for method in self.validated:
                if self.registry.get(method)["tool"] == name:
                    _observed.add((self.config.installation, method, name))
        return result


@pytest.fixture
def installation(tmp_path, monkeypatch):
    instances = []

    def install(edition="yacloud", **config):
        site = SyntheticInstallation(edition, **config)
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


# Collected only from closed MCP calls that both succeeded and traversed a valid
# request/response pair through their designated public owner.
_observed = set()


def pytest_sessionstart(session):
    _observed.clear()


def pytest_addoption(parser):
    parser.addoption(
        "--verify-domain-coverage",
        action="store_true",
        help="Require a successful, schema-valid public-tool exercise for each v3 contract",
    )


def pytest_sessionfinish(session, exitstatus):
    if exitstatus or not session.config.getoption("--verify-domain-coverage"):
        return
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    if reporter:
        reporter.write_line("")
    for edition in ("yacloud", "enterprise"):
        registry = OperationRegistry.load(edition)
        expected = {(edition, op["method"], op["tool"]) for op in registry.list()}
        missing = expected - _observed
        if reporter:
            reporter.write_line(
                f"{edition} offline public-tool round trips: {len(expected) - len(missing)}/{len(expected)}"
            )
            for _, method, tool in sorted(missing):
                reporter.write_line(f"  No valid {tool} round trip for {method}")
        if missing:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
