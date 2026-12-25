"""Regression probes for SDK extensions and configuration boundaries."""
from types import SimpleNamespace

import pytest

from datalens_dev_mcp.api.errors import InputContractError
from datalens_dev_mcp.api.runtime import DataLensRuntime
from datalens_dev_mcp.api.schemas import OperationRegistry
from datalens_dev_mcp.config import DataLensConfig
from datalens_dev_mcp.editor.validation import validate_editor_draft


def test_every_adapter_shares_runtime_transport():
    active = DataLensRuntime(DataLensConfig(), api_transport=object())
    assert active.sdk._direct_api() is active.api
    active.close()


def test_static_principal_and_tenant_do_not_inherit_a_cached_token():
    env = {"DATALENS_IAM_TOKEN": "t", "DATALENS_YC_PROFILE": "profile", "DATALENS_PRINCIPAL_ID": "p"}
    config = DataLensConfig.from_env(env)
    config.remember_refreshed_token("fresh")
    try:
        for key in ["DATALENS_PRINCIPAL_ID", "DATALENS_TENANT_ID"]:
            target = DataLensConfig.from_env({**env, key: "other"})
            assert target.iam_token == "t"
            assert target.scope_id() != config.scope_id()
    finally:
        config.forget_token()
    base = {"DATALENS_IAM_TOKEN": "t", "DATALENS_YC_PROFILE": "same"}
    assert DataLensConfig.from_env(base).scope_id() != DataLensConfig.from_env({**base, "DATALENS_IAM_TOKEN": "u"}).scope_id()


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize("variant", ["advanced-chart_node", "control_node", "table_node", "d3_node", "markdown_node"])
def test_activities_follow_the_selected_editor_contract(edition, variant):
    result = validate_editor_draft({"variant": variant, "validation_scope": "supplied_tabs",
                                    "tabs": {"activities.js": "module.exports = {};"}},
                                   registry=OperationRegistry.load(edition))
    supported = variant != "markdown_node" and (edition == "yacloud" or variant != "advanced-chart_node")
    assert result["ok"] == supported


@pytest.mark.parametrize("mask", ["***", "••••••", "<redacted>", {"$protected_value": "unverifiable"}])
def test_never_write_a_masked_secret(mask):
    from datalens_dev_mcp.api.connections import clean_connection

    latest = {"type": "postgres", "id": "one", "password": mask, "future": {"keep": True}}
    assert clean_connection({**latest, "description": "after"}, current=latest) == {
        "id": "one", "type": "postgres", "description": "after", "future": {"keep": True}}
    with pytest.raises(InputContractError):
        clean_connection(latest)


def test_legacy_read_preserves_entry_version_without_v3_rewrite():
    from datalens_dev_mcp.api.schemas import example
    from datalens_dev_mcp.objects.read import ObjectReadService

    registry = OperationRegistry.load("enterprise", "2")
    source = example(registry.get("getDashboard")["response_schema"], registry.schemas)
    calls = []
    caps = SimpleNamespace(config=SimpleNamespace(api_version="2"), registry=registry, require=registry.get)
    api = SimpleNamespace(capabilities=caps, read=lambda name, body: calls.append((name, body)) or source)
    result = ObjectReadService(api=api, sdk=None).object_get("dashboard", "synthetic", revision_id="synthetic")
    assert result["object"]["version"] == 1 and "schemeVersion" in result["object"]["data"]
    assert calls == [("getDashboard", {"dashboardId": "synthetic", "revId": "synthetic"})]


def test_run_activity_requires_client_context_on_advanced_with_activities(installation):
    from copy import deepcopy

    from test_validate_drafts import VALID_EDITOR

    site = installation()
    draft = deepcopy(VALID_EDITOR)
    tabs = draft["tabs"]
    safe = "module.exports = Editor.wrapFn(() => { Editor.runActivity({params: {id: '42'}}); });"
    tabs["prepare.js"] = safe
    result = site.invoke("editor_validate", draft=draft)
    assert not result["ok"] and "activity_tab_missing" in str(result), result
    tabs["activities.js"] = "module.exports = {sources: ({params}) => ({}), handleResponse: ({data, params}) => ({})};"
    result = site.invoke("editor_validate", draft=draft)
    assert result["ok"] and "activity_async" in str(result), result
    for src in ("Editor.runActivity({});", "Editor.wrapFn(Editor.runActivity({}));",
                "const x = Editor ['runActivity']({});"):
        tabs["prepare.js"] = src
        result = site.invoke("editor_validate", draft=draft)
        assert not result["ok"] and "activity_server_call" in str(result)
    tabs["prepare.js"] = "// Editor.runActivity()\nmodule.exports = 'Editor.runActivity()';"
    result = site.invoke("editor_validate", draft=draft)
    assert result["ok"] and "activity_async" not in str(result)
    for variant in ("control_node", "table_node", "d3_node"):
        item = {"variant": variant, "validation_scope": "supplied_tabs", "tabs": {"controls.js": safe}}
        result = validate_editor_draft(item)
        assert not result["ok"] and "activity_variant" in str(result)
    # A handler can be named and passed to wrapFn separately. Do not reject valid indirection.
    fragment = {"variant": "advanced-chart_node", "validation_scope": "supplied_tabs",
                "tabs": {"prepare.js": "const f=()=>Editor.runActivity({}); module.exports=Editor.wrapFn(f);"}}
    assert validate_editor_draft(fragment)["ok"]
    assert not validate_editor_draft(fragment, registry=OperationRegistry.load("enterprise"))["ok"]
    assert not site.calls
