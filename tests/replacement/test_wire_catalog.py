"""Offline wire-contract checks. No installation or permission claims."""
import io
import json
import os
from pathlib import Path
from urllib import error, request

import pytest

from datalens_dev_mcp import server
from datalens_dev_mcp.api.client import DataLensApiClient
from datalens_dev_mcp.api.errors import DataLensApiError, InputContractError
from datalens_dev_mcp.api.schemas import OperationRegistry, example, resolve
from datalens_dev_mcp.config import DataLensConfig

EDITIONS = ("yacloud", "enterprise", "yacloud-v2", "enterprise-v2")


def catalog(edition):
    return OperationRegistry.load(edition.split("-")[0], "2" if edition.endswith("-v2") else "3")


CONTRACTS = {
    edition: {op["method"]: op["schema_digest"] for op in catalog(edition).list()}
    for edition in EDITIONS
}
CASES = [(edition, method) for edition, methods in CONTRACTS.items() for method in methods]


@pytest.fixture(scope="module")
def tools():
    return {t["name"] for t in server.list_tools()}


def _write_evidence(target, results):
    # A renamed method or a stale schema can leave every count unchanged.
    if results != CONTRACTS:
        return
    for edition, mappings in results.items():
        (target / f"{edition}.json").write_text(json.dumps(mappings, sort_keys=True), encoding="utf-8")


@pytest.fixture(scope="module")
def verified(request):
    results = {edition: {} for edition in EDITIONS}
    yield results
    target = os.environ.get("DATALENS_CONTRACT_EVIDENCE_DIR")
    if target and not request.session.testsfailed:
        _write_evidence(Path(target), results)


def test_contract_evidence_requires_the_exact_methods_and_schemas(tmp_path):
    records = {edition: methods.copy() for edition, methods in CONTRACTS.items()}
    cloud = records["yacloud"]
    expected = cloud.pop("getDashboard")
    _write_evidence(tmp_path, records)
    assert not list(tmp_path.iterdir()), "partial run"
    cloud["renamedMethod"] = expected
    _write_evidence(tmp_path, records)
    assert not list(tmp_path.iterdir()), "different method, same count"
    del cloud["renamedMethod"]
    cloud["getDashboard"] = "stale"
    _write_evidence(tmp_path, records)
    assert not list(tmp_path.iterdir()), "same method, different schema"
    cloud["getDashboard"] = expected
    _write_evidence(tmp_path, records)
    assert {p.stem: json.loads(p.read_bytes()) for p in tmp_path.glob("*.json")} == CONTRACTS


def variants(schema, registry):
    root = resolve(schema, registry.schemas)
    branches = root.get("oneOf") or root.get("anyOf") or [{}]
    for index, branch in enumerate(branches):
        sample = example(root, registry.schemas, variant=index)
        if not root:
            sample = {}
        yield sample, resolve(branch, registry.schemas) if branch else root


@pytest.mark.parametrize("edition,method", CASES)
def test_offline_wire_contract(edition, method, monkeypatch, tools, verified):
    registry = catalog(edition)
    archive = edition
    version = registry.metadata["api_version"]
    edition = edition.split("-")[0]
    op = registry.get(method)
    assert op["endpoint"] == f"/rpc/{method}" and op["http_method"] == "POST"
    assert op["installation"] == edition and op["api_version"] == version
    assert op["effect"] and op["completion"] and op["source"] and op["documentation"].startswith("https://")
    assert not op["provider_verified"] and op["permission_verified"] is None
    if op["implemented"]:
        assert op["tool"] in tools
    else:
        assert not op["tool"] and not op["backend"]
    client = DataLensApiClient(DataLensConfig(
        installation=edition, api_version=version, iam_token="synthetic", org_id="synthetic" if edition == "yacloud" else "",
        base_url="https://example.invalid/proxy", read_retries=0))
    calls = []
    body = b""
    status = 200

    def endpoint(req, **kwargs):
        headers = {k.lower(): v for k, v in req.header_items()}
        assert req.get_method() == op["http_method"]
        assert req.full_url == "https://example.invalid/proxy" + op["endpoint"]
        assert headers["x-dl-api-version"] == op["api_version"]
        assert ("x-dl-org-id" in headers) == (edition == "yacloud")
        assert ("authorization" in headers) == (method != "exchangeServiceAccountToken")
        assert "x-dl-audit-mode" not in headers
        calls.append(json.loads(req.data))
        if status != 200:
            raise error.HTTPError(req.full_url, status, "denied", {}, io.BytesIO(b"synthetic-secret"))
        return io.BytesIO(body)

    monkeypatch.setattr(request, "urlopen", endpoint)
    if not op["implemented"]:
        from datalens_dev_mcp.api.policy import BLOCKED_JOB_METHODS

        assert method in BLOCKED_JOB_METHODS and op["provider_mcp_disabled"]
        for sample, _ in variants(op["request_schema"], registry):
            registry.validate(method, sample)
            with pytest.raises(DataLensApiError) as blocked:
                (client.read if op["readonly"] else client.write)(method, sample)
            assert blocked.value.remote_code == "provider_mcp_disabled"
            assert blocked.value.dispatch_state == "not_dispatched"
        for reply, _ in variants(op["response_schema"], registry):
            registry.validate(method, reply, response=True)
        assert not calls
        verified[archive][method] = op["schema_digest"]
        return
    if method == "exchangeServiceAccountToken":
        # The actual JWT exchange uses its own unauthenticated request. See the PS256 tests.
        def invoke(value):
            return client.transport.call(method, value, {"x-dl-api-version": "3"})
    else:
        def invoke(value):
            return (client.read if op["readonly"] else client.write)(method, value)

    replies = list(variants(op["response_schema"], registry))
    body = json.dumps(replies[0][0]).encode()
    for sample, branch in variants(op["request_schema"], registry):
        if method == "createConnection":
            root = resolve(op["request_schema"], registry.schemas)
            if root.get("discriminator", {}).get("mapping") and sample["type"] not in root["discriminator"]["mapping"]:
                with pytest.raises(InputContractError):
                    registry.validate(method, sample)
                continue
        registry.validate(method, sample)
        with pytest.raises(InputContractError):
            registry.validate(method, {**sample, "unknownTopLevelField": 1})
        if required := branch.get("required"):
            with pytest.raises(InputContractError):
                registry.validate(method, {k: v for k, v in sample.items() if k != required[0]})
        assert invoke(sample) == replies[0][0]
        assert calls[-1] == sample
    assert calls
    for reply, _ in replies:
        registry.validate(method, reply, response=True)
        body = json.dumps(reply).encode()
        assert invoke(calls[-1]) == reply
    with pytest.raises(DataLensApiError):
        registry.validate(method, False, response=True)
    body = b"false"
    with pytest.raises(DataLensApiError):
        invoke(calls[-1])
    for status in (401, 403, 404, 409, 422, 429, 500):
        count = len(calls)
        with pytest.raises(DataLensApiError) as failed:
            invoke(calls[-1])
        assert failed.value.http_status == status and "synthetic-secret" not in str(failed.value)
        assert len(calls) == count + 1
    verified[archive][method] = op["schema_digest"]


def test_all_bundled_examples_are_valid():
    for edition in EDITIONS:
        registry = catalog(edition)
        for row in registry.list():
            operation = registry.schema(row["method"])
            registry.validate(row["method"], operation["example"])
            assert len(json.dumps(operation["example"])) < 8192
