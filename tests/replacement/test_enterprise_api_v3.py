"""Run the same named contracts with the synthetic variant and with a local Enterprise v3 export."""

from copy import deepcopy

import pytest
from enterprise_contracts import installed_doc
from test_enterprise_26_10 import EXCHANGE, _capabilities

from datalens_dev_mcp.api.errors import DataLensApiError
from datalens_dev_mcp.api.schemas import OperationRegistry

REVIEWED_DRIFT = (
    "createConnection", "createDataset", EXCHANGE, "getConnection", "getDataset", "getEditorChart",
    "getEntries", "getPermissionsBulk", "getQLChart", "getReport", "getTenantDetails", "getWorkbookEntries",
    "listCollectionAccessBindings", "listSharedEntryAccessBindings", "listWorkbookAccessBindings",
    "updateConnection", "updateDataset", "validateDataset",
)


def test_offline_fixture_preserves_discovery_and_isolates_changes(enterprise_26_10, verified_export):
    site = enterprise_26_10
    actual = site.runtime.capabilities
    assert actual is site.runtime.sdk.capabilities is site.runtime.api.capabilities is site.http_client.capabilities
    assert actual.info() == {**verified_export.info(), "provider_scope": site.config.scope_id()}
    assert site.registry is actual.registry
    assert actual.state(EXCHANGE) == "provider_mcp_disabled"
    assert actual.require("getDataset")["permission_verified"] is None
    actual.disabled.clear()
    actual.registry.schemas["ConnectionRead"].clear()
    assert verified_export.state(EXCHANGE) == "provider_mcp_disabled"
    assert verified_export.registry.schemas["ConnectionRead"]["oneOf"]


@pytest.fixture(scope="module")
def compatibility(pytestconfig):
    original = installed_doc(pytestconfig)
    changed = deepcopy(original)
    for method in REVIEWED_DRIFT:
        op = changed["paths"]["/rpc/" + method]["post"]
        if method == EXCHANGE:
            op["security"] = [{"unreviewed": []}]
        else:
            op["requestBody"] = {"content": {"application/json": {"schema": {
                "type": "object", "required": ["unreviewed"], "properties": {"unreviewed": {"type": "string"}}
            }}}}
    return _capabilities(original), _capabilities(changed)


@pytest.mark.parametrize("method", REVIEWED_DRIFT)
def test_26_10_reviewed_variants_reject_further_contract_drift(compatibility, method):
    accepted, rejected = compatibility
    assert accepted.status == "verified" and not accepted.incompatible
    if method == EXCHANGE:
        assert accepted.state(method) == "provider_mcp_disabled"
        accepted.check_credential_exchange()
        with pytest.raises(DataLensApiError) as blocked:
            accepted.require(method)
        assert blocked.value.remote_code == "provider_mcp_disabled"
    else:
        assert accepted.state(method) == "available"
        actual = accepted.require(method)
        catalog = "yacloud" if method == "getTenantDetails" else "enterprise"
        reviewed = OperationRegistry.load(catalog).get(method)
        for key in ("effect", "authorization_scope", "tool", "readonly", "implemented"):
            assert actual[key] == reviewed[key]
        assert actual["permission_verified"] is None
    with pytest.raises(DataLensApiError) as drift:
        rejected.check_credential_exchange() if method == EXCHANGE else rejected.require(method)
    assert drift.value.remote_code == "schema_mismatch" and drift.value.dispatch_state == "not_dispatched"


def test_binding_without_delegation_rechecks_permissions_and_unrelated_consumers(enterprise_26_10):
    from test_shared_entries import exercise_shared_link

    exercise_shared_link(enterprise_26_10, "workbook")
    assert ("createSharedEntryBinding", {"sourceId": "source", "targetId": "target", "delegation": False}) in enterprise_26_10.calls


@pytest.mark.parametrize("family,subtype", [
    ("EditorChart", "advanced-chart_node"), ("EditorChart", "table_node"), ("EditorChart", "control_node"),
    ("WizardChart", "metric_wizard_node"), ("WizardChart", "table_wizard_node"), ("Dashboard", "dash"),
])
def test_service_account_create_save_publish_and_reopen_both_branches(wire, family, subtype):
    from test_public_provider_objects import _dataset, _state
    from test_public_provider_writes import _draft

    assert wire.invoke("auth_check")["ok"]
    assert wire.invoke("auth_refresh", allow_browser=False)["ok"]
    assert len(wire.tokens) == 2
    state = _state(wire, family)["entry"]
    draft = _draft(family)
    kind = draft["object_type"]
    if family == "EditorChart":
        state.update(type=subtype)
        draft["variant"] = subtype
        if subtype == "control_node":
            draft["tabs"] = {"controls.js": "module.exports = {controls: []};"}
        if subtype == "advanced-chart_node":
            draft["tabs"] = {"meta.json": "{}", "params.js": "module.exports = {};",
                             "sources.js": "module.exports = {};", "prepare.js": "module.exports = {};"}
    if family == "WizardChart":
        wire.routes["getDataset"] = _dataset()
        state["type"] = subtype
        if subtype == "metric_wizard_node":
            draft["wizard"] = {"dataset_id": "dataset", "visualization": "indicator", "roles": {"measures": ["field"]}}

    revisions = {}
    pointers = {"saved": "first", "published": "first"}
    writes = []

    def read(body):
        choice = body.get("revId") or pointers[body.get("branch", "saved")]
        assert body.get("chartId", body.get("dashboardId")) == kind
        return {"entry": dict(deepcopy(revisions[choice]), savedId=pointers["saved"],
                              publishedId=pointers["published"], revId=choice)}

    def create(body):
        data = body.get("entry", body)
        assert data["name"] == "Page" and data["workbookId"] == "book" and not revisions
        if family == "EditorChart":
            assert data["type"] == subtype
        if family == "WizardChart":
            assert "metricComparison" not in data["data"]["visualization"]
        if subtype == "table_wizard_node":
            assert data["data"]["visualization"]["chartSettings"]["totals"] == "off"
        writes.append("create")
        revisions["first"] = dict(state, data=deepcopy(data["data"]))
        for key in ("meta", "links", "annotation"):
            if key in data:
                revisions["first"][key] = deepcopy(data[key])
        return read({"chartId": kind})

    def update(body):
        data = body.get("entry", body)
        assert data.get("entryId", data.get("chartId")) == kind
        writes.append(body["mode"])
        if body["mode"] == "save":
            assert "revId" not in data and "second" not in revisions
            next_state = deepcopy(revisions["first"])
            for key in ("data", "annotation", "links", "meta"):
                if key in data:
                    next_state[key] = deepcopy(data[key])
            revisions["second"] = next_state
            pointers["saved"] = "second"
        else:
            assert body["mode"] == "publish" and data["revId"] == "second"
            pointers["published"] = data["revId"]
        return read({"chartId": kind})

    wire.routes.update({"get" + family: read, "create" + family: create, "update" + family: update})
    target = {"object_type": kind, "object_id": kind}
    result = wire.invoke("object_create", drafts=[draft], destination={"workbook_id": "book"}, operation_id="create")
    item = result["results"][0]
    assert result["ok"] and item["write_verified"], (item.get("code"), item.get("readback_diff"))
    assert {"create" + family, "get" + family} <= wire.validated
    before = deepcopy(revisions["first"])
    patch = {"annotation": {"description": "Checked"}}
    if subtype == "table_wizard_node":
        patch = {"data": {"visualization": {"chartSettings": {"totals": "on"}}}}
    if family == "Dashboard":
        patch = {"entry": patch}
    if family == "EditorChart":
        patch = {"data": {"controls": "module.exports = {controls: [], changed: true};"} if subtype == "control_node"
                 else {"prepare": "module.exports = [2];"}}
    change = dict(target, expected_revision="first", patch=patch)
    saved = wire.invoke("object_update", changes=[change], operation_id="save")
    assert saved["ok"] and saved["results"][0]["write_verified"], saved
    assert "update" + family in wire.validated
    assert revisions["first"] == before and revisions["second"] != before
    assert "first" == pointers["published"] != pointers["saved"]
    old = wire.invoke("object_get", **target, branch="published")
    assert old["ok"] and old["identity"]["revision_id"] == "first"
    assert not wire.invoke("object_publish", targets=[dict(target, expected_saved_revision="first")],
                           operation_id="stale")["ok"]
    assert writes == ["create", "save"]
    publish = {"targets": [dict(target, expected_saved_revision="second")], "operation_id": "publish"}
    result = wire.invoke("object_publish", **publish)
    assert result["ok"] and result["results"][0]["write_verified"], result
    assert wire.invoke("object_publish", **publish)["ok"]
    assert writes == ["create", "save", "publish"] and len(revisions) == 2
    for branch in ("saved", "published"):
        current = wire.invoke("object_get", **target, branch=branch)
        assert current["ok"] and current["identity"]["revision_id"] == "second"
        row = current["object"].get("entry", current["object"])
        assert row["savedId"] == row["publishedId"] == row["revId"] == "second"
        assert row["data"] == revisions["second"]["data"]
        if subtype == "table_wizard_node":
            assert row["data"]["visualization"]["chartSettings"]["totals"] == "on"
    assert len(wire.tokens) == 2


@pytest.mark.parametrize("interruption", ["rejected", "missing_ack", "missing_readback"])
def test_service_account_partial_create_recovers_only_what_is_safe(wire, interruption):
    from io import BytesIO
    from urllib.error import HTTPError

    import httpx
    from test_public_provider_objects import _state
    from test_public_provider_writes import _draft

    entries, attempts = {}, []
    interrupted = False

    def create(body):
        nonlocal interrupted
        entry = body["entry"]
        name = entry["name"]
        attempts.append(name)
        assert name not in entries
        if name == "Two" and interruption == "rejected" and not interrupted:
            interrupted = True
            raise HTTPError("https://example.invalid", 400, "bad input", {}, BytesIO(b"{}"))
        row = _state(wire, "EditorChart")["entry"]
        row.update(data=deepcopy(entry["data"]), entryId=name, key=name, type=entry["type"])
        entries[name] = {"entry": row}
        if name == "Two" and interruption == "missing_ack":
            raise httpx.ReadTimeout("Synthetic connection lost after acceptance")
        return entries[name]

    def read(body):
        nonlocal interrupted
        if body["chartId"] == "Two" and interruption == "missing_readback" and not interrupted:
            interrupted = True
            raise HTTPError("https://example.invalid", 503, "unavailable", {}, BytesIO(b"{}"))
        return entries[body["chartId"]]

    wire.routes.update(createEditorChart=create, getEditorChart=read)
    drafts = [dict(_draft("EditorChart"), name=k, client_ref=k) for k in ("One", "Two")]
    batch = {"drafts": drafts, "destination": {"workbook_id": "book"}, "operation_id": "batch"}
    first = wire.invoke("object_create", **batch)
    assert [row["status"] for row in first["results"]] == [
        "completed", "failed" if interruption == "rejected" else "uncertain"], first
    assert attempts == ["One", "Two"]
    if interruption == "rejected":
        assert wire.invoke("object_create", **batch)["ok"]
        assert attempts == ["One", "Two", "Two"]
    else:
        repeat = wire.invoke("object_create", drafts=[dict(drafts[1], client_ref="different")],
                             destination=batch["destination"], operation_id="split")
        assert not repeat["ok"] and repeat["dispatch_state"] == "not_dispatched"
        wire.calls.clear()
        reconciled = wire.invoke("operation_reconcile", operation_id="batch")
        assert not reconciled["write_replayed"] and all(k.startswith("get") for k, _ in wire.calls)
        assert reconciled["ok"] is (interruption == "missing_readback"), reconciled
        assert wire.invoke("object_create", **batch)["ok"] is reconciled["ok"]
        assert attempts == ["One", "Two"]
    assert set(entries) == {"One", "Two"}
