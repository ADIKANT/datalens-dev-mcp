"""Offline provider boundary for closed domain tools. Unexpected I/O is a test failure."""

from __future__ import annotations

import json
from copy import deepcopy

import datalens_sdk
import httpx
import pytest

from datalens_dev_mcp.api.runtime import DataLensRuntime
from datalens_dev_mcp.api.schemas import OperationRegistry, example
from datalens_dev_mcp.config import DataLensConfig
from datalens_dev_mcp.server import call_tool


class SyntheticInstallation:
    def __init__(self, edition, **config):
        self.registry = OperationRegistry.load(edition, config.get("api_version", "3"))
        self.calls = []
        self.routes = {}
        self.config = DataLensConfig(
            installation=edition,
            base_url="https://synthetic.invalid/bi",
            org_id="synthetic-org" if edition == "yacloud" else "",
            iam_token="synthetic-credential",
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
        return deepcopy(value)

    def http(self, request):
        method = request.url.path.rsplit("/", 1)[-1]
        payload = json.loads(request.content)
        self.calls.append((method, payload))
        return httpx.Response(200, json=self.answer(method, payload))

    def invoke(self, tool, **arguments):
        return call_tool("dl_" + tool, arguments)["structuredContent"]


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
