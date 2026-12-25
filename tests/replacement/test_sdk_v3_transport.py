"""Public handlers using the installed SDK; only HTTP and configuration are synthetic."""

import json
import runpy
from copy import deepcopy
from io import BytesIO
from pathlib import Path

import datalens_sdk
import httpx
import pytest
from private_files import permissions

from datalens_dev_mcp.api.runtime import DataLensRuntime
from datalens_dev_mcp.api.sdk_adapter import SdkAdapter
from datalens_dev_mcp.config import DataLensConfig
from datalens_dev_mcp.server import call_tool as _call_tool


def call_tool(name, arguments):
    return _call_tool(name, arguments)["structuredContent"]


def dataset_state():
    return {
        "id": "synthetic-dataset",
        "revId": "A1",
        "dataset": {
            "revision_id": "I1",
            "description": "before",
            "sources": [],
            "source_avatars": [],
            "avatar_relations": [],
            "result_schema": [
                {"guid": "one", "title": "Duplicate", "cast": "string", "type": "DIMENSION", "calc_mode": "direct"},
                {
                    "guid": "two",
                    "title": "Duplicate",
                    "cast": "float",
                    "type": "MEASURE",
                    "calc_mode": "direct",
                    "aggregation": "sum",
                },
            ],
            "obligatory_filters": [],
            "rls2": {},
            "future": {"revision": "business-value", "empty": [], "text": "", "null": None},
        },
    }


class Provider:
    def __init__(self, state):
        self.state = deepcopy(state)
        self.requests = []
        self.writes = []
        self.after_write = None
        self.before_read = None
        self.reads = 0

    def handle(self, request):
        payload = json.loads(request.content)
        method = request.url.path.rsplit("/", 1)[-1]
        self.requests.append((method, payload, dict(request.headers)))
        if method.startswith("get"):
            self.reads += 1
            if self.before_read:
                self.before_read(self, self.reads)
        elif method.startswith(("create", "update")):
            self.writes.append((method, payload))
            if method == "updateDataset":
                self.state["dataset"] = deepcopy(payload["data"]["dataset"])
                self.state["revId"] = "A2"
                self.state["dataset"]["revision_id"] = "I2"
            elif method == "createWizardChart":
                self.state = wizard_state(payload["data"])
            elif method == "updateHtmlPage":
                if payload.get("mode") == "publish":
                    self.state["publishedId"] = payload["revId"]
            elif method == "updateWizardChart":
                # revId selects an existing revision; it is not a save CAS.
                # Ordinary saves must omit it to persist their proposed data.
                if "revId" not in payload:
                    self.state["data"] = deepcopy(payload["data"])
                self.state["revId"] = payload.get("revId", "S3")
                if payload.get("mode") == "publish":
                    self.state["publishedId"] = self.state["revId"]
            elif method == "updateEditorChart":
                if "revId" not in payload["entry"]:
                    self.state["data"] = deepcopy(payload["entry"]["data"])
                self.state["revId"] = payload["entry"].get("revId", "S3")
                if payload.get("mode") == "publish":
                    self.state["publishedId"] = self.state["revId"]
            elif method == "updateDashboard":
                self.state["entry"]["data"] = deepcopy(payload["entry"]["data"])
                if "annotation" in payload["entry"]:
                    self.state["entry"]["annotation"] = deepcopy(payload["entry"]["annotation"])
                if payload.get("mode") == "publish":
                    self.state["entry"]["publishedId"] = payload["entry"].get("revId", "S3")
                self.state["entry"]["revId"] = payload["entry"].get("revId", "S3")
            if method in {"updateWizardChart", "updateEditorChart", "updateDashboard"} and payload.get("mode") == "save":
                # A successful save advances the saved pointer, not the published pointer.
                document = self.state.get("entry", self.state)
                document["savedId"] = document["revId"]
            if self.after_write:
                self.after_write(self)
        value = deepcopy(self.state)
        if method.endswith("Dataset") and "revId" in value:
            value.setdefault("savedId", value["revId"])
        if method.endswith(("WizardChart", "EditorChart")) and "entry" not in value:
            value = {"entry": value}
        return httpx.Response(200, json=value)


@pytest.fixture
def install_runtime(monkeypatch, tmp_path):
    runtimes = []

    def install(provider, installation="yacloud"):
        # Runtime injection is configuration only. Both transports execute the
        # real public handler, services, SDK conversion, and error normalization.
        config = DataLensConfig(
            installation=installation,
            base_url="https://synthetic.invalid",
            org_id="synthetic-org",
            iam_token="synthetic-token",
        )
        cls = datalens_sdk.DataLensClientYC if installation == "yacloud" else datalens_sdk.DataLensClientEnterprise
        client = cls(auth=None, base_url=config.base_url, transport=httpx.MockTransport(provider.handle))
        runtime = DataLensRuntime(config, sdk_client=client)
        runtimes.append(runtime)
        monkeypatch.setattr("datalens_dev_mcp.api.runtime.get_runtime", lambda *args: runtime)
        monkeypatch.setattr("datalens_dev_mcp.server.get_runtime", lambda *args: runtime)
        monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))

        def direct(request, **kwargs):
            response = provider.handle(
                httpx.Request("POST", request.full_url, content=request.data, headers=dict(request.header_items()))
            )
            return BytesIO(response.content)

        monkeypatch.setattr("datalens_dev_mcp.api.client.request.urlopen", direct)
        return runtime

    yield install
    for runtime in runtimes:
        runtime.close()


def update(object_type, object_id, patch, operation="sdk-v3-update", **extra):
    return call_tool(
        "dl_object_update",
        {
            "changes": [{"object_type": object_type, "object_id": object_id, "patch": patch, **extra}],
            "operation_id": operation,
        },
    )


@pytest.mark.parametrize("installation", ["yacloud", "enterprise"])
def test_public_dataset_full_state_and_reconcile(install_runtime, installation):
    initial = dataset_state()
    initial["dataset"]["obligatory_filters"] = [{"field": "one", "value": "manual"}]
    provider = Provider(initial)
    install_runtime(provider, installation)
    desired = deepcopy(initial["dataset"])
    desired["description"] = "after"
    result = update("dataset", "synthetic-dataset", {"dataset": desired})
    assert result["results"][0]["status"] == "completed", json.dumps(result, indent=2)
    assert provider.writes == [("updateDataset", {"datasetId": "synthetic-dataset", "data": {"dataset": desired, "mode": "save"}})]
    assert provider.state["dataset"]["future"] == initial["dataset"]["future"]
    assert all(headers["x-dl-api-version"] == "3" for _, _, headers in provider.requests)
    call_tool("dl_operation_reconcile", {"operation_id": "sdk-v3-update"})
    assert len(provider.writes) == 1
    reads = provider.reads
    unchanged = update("dataset", "synthetic-dataset", {"dataset": {"description": "after"}}, operation="no-change")
    assert unchanged["results"][0]["code"] == "no_change"
    assert unchanged["results"][0]["evidence"] == "fresh_saved_read_no_write"
    assert provider.reads == reads + 1 and len(provider.writes) == 1
    assert provider.state["dataset"]["obligatory_filters"] == initial["dataset"]["obligatory_filters"]
    assert result["results"][0]["changed_fields"] == ["/dataset/description"]


def test_dataset_saved_published_history_and_content_publish(install_runtime):
    class DatasetBranches(Provider):
        def __init__(self):
            super().__init__(dataset_state())
            self.saved, self.published = "A1", "P1"
            self.history = {"A1": deepcopy(self.state), "P1": deepcopy(self.state)}
            self.history["P1"]["dataset"]["description"] = "published-before"

        def handle(self, request):
            payload = json.loads(request.content)
            method = request.url.path.rsplit("/", 1)[-1]
            self.requests.append((method, payload, dict(request.headers)))
            if method == "updateDataset":
                self.writes.append((method, payload))
                assert payload["data"]["dataset"]["revision_id"] == self.history[self.saved]["dataset"]["revision_id"]
                revision = f"A{len(self.writes) + 1}"
                self.history[revision] = {"id": "synthetic-dataset", "dataset": deepcopy(payload["data"]["dataset"])}
                self.history[revision]["dataset"]["revision_id"] = f"I{len(self.writes) + 1}"
                self.saved = revision
                if payload["data"]["mode"] == "publish":
                    self.published = revision
            elif method == "getDataset":
                revision = payload.get("rev_id") or self.saved
            else:
                raise AssertionError(method)
            value = deepcopy(self.history[revision])
            value.update(revId=revision, savedId=self.saved, publishedId=self.published)
            return httpx.Response(200, json=value)

    provider = DatasetBranches()
    install_runtime(provider)
    def read(branch="saved", revision=None):
        args = {"object_type": "dataset", "object_id": "synthetic-dataset", "branch": branch}
        if revision:
            args["revision_id"] = revision
        return call_tool("dl_object_get", args)
    assert read("published")["object"]["dataset"]["description"] == "published-before"
    assert read()["object"]["dataset"]["description"] == "before"
    saved = update("dataset", "synthetic-dataset", {"dataset": {"description": "saved-after"}}, operation="branch-save")
    assert saved["results"][0]["write_verified"] is True, saved
    assert provider.published == "P1"
    published = call_tool("dl_object_update", {"changes": [{"object_type": "dataset", "object_id": "synthetic-dataset",
        "expected_revision": "A2", "patch": {"dataset": {"description": "published-after"}}}],
        "delivery_mode": "publish", "operation_id": "content-publish"})
    assert published["results"][0]["write_verified"] is True, published
    assert provider.published == provider.saved == "A3"
    assert read("published")["object"]["dataset"]["description"] == "published-after"
    assert read(revision="A1")["object"]["dataset"]["description"] == "before"
    assert [payload["data"]["mode"] for _, payload in provider.writes] == ["save", "publish"]


def test_source_refresh_preserves_guid_formula_and_requires_explicit_save(install_runtime):
    initial = dataset_state()
    initial["dataset"]["sources"] = [{"id": "source-guid", "valid": True,
        "parameters": {"sql": "SELECT amount, category FROM synthetic"},
        "raw_schema": [{"name": "amount", "user_type": "float"}]}]
    initial["dataset"]["source_avatars"] = [{"id": "avatar-guid", "source_id": "source-guid"}]
    for field in initial["dataset"]["result_schema"]:
        field.update(title=field["guid"], valid=True)
    initial["dataset"]["result_schema"][1].update(calc_mode="formula", formula="SUM([one])")
    class RefreshProvider(Provider):
        def handle(self, request):
            payload = json.loads(request.content)
            if request.url.path.endswith("validateDataset"):
                assert payload["data"]["updates"] == [{"action": "refresh_source", "source": {
                    "id": "source-guid", "force_update_fields": False}}]
                validated = deepcopy(payload["data"]["dataset"])
                validated["component_errors"] = {"items": []}
                validated["sources"][0]["raw_schema"].append({"name": "category", "user_type": "string"})
                return httpx.Response(200, json={"dataset": validated})
            return super().handle(request)
    provider = RefreshProvider(initial)
    install_runtime(provider)
    result = call_tool("dl_dataset_validate", {"dataset_id": "synthetic-dataset", "provider": True,
        "refresh_source_ids": ["source-guid"], "include_provider_state": True})
    assert result["ok"] is True and result["persisted"] is False, result
    assert provider.writes == []
    validated = result["validated_dataset"]
    assert validated["result_schema"] == initial["dataset"]["result_schema"]
    assert validated["source_avatars"] == initial["dataset"]["source_avatars"]
    assert len(validated["sources"][0]["raw_schema"]) == 2
    saved = update("dataset", "synthetic-dataset", {"dataset": validated}, expected_revision="A1")
    assert saved["results"][0]["write_verified"] is True, saved
    assert provider.state["dataset"]["result_schema"] == initial["dataset"]["result_schema"]


def test_dataset_content_publish_requires_a_new_observed_revision(install_runtime):
    initial = dataset_state()
    initial["publishedId"] = "A1"
    provider = Provider(initial)
    provider.after_write = lambda value: setattr(value, "state", deepcopy(initial))
    install_runtime(provider)
    result = call_tool("dl_object_update", {"changes": [{"object_type": "dataset", "object_id": "synthetic-dataset",
        "patch": {"dataset": {"description": "before"}}}], "delivery_mode": "publish"})
    assert len(provider.writes) == 1
    assert result["results"][0].get("write_verified") is not True
    assert result["results"][0]["verification_checks"]["revision"] is False


def test_public_dataset_wrong_business_revision_is_mismatch(install_runtime):
    provider = Provider(dataset_state())
    install_runtime(provider)
    provider.after_write = lambda p: p.state["dataset"]["future"].update(revision="wrong")
    result = update("dataset", "synthetic-dataset", {"dataset": {"future": {"revision": "requested"}}})
    assert result["results"][0]["code"] == "readback_mismatch", json.dumps(result, indent=2)


def test_public_dataset_stale_then_fresh_patch_preserves_manual_filter(install_runtime):
    provider = Provider(dataset_state())
    install_runtime(provider)

    def drift(p, count):
        if count == 2:
            p.state["revId"] = "A-manual"
            p.state["dataset"]["revision_id"] = "I-manual"
            p.state["dataset"]["obligatory_filters"] = [{"field": "one", "value": "manual"}]

    provider.before_read = drift
    stale = update("dataset", "synthetic-dataset", {"dataset": {"description": "after"}}, expected_revision="A1")
    assert stale["results"][0]["code"] == "revision_conflict", stale
    assert not provider.writes
    fresh = update(
        "dataset",
        "synthetic-dataset",
        {"dataset": {"description": "after"}},
        operation="fresh",
        expected_revision="A-manual",
    )
    assert fresh["results"][0]["status"] == "completed", fresh
    assert provider.writes[0][1]["data"]["dataset"]["obligatory_filters"][0]["value"] == "manual"


def test_enterprise_configuration_uses_own_client_and_no_cloud_org_header(monkeypatch, tmp_path):
    config = DataLensConfig.from_env(
        {
            "XDG_CONFIG_HOME": str(tmp_path),
            "DATALENS_INSTALLATION": "enterprise",
            "DATALENS_API_BASE_URL": "https://enterprise.invalid",
            "DATALENS_TOKEN": "synthetic-enterprise",
        }
    )
    adapter = SdkAdapter(config)
    client = adapter._sdk_client()
    assert isinstance(client, datalens_sdk.DataLensClientEnterprise)
    from datalens_dev_mcp.api.client import DataLensApiClient

    headers = DataLensApiClient(config)._headers("getWorkbooksList")
    assert headers["authorization"] == "Bearer synthetic-enterprise"
    assert headers["x-dl-api-version"] == "3"
    assert "x-dl-org-id" not in headers
    adapter.close()


@pytest.mark.parametrize(
    "env",
    [
        {"DATALENS_INSTALLATION": "enterprise"},
        {"DATALENS_INSTALLATION": "unknown"},
        {"DATALENS_INSTALLATION": "enterprise", "DATALENS_API_BASE_URL": "https://api.datalens.tech"},
    ],
)
def test_invalid_installation_has_no_cloud_fallback(env, tmp_path):
    with pytest.raises(ValueError):
        DataLensConfig.from_env({"XDG_CONFIG_HOME": str(tmp_path), **env})


def test_public_wizard_guid_payload_v1_and_unsupported_setter(install_runtime):
    provider = Provider(dataset_state())
    install_runtime(provider)
    draft = {
        "client_ref": "table",
        "object_type": "wizard_chart",
        "name": "Synthetic",
        "wizard": {
            "dataset_id": "synthetic-dataset",
            "visualization": "flat_table",
            "roles": {"columns": ["two", "one"]},
        },
    }
    result = call_tool(
        "dl_object_create",
        {"drafts": [draft], "destination": {"workbook_id": "synthetic-workbook"}, "operation_id": "wizard-create"},
    )
    assert result["results"][0]["status"] == "completed", json.dumps(result, indent=2)
    data = provider.writes[0][1]["data"]
    assert provider.state["version"] == 1
    assert [field["guid"] for field in data["visualization"]["columns"]["items"]] == ["two", "one"]
    assert data["sources"]["datasetsIds"] == ["synthetic-dataset"]
    assert "template" not in data and "placeholders" not in data
    assert "two" in json.dumps(data) and "one" in json.dumps(data)
    provider.state = dataset_state()
    draft["wizard"]["legend"] = "show"
    result = call_tool(
        "dl_object_create",
        {"drafts": [draft], "destination": {"workbook_id": "synthetic-workbook"}, "operation_id": "unsupported-setter"},
    )
    assert result["results"][0]["code"] == "input_error", json.dumps(result, indent=2)
    assert len(provider.writes) == 1


def editor_state():
    return {
        "entryId": "synthetic-editor",
        "type": "table_node",
        "revId": "S2",
        "data": {
            "meta": '{"alias":"synthetic-dataset"}',
            "params": "",
            "sources": "module.exports={};",
            "prepare": "module.exports=[];",
            "config": "module.exports={};",
            "secrets": {"password": "NEVER-TRANSMIT-SYNTHETIC"},
        },
        "links": {"alias": "synthetic-dataset"},
    }


@pytest.mark.parametrize("operation", ["absent", None, {"id": "async-operation", "done": False}])
@pytest.mark.parametrize("read_failure", [False, True])
def test_connection_create_response_retains_id_and_never_recreates(install_runtime, operation, read_failure):
    class ConnectionProvider(Provider):
        def handle(self, request):
            method = request.url.path.rsplit("/", 1)[-1]
            if method == "createConnection":
                self.writes.append((method, json.loads(request.content)))
                self.state.update(json.loads(request.content))
                response = {"id": "synthetic-connection"}
                if operation != "absent":
                    response["operation"] = operation
                return httpx.Response(200, json=response)
            if read_failure:
                return httpx.Response(403, json={"code": "FORBIDDEN"})
            return super().handle(request)

    provider = ConnectionProvider({"id": "synthetic-connection", "type": "clickhouse", "name": "Synthetic"})
    install_runtime(provider)
    args = {"drafts": [{"object_type": "connection", "client_ref": "connection", "name": "Synthetic",
                        "snapshot": {"id": "source", "name": "Synthetic", "type": "clickhouse", "host": "synthetic.invalid",
                                     "port": 8443, "username": "synthetic"}}],
            "destination": {"workbook_id": "synthetic-workbook"}, "operation_id": "connection-response"}
    result = call_tool("dl_object_create", args)
    row = result["results"][0]
    assert row.get("target", {}).get("object_id") == "synthetic-connection", result
    if isinstance(operation, dict):
        assert row["code"] == "connection_operation_incomplete", result
        reconciled = call_tool("dl_operation_reconcile", {"operation_id": "connection-response"})
        assert reconciled["status"] == "uncertain"
    elif read_failure:
        assert result["status"] == "uncertain", result
    else:
        assert result["status"] == "completed", result
    call_tool("dl_object_create", args)
    assert len(provider.writes) == 1


def test_public_editor_one_tab_preserves_others_and_strips_secrets(install_runtime):
    provider = Provider(editor_state())
    provider.state["data"]["futureTab"] = {"manual": "preserve"}
    install_runtime(provider)
    result = update("editor_chart", "synthetic-editor", {"data": {"prepare": "module.exports=[1];"}})
    assert result["results"][0]["status"] == "completed", json.dumps(result, indent=2)
    data = provider.writes[0][1]["entry"]["data"]
    assert data["meta"] == editor_state()["data"]["meta"]
    assert data["sources"] == editor_state()["data"]["sources"]
    assert data["params"] == ""
    assert data["futureTab"] == {"manual": "preserve"}
    assert "secrets" not in data
    assert "NEVER-TRANSMIT" not in json.dumps(result)


@pytest.mark.parametrize("variant, supported", [("table_node", True), ("d3_node", True),
                                               ("control_node", True), ("markdown_node", False),
                                               ("advanced-chart_node", True)])
def test_public_editor_activities_carrier_preserves_subtype_contract(install_runtime, variant, supported):
    provider = Provider(editor_state())
    provider.state["type"] = variant
    install_runtime(provider)
    result = update("editor_chart", "synthetic-editor", {"data": {"activities": "module.exports={};"}})
    if supported:
        assert result["status"] == "completed", result
        data = provider.writes[0][1]["entry"]["data"]
        assert data["activities"] == "module.exports = {};"
        assert data["sources"] == editor_state()["data"]["sources"]
    else:
        assert result["results"][0]["code"] == "input_error", result
        assert not provider.writes


@pytest.mark.parametrize("value", [{"not": "a source string"}, ["source"], 42, None])
def test_public_editor_changed_tab_requires_generated_carrier_type(install_runtime, value):
    provider = Provider(editor_state())
    install_runtime(provider)
    result = update("editor_chart", "synthetic-editor", {"data": {"prepare": value}})
    assert result["results"][0]["code"] == "input_error", json.dumps(result, indent=2)
    assert not provider.writes


@pytest.mark.parametrize("drift", ["guid", "order", "second_page", "none"])
def test_public_preview_rejects_schema_drift_on_every_page(install_runtime, drift):
    class PreviewProvider(Provider):
        def handle(self, request):
            self.requests.append(json.loads(request.content))
            guids = ["one", "two"]
            if drift == "guid":
                guids = ["two", "two"]
            elif drift == "order" or (drift == "second_page" and len(self.requests) == 2):
                guids = ["two", "one"]
            return httpx.Response(200, json={
                "schema": [{"guid": guid, "name": "Duplicate", "type": "string"} for guid in guids],
                "rows": [["value", 99]],
            })

    provider = PreviewProvider({})
    install_runtime(provider)
    result = call_tool("dl_dataset_preview", {
        "dataset_id": "synthetic-dataset", "columns": ["one", "two"],
        "fields": dataset_state()["dataset"]["result_schema"], "limit": 1, "max_pages": 2,
        "sort": [{"guid": "one", "direction": "asc"}], "tie_breaker_guids": ["one"],
    })
    if drift == "none":
        assert result["ok"] is True, result
        assert result["columns"] == ["one", "two"]
        assert result["rows"] == [["value", 99], ["value", 99]]
        assert [request["offset"] for request in provider.requests] == [0, 1]
    else:
        assert result["ok"] is False, result
        assert "rows" not in result
        assert len(provider.requests) == (2 if drift == "second_page" else 1)


@pytest.mark.parametrize("status,body,code,issue", [
    (422, {"code": "ERR.DS_API.DB.SOURCE_CONNECT_ERROR"}, "source_error", "connection"),
    (400, {"error": {"code": "ERR.DS_API.DB.SOURCE_ERROR.TIMEOUT"}}, "source_error", "query_timeout"),
    (422, {"details": {"sources": [
        {"exception": "Code: 48. DB::Exception: Multiple USING statements are not supported: While processing private-SQL"}
    ]}}, "source_error", "join_using_unsupported"),
    (422, {"code": "ERR.DS_API.ROW_COUNT_LIMIT"}, "data_limit_exceeded", None),
    (422, {"details": {"sources": [{"status": 403, "code": "PRIVATE_FIELD"}]}}, "source_error", "permission"),
    (403, {"code": "ERR.DS_API.DB.SOURCE_CONNECT_ERROR"}, "permission_denied", None),
    (400, {"code": "INVALID_ARGUMENT"}, "provider_rejected", None),
])
def test_default_dataset_preview_keeps_safe_source_hints(install_runtime, status, body, code, issue):
    class PreviewProvider(Provider):
        def handle(self, request):
            self.requests.append(request.url.path)
            return httpx.Response(status, json={**body, "message": "private-SQL", "query": "private-value"})

    provider = PreviewProvider({})
    install_runtime(provider)
    result = call_tool("dl_dataset_preview", {
        "dataset_id": "synthetic-dataset", "columns": ["one"],
        "fields": dataset_state()["dataset"]["result_schema"], "limit": 1,
    })
    assert not result["ok"] and result["code"] == code and result["http_status"] == status
    assert result.get("source_issue") == issue and "rows" not in result
    assert "private-" not in str(result) and "PRIVATE_FIELD" not in str(result)
    assert len(provider.requests) == 1 and provider.requests[0].endswith("/getDatasetData")


def test_preview_malformed_response_is_not_empty_success(install_runtime):
    from datalens_dev_mcp.dataset.preview import DatasetPreviewService

    provider = Provider({"notRows": []})
    runtime = install_runtime(provider)
    with pytest.raises(Exception, match="rows|schema|response"):
        DatasetPreviewService(runtime.api).preview(
            dataset_id="synthetic", fields=dataset_state()["dataset"]["result_schema"], columns=["one"]
        )


def wizard_state(data):
    return {
        "entryId": "synthetic-chart",
        "type": "table_wizard_node",
        "data": data,
        "revId": "S2",
        "createdAt": "2026-01-01",
        "createdBy": "synthetic",
        "hidden": False,
        "key": "Synthetic",
        "meta": {},
        "public": False,
        "publishedId": "P1",
        "savedId": "S2",
        "scope": "widget",
        "tenantId": "synthetic",
        "updatedAt": "2026-01-01",
        "updatedBy": "synthetic",
        "version": 1,
        "workbookId": "synthetic-workbook",
    }


def dashboard_state(version=2):
    from datalens_sdk import DashboardTab, EntryLocation
    from datalens_sdk.converter.dashboard import DashboardConverter

    with datalens_sdk.DataLensClientYC(auth=None) as client:
        tab = DashboardTab("First", tab_id="first")
        tab.add_selector(chart="synthetic-selector", title="Selector", item_id="selector", at=(0, 0, 9, 2))
        tab.add_text("Manual", item_id="manual", at=(0, 2, 18, 6))
        other = DashboardTab("Second", tab_id="second", hidden=True)
        other.add_text("Other", item_id="other", at=(0, 0, 36, 2))
        builder = (
            client.create.dashboard(name="Synthetic", location=EntryLocation.workbook("synthetic-workbook"))
            .add_tab(tab)
            .add_tab(other)
        )
        entry = DashboardConverter.from_domain_create(builder.to_spec()).to_payload()["entry"]
    entry.update(entryId="synthetic-dashboard", revId="S2", savedId="S2", publishedId="P1", version=version)
    return {"entry": entry}


@pytest.mark.parametrize("installation", ["yacloud", "enterprise"])
def test_packaged_publish_example_previews_checks_scope_and_reuses_completed_revision(install_runtime, tmp_path, installation):
    guide = Path(__file__).parents[2] / "skills/datalens-maintenance/references/portable-handoff.md"
    script = guide.read_text(encoding="utf-8").split("```python\n")[1].split("```")[0]
    path = tmp_path / "publish_saved.py"
    path.write_text(script, encoding="utf-8")
    publish = runpy.run_path(str(path))["publish_saved"]
    provider = Provider(dashboard_state())
    install_runtime(provider, installation)
    target = {"object_id": "synthetic-dashboard", "workbook_id": "synthetic-workbook",
              "expected_saved_revision": "S2", "operation_id": "publish-once"}
    for bad in ({"expected_saved_revision": "old"}, {"workbook_id": "other"}):
        with pytest.raises(RuntimeError, match="Target or revision changed"):
            publish({**target, **bad}, True)
    assert publish(target) == "Saved revision verified"
    assert not provider.writes
    assert publish(target, True) == "Published revision verified"
    assert publish(target, True) == "Published revision verified"
    assert len(provider.writes) == 1 and provider.writes[0][1]["mode"] == "publish"


def test_public_dashboard_v2_geometry_unchanged(install_runtime):
    initial = dashboard_state()
    provider = Provider(initial)
    install_runtime(provider)
    result = update("dashboard", "synthetic-dashboard", {"entry": {"annotation": {"description": "after"}}})
    assert result["results"][0]["status"] == "completed", json.dumps(result, indent=2)
    assert provider.writes[0][1]["entry"]["data"] == initial["entry"]["data"]
    assert "revId" not in provider.writes[0][1]["entry"]
    assert provider.writes[0][1]["mode"] == "save"
    assert [tab["id"] for tab in provider.state["entry"]["data"]["tabs"]] == ["first", "second"]


@pytest.mark.parametrize("drift", [False, True])
def test_global_control_defaults_sdk_roundtrip_and_noop(install_runtime, drift):
    initial = dashboard_state()
    tab = initial["entry"]["data"]["tabs"][0]
    control = tab["items"].pop(0)
    control["defaults"] = {"category": [], "future": ["keep"]}
    tab["globalItems"] = [control]
    tab["future"] = {"empty": [], "zero": 0, "flag": False, "null": None}
    provider = Provider(initial)
    if drift:
        def concurrent(p, count):
            if count == 2:
                p.state["entry"]["revId"] = "manual"
        provider.before_read = concurrent
    install_runtime(provider)
    addition = {"period_from": [], "period_to": []}
    change = {"object_type": "dashboard", "object_id": "synthetic-dashboard", "expected_revision": "S2",
              "dashboard_patch": {"tabs": [{"id": "first", "globalItems": {
                  "update": [{"id": control["id"], "namespace": control["namespace"],
                              "patch": {"defaults": addition}}]}}]}}
    result = call_tool("dl_object_update", {"changes": [change], "operation_id": "global-save"})
    if drift:
        assert result["results"][0]["code"] == "revision_conflict", result
        assert not provider.writes
        return
    expected = deepcopy(initial["entry"]["data"])
    expected["tabs"][0]["globalItems"][0]["defaults"].update(addition)
    assert result["status"] == "completed", result
    assert len(provider.writes) == 1
    assert provider.writes[0][1]["entry"]["data"] == expected
    change["expected_revision"] = "S3"
    assert provider.state["entry"]["savedId"] == "S3"
    repeated = call_tool("dl_object_update", {"changes": [change], "operation_id": "global-noop"})
    assert repeated["results"][0]["code"] == "no_change", repeated
    assert len(provider.writes) == 1


@pytest.mark.parametrize("concurrent_edit", [False, True])
def test_compact_dashboard_delta_uses_guarded_sdk_save(install_runtime, concurrent_edit):
    initial = dashboard_state()
    tab = initial["entry"]["data"]["tabs"][0]
    tab["future"] = {"preserve": [True, 1, None]}
    added = {**deepcopy(tab["items"][1]), "id": "added"}
    placement = {**deepcopy(tab["layout"][1]), "i": "added", "y": 10}
    relation = {"from": "selector", "to": "added", "kind": "ignore"}
    expected = deepcopy(initial["entry"]["data"])
    wanted = expected["tabs"][0]
    wanted["items"].append(added)
    wanted["layout"][1]["y"] = 3
    wanted["layout"].append(placement)
    wanted["connections"].append(relation)
    provider = Provider(initial)
    if concurrent_edit:
        def drift(p, count):
            if count == 2:
                p.state["entry"]["revId"] = "manual-revision"
        provider.before_read = drift
    install_runtime(provider)
    result = call_tool("dl_object_update", {"changes": [{
        "object_type": "dashboard", "object_id": "synthetic-dashboard", "expected_revision": "S2",
        "dashboard_patch": {"tabs": [{
            "id": "first", "items": {"add": [added]},
            "layout": {"add": [placement], "update": [{"i": "manual", "patch": {"y": 3}}]},
            "connections": {"add": [relation]},
        }]},
    }], "operation_id": "compact-sdk-save"})
    if concurrent_edit:
        assert result["results"][0]["code"] == "revision_conflict", result
        assert provider.writes == []
    else:
        assert result["status"] == "completed", result
        assert len(provider.writes) == 1
        method, payload = provider.writes[0]
        assert method == "updateDashboard" and payload["mode"] == "save"
        assert "revId" not in payload["entry"]
        assert payload["entry"]["data"] == expected
        assert provider.state["entry"]["data"] == expected


def test_public_dashboard_legacy_layout_requires_explicit_migration(install_runtime):
    provider = Provider(dashboard_state(version=1))
    install_runtime(provider)
    result = update("dashboard", "synthetic-dashboard", {"entry": {"annotation": {"description": "after"}}})
    assert result["results"][0]["code"] == "input_error", json.dumps(result, indent=2)
    assert not provider.writes


def test_public_raw_dashboard_create_requires_tab_and_known_schema(install_runtime):
    initial = dashboard_state()
    initial["entry"]["data"]["tabs"] = []
    provider = Provider(initial)
    install_runtime(provider)
    result = call_tool(
        "dl_object_create",
        {
            "drafts": [
                {"client_ref": "dashboard", "object_type": "dashboard", "name": "Synthetic", "snapshot": initial}
            ],
            "destination": {"workbook_id": "synthetic-workbook"},
            "operation_id": "empty-dashboard",
        },
    )
    assert result["results"][0]["code"] == "input_error", json.dumps(result, indent=2)
    assert not provider.writes


@pytest.mark.parametrize("kind", ["dashboard", "wizard_chart", "editor_chart"])
@pytest.mark.parametrize("installation", ["yacloud", "enterprise"])
def test_public_publish_uses_exact_saved_revision(install_runtime, kind, installation):
    initial = (
        dashboard_state()
        if kind == "dashboard"
        else wizard_state(
            {
                "sources": {"datasetsIds": ["synthetic-dataset"]},
                "visualization": {
                    "type": "flatTable",
                    "columns": {"items": []},
                    "colors": {"items": [], "settings": {}},
                    "sort": {"items": []},
                },
            }
        )
    )
    if kind == "editor_chart":
        initial = editor_state()
        initial["data"]["futureTab"] = {"manual": "preserve"}
    provider = Provider(initial)
    install_runtime(provider, installation)
    target = {"dashboard": "synthetic-dashboard", "wizard_chart": "synthetic-chart",
              "editor_chart": "synthetic-editor"}[kind]
    result = call_tool(
        "dl_object_publish",
        {
            "targets": [{"object_type": kind, "object_id": target, "expected_saved_revision": "S2"}],
            "operation_id": "publish-exact",
        },
    )
    payload = provider.writes[0][1]
    assert (payload.get("entry") or payload).get("revId") == "S2"
    assert result["results"][0]["status"] == "completed", json.dumps(result, indent=2)
    assert payload["mode"] == "publish"


@pytest.mark.parametrize("kind", ["dashboard", "editor_chart"])
def test_public_publish_third_revision_is_not_success(install_runtime, kind):
    provider = Provider(dashboard_state() if kind == "dashboard" else editor_state())
    install_runtime(provider)

    def drift(p, count):
        if count == 3:
            entry = p.state.get("entry", p.state)
            entry["revId"] = "S-unrequested"
            entry["publishedId"] = "S-unrequested"

    provider.before_read = drift
    result = call_tool(
        "dl_object_publish",
        {
            "targets": [
                {"object_type": kind, "object_id": "synthetic-dashboard" if kind == "dashboard" else "synthetic-editor",
                 "expected_saved_revision": "S2"}
            ],
            "operation_id": "publish-drift",
        },
    )
    assert result["results"][0]["code"] == "readback_mismatch", json.dumps(result, indent=2)
    still_wrong = call_tool("dl_operation_reconcile", {"operation_id": "publish-drift"})
    assert still_wrong["status"] == "resolved", still_wrong
    assert still_wrong["ok"] is False
    assert still_wrong["results"][0]["verification_status"] == "historical_content_unverified"
    assert still_wrong["results"][0]["write_verified"] is False
    assert still_wrong["write_replayed"] is False
    assert len(provider.writes) == 1


@pytest.mark.parametrize("kind", ["zero", "denied", "unavailable", "malformed", "transport", "over_limit"])
def test_public_preview_real_sdk_bounded_and_distinct(install_runtime, kind):
    class PreviewProvider(Provider):
        def handle(self, request):
            self.requests.append(
                (request.url.path.rsplit("/", 1)[-1], json.loads(request.content), dict(request.headers))
            )
            if kind == "transport":
                raise httpx.ReadTimeout("synthetic read failure", request=request)
            if kind in {"denied", "unavailable"}:
                return httpx.Response(
                    403 if kind == "denied" else 503,
                    json={"code": "SOURCE_UNAVAILABLE" if kind == "unavailable" else "DENIED", "message": kind},
                )
            body = {"schema": [{"guid": "one", "name": "Duplicate", "type": "string"}], "rows": []}
            if kind == "malformed":
                body = {"notRows": []}
            if kind == "over_limit":
                body["rows"] = [["x"]] * 3
            return httpx.Response(200, json=body)

    provider = PreviewProvider({})
    install_runtime(provider)
    result = call_tool(
        "dl_dataset_preview",
        {
            "dataset_id": "synthetic-dataset",
            "columns": ["one"],
            "fields": dataset_state()["dataset"]["result_schema"],
            "limit": 2,
        },
    )
    if kind == "zero":
        assert result["ok"] is True and result["rows"] == []
        assert result["evidence"] == "dataset_query_only"
    else:
        assert result["ok"] is False, result
        assert "rows" not in result
        if kind == "denied":
            assert result["http_status"] == 403
        if kind == "unavailable":
            assert result["http_status"] == 503
    assert provider.requests[0][0] == "getDatasetData"
    assert provider.requests[0][1]["columns"] == ["one"]
    assert provider.requests[0][1]["limit"] == 2
    assert provider.requests[0][2]["x-dl-api-version"] == "3"


def test_server_info_keeps_loaded_sdk_identity_when_disk_distribution_changes(monkeypatch):
    import datalens_dev_mcp.runtime_identity as identity
    from datalens_dev_mcp.server import dl_server_info

    before = dl_server_info()
    monkeypatch.setattr(
        identity.metadata, "version", lambda name: "future-installed" if name == "datalens-sdk" else "other-package"
    )
    after = dl_server_info()
    assert before["runtime"]["sdk_version"] == "3.4.0"
    assert after["runtime"]["sdk_version"] == before["runtime"]["sdk_version"]
    assert after["installed_sdk_version"] == "future-installed"
    assert after["active_sdk_matches_installed"] is False


def test_raw_editor_create_cannot_bypass_activities_contract(install_runtime):
    provider = Provider(editor_state())
    runtime = install_runtime(provider, "enterprise")
    snapshot = editor_state()
    snapshot["data"].pop("secrets", None)
    snapshot["data"]["activities"] = "module.exports={};"
    snapshot["type"] = "advanced-chart_node"
    snapshot["data"].pop("config")
    from datalens_dev_mcp.api.errors import InputContractError

    with pytest.raises(InputContractError, match="activities"):
        runtime.sdk.create(
            {"object_type": "editor_chart", "name": "Synthetic", "snapshot": snapshot},
            {"workbook_id": "synthetic-workbook"},
        )
    assert not provider.writes


@pytest.mark.parametrize("installation", ["yacloud", "enterprise"])
def test_public_wizard_import_verifies_assigned_workbook_identity(install_runtime, installation):
    data = {"sources": {"datasetsIds": ["synthetic-dataset"]},
            "visualization": {"type": "flatTable", "columns": {"items": []},
                              "colors": {"items": []}, "sort": {"items": []}}}
    source = dict(wizard_state(data), key="Original", entryId="source", workbookId="archive")
    provider = Provider(source)
    install_runtime(provider, installation)
    arguments = {"drafts": [{"client_ref": "copy", "object_type": "wizard_chart",
                              "name": "Synthetic", "snapshot": source}],
                 "destination": {"workbook_id": "synthetic-workbook"}, "operation_id": "copy-table"}
    result = call_tool("dl_object_create", arguments)
    assert result["results"][0]["status"] == "completed", result
    assert [method for method, _, _ in provider.requests] == ["createWizardChart", "getWizardChart"]
    assert provider.writes[0][1]["name"] == "Synthetic"
    assert provider.writes[0][1]["workbookId"] == "synthetic-workbook"
    assert provider.writes[0][1]["data"] == data


def test_wizard_legacy_v2_artifact_rejected_locally(install_runtime):
    provider = Provider(dataset_state())
    runtime = install_runtime(provider)
    snapshot = wizard_state(
        {
            "datasetsIds": ["synthetic-dataset"],
            "datasetsPartialFields": [],
            "visualization": {"type": "flatTable", "placeholders": []},
        }
    )
    snapshot["version"] = 2
    from datalens_dev_mcp.api.errors import InputContractError

    with pytest.raises(InputContractError, match="V1|v1|legacy|version|V2"):
        runtime.sdk.create(
            {"object_type": "wizard_chart", "name": "Synthetic", "snapshot": snapshot},
            {"workbook_id": "synthetic-workbook"},
        )
    assert not provider.writes


@pytest.mark.parametrize("effect", ["create", "update"])
@pytest.mark.parametrize("unavailable", [False, True])
def test_html_page_content_authoring_and_preview_boundary(install_runtime, monkeypatch, effect, unavailable):
    authored = '<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8"></head><body>Пример</body></html>'
    class HtmlProvider(Provider):
        def handle(self, request):
            method = request.url.path.rsplit("/", 1)[-1]
            payload = json.loads(request.content)
            if method == "getHtmlPagePreviewUrl":
                self.requests.append((method, payload, dict(request.headers)))
                assert payload["revId"] == self.state["revId"] and "branch" not in payload
                return httpx.Response(200, json={"url": "https://storage.invalid/page?signature=synthetic-private"})
            if method in {"createHtmlPage", "updateHtmlPage"}:
                self.writes.append((method, payload))
                self.state.update(revId="S3", savedId="S3")
                return httpx.Response(200, json={"entry": self.state, "warnings": []})
            return super().handle(request)
    provider = HtmlProvider({"entryId": "syntheticpage", "revId": "S2", "savedId": "S2", "publishedId": "S1",
                             "data": {}, "meta": {"objectId": "synthetic-storage"}, "key": "Synthetic",
                             "type": "html-page", "scope": "artifact", "annotation": None,
                             "collectionId": None, "workbookId": "synthetic-workbook", "tenantId": "synthetic",
                             "createdAt": "2026-01-01T00:00:00Z", "updatedAt": "2026-01-01T00:00:00Z",
                             "createdBy": "synthetic", "updatedBy": "synthetic", "hidden": False,
                             "public": False, "version": 1})
    install_runtime(provider)
    def preview(url):
        if unavailable:
            from datalens_dev_mcp.api.errors import DataLensApiError
            raise DataLensApiError("Preview unavailable", http_status=403)
        return authored.replace("<head>", '<head><meta http-equiv="Content-Security-Policy" content="default-src self">')
    monkeypatch.setattr("datalens_dev_mcp.maintenance.read_html_preview", preview)
    if effect == "create":
        result = call_tool(
            "dl_object_create",
            {
                "drafts": [
                    {
                        "client_ref": "page",
                        "object_type": "html_page",
                        "name": "Synthetic",
                        "content": authored,
                    }
                ],
                "destination": {"workbook_id": "synthetic-workbook"},
                "operation_id": "html-create",
            },
        )
    else:
        result = update("html_page", "syntheticpage", {"content": authored})
    expected = ("uncertain" if effect == "create" else "blocked") if unavailable else "completed"
    assert result["status"] == expected, result
    assert len(provider.writes) == (0 if unavailable and effect == "update" else 1)
    assert "signature=" not in json.dumps(result)


@pytest.mark.parametrize("stale", [False, True])
def test_html_page_metadata_and_exact_revision_publish(install_runtime, stale):
    provider = Provider(
        {
            "entryId": "syntheticpage",
            "revId": "S2",
            "savedId": "S2",
            "data": {},
            "meta": {"objectId": "synthetic-storage"},
        }
    )
    install_runtime(provider)

    def drift(p, count):
        if stale and count == 5:
            p.state["revId"] = "S-other"

    provider.before_read = drift
    metadata = call_tool("dl_object_get", {"object_type": "html_page", "object_id": "syntheticpage"})
    assert metadata["object"]["meta"]["objectId"] == "synthetic-storage"
    assert "content" not in metadata["object"]
    result = call_tool(
        "dl_object_publish",
        {
            "targets": [{"object_type": "html_page", "object_id": "syntheticpage", "expected_saved_revision": "S2"}],
            "operation_id": "html-publish",
        },
    )
    if stale:
        assert result["results"][0]["code"] == "revision_conflict", result
        assert not provider.writes
    else:
        assert result["results"][0]["status"] == "completed", json.dumps(result, indent=2)
        assert provider.writes == [("updateHtmlPage", {"entryId": "syntheticpage", "mode": "publish", "revId": "S2"})]


def test_public_relations_preserve_unknown_scope_and_page_cursor(install_runtime):
    class RelationsProvider(Provider):
        def handle(self, request):
            payload = json.loads(request.content)
            self.requests.append((request.url.path.rsplit("/", 1)[-1], payload, dict(request.headers)))
            return httpx.Response(
                200,
                json={
                    "entries": [
                        {"entryId": "known", "scope": "dataset"},
                        {"entryId": "future", "scope": "future_scope"},
                    ],
                    "nextPageToken": "next",
                },
            )

    provider = RelationsProvider({})
    install_runtime(provider)
    result = call_tool("dl_object_relations", {"object_id": "synthetic-dashboard", "max_pages": 1})
    assert result["complete"] is False and result["next_page_token"] == "next"
    assert {entry["type"] for entry in result["relations"]} == {"dataset", "future_scope"}
    assert provider.requests[0][2]["x-dl-api-version"] == "3"


def test_sdk_navigation_unknown_request_scope_rejected_before_transport(install_runtime):
    provider = Provider({})
    runtime = install_runtime(provider)
    with pytest.raises(datalens_sdk.DataLensValidationError, match="scope"):
        runtime.sdk._sdk_client().navigation.get_entries(scope="future_scope")
    assert not provider.requests


@pytest.mark.parametrize("drift", ["identity", "branch"])
def test_second_sdk_fetch_rejects_wrong_target_or_branch_before_write(install_runtime, drift):
    provider = Provider(editor_state())
    install_runtime(provider)

    def changed(p, count):
        if count == 2:
            p.state["entryId" if drift == "identity" else "branch"] = (
                "wrong-target" if drift == "identity" else "published"
            )

    provider.before_read = changed
    result = update("editor_chart", "synthetic-editor", {"data": {"prepare": "module.exports=[1];"}})
    assert result["results"][0]["status"] != "completed"
    assert not provider.writes


def test_preview_refresh_uses_runtime_owner_once(monkeypatch):
    calls, refreshes = [], []

    def network(transport, request):
        if request.method == "GET":
            assert request.url.path == "/3/json/"
            assert "authorization" not in request.headers
            return httpx.Response(404)
        calls.append(request.headers.get("authorization"))
        if len(calls) == 1:
            return httpx.Response(401, json={"code": "UNAUTHORIZED", "message": "expired"})
        return httpx.Response(200, json={"schema": [{"guid": "one", "name": "One", "type": "string"}], "rows": []})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", network)
    config = DataLensConfig(
        base_url="https://synthetic.invalid", org_id="synthetic", iam_token="synthetic-expired", refresh_available=True
    )
    runtime = DataLensRuntime(config, credential_refresher=lambda: refreshes.append(1) or "synthetic-fresh")
    monkeypatch.setattr("datalens_dev_mcp.server.get_runtime", lambda: runtime)
    result = call_tool(
        "dl_dataset_preview",
        {"dataset_id": "synthetic", "columns": ["one"], "fields": dataset_state()["dataset"]["result_schema"]},
    )
    assert result["ok"], result
    assert refreshes == [1]
    assert calls == ["Bearer synthetic-expired", "Bearer synthetic-fresh"]
    runtime.close()


def test_public_wizard_update_keeps_guid_bindings_and_order(install_runtime):
    data = {
        "sources": {"datasetsIds": ["synthetic-dataset"]},
        "visualization": {
            "type": "flatTable",
            "columns": {
                "items": [
                    {"guid": "one", "datasetId": "synthetic-dataset"},
                    {"guid": "two", "datasetId": "synthetic-dataset"},
                ]
            },
            "colors": {"items": [], "settings": {}},
            "sort": {"items": []},
        },
        "future": {"keep": True, "revision": "business-revision"},
    }
    provider = Provider(wizard_state(data))
    install_runtime(provider)
    requested = list(reversed(data["visualization"]["columns"]["items"]))
    result = update("wizard_chart", "synthetic-chart", {"data": {"visualization": {"columns": {"items": requested}}}})
    assert result["results"][0]["status"] == "completed", result
    payload = provider.writes[0][1]
    assert payload["data"]["visualization"]["columns"]["items"] == requested
    assert payload["data"]["future"] == {"keep": True, "revision": "business-revision"}
    assert payload["data"]["sources"] == data["sources"]
    assert payload["mode"] == "save"
    assert "revId" not in payload


def test_public_wizard_duplicate_label_is_not_a_guid(install_runtime):
    provider = Provider(dataset_state())
    install_runtime(provider)
    result = call_tool(
        "dl_object_create",
        {
            "drafts": [
                {
                    "client_ref": "ambiguous",
                    "object_type": "wizard_chart",
                    "name": "Synthetic",
                    "wizard": {
                        "dataset_id": "synthetic-dataset",
                        "visualization": "flat_table",
                        "roles": {"columns": ["Duplicate"]},
                    },
                }
            ],
            "destination": {"workbook_id": "synthetic-workbook"},
            "operation_id": "ambiguous-guid",
        },
    )
    assert result["results"][0]["code"] == "input_error", result
    assert not provider.writes


def test_public_dataset_wrong_description_at_new_revision_is_mismatch(install_runtime):
    provider = Provider(dataset_state())
    install_runtime(provider)
    provider.after_write = lambda p: p.state["dataset"].update(description="wrong")
    result = update("dataset", "synthetic-dataset", {"dataset": {"description": "requested"}})
    assert result["results"][0]["code"] == "readback_mismatch"
    assert provider.state["revId"] == "A2"
    assert provider.state["dataset"]["revision_id"] == "I2"


@pytest.mark.parametrize("object_type", ["dataset", "connection", "workbook"])
def test_public_unbranched_type_has_no_publish_dispatch(install_runtime, object_type):
    provider = Provider(dataset_state())
    install_runtime(provider)
    result = call_tool(
        "dl_object_publish",
        {"targets": [{"object_type": object_type, "object_id": "synthetic"}], "operation_id": "no-publish"},
    )
    assert result["results"][0]["code"] == ("dataset_revision_promotion_unsupported" if object_type == "dataset"
                                           else "object_has_no_publish_branch")
    assert not provider.requests


@pytest.mark.parametrize("fault", ["healthy", "lost_response", "slow_write", "preflight_slow", "readback_429", "receipt_storage", "oversize", "oversize_gzip"])
def test_native_stdio_http_fault_receipts(tmp_path, fault):
    """Real stdio process and local HTTP; optional exact installed interpreter."""
    import os
    import socket
    import subprocess
    import sys
    import time
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from queue import Queue
    from threading import Event, Thread

    state = dataset_state()
    state["savedId"] = state["revId"]
    # Hold just the selected HTTP response until the stdio deadline is observed.
    # A short total timeout can expire during cold schema loading before the intended fault.
    blocked = Event()
    release_response = Event()
    effects = []
    requests = []
    durable = tmp_path / "provider.json"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            method = self.path.rsplit("/", 1)[-1]
            requests.append(method)
            if method == "updateDataset":
                effects.append(method)
                state["dataset"] = payload["data"]["dataset"]
                state["dataset"]["revision_id"] = "I2"
                state["revId"] = "A2"
                state["savedId"] = "A2"
                durable.write_text(json.dumps({"effects": len(effects), "state": state}))
                if fault == "receipt_storage":
                    permissions(tmp_path / "datalens-dev-mcp" / "operations", 0o500)
                if fault == "lost_response":
                    self.connection.shutdown(socket.SHUT_RDWR)
                    self.connection.close()
                    return
            if fault == "preflight_slow" or (fault == "slow_write" and method == "updateDataset"):
                blocked.set()
                release_response.wait(timeout=8)
            status = 429 if fault == "readback_429" and effects and method == "getDataset" else 200
            content = json.dumps({**state, **({"padding": "x" * 3000} if fault.startswith("oversize") else {})}).encode()
            if fault == "oversize_gzip":
                import gzip
                content = gzip.compress(content)
            self.send_response(status)
            if fault == "oversize_gzip":
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(content)))
            if status == 429:
                self.send_header("Retry-After", "30")
            self.end_headers()
            try:
                self.wfile.write(content)
            except (BrokenPipeError, ConnectionResetError):
                pass

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=http.serve_forever, daemon=True)
    thread.start()
    envfile = tmp_path / "credentials.env"
    envfile.write_text("")
    env = {key: value for key, value in os.environ.items() if not key.startswith(("DATALENS_", "YC_")) and key != "PYTHONPATH"}
    env.update(DATALENS_ENV_FILE=str(envfile), DATALENS_API_BASE_URL=f"http://127.0.0.1:{http.server_port}",
               DATALENS_ORG_ID="synthetic", DATALENS_IAM_TOKEN="synthetic", XDG_STATE_HOME=str(tmp_path),
               DATALENS_READ_RETRIES="0", DATALENS_READ_BUDGET_SEC="1",
               DATALENS_OPERATION_BUDGET_SEC="2",
               DATALENS_MAX_RESPONSE_BYTES="1024" if fault.startswith("oversize") else "32768")
    interpreter = os.environ.get("DATALENS_TEST_PYTHON", sys.executable)
    process = subprocess.Popen([interpreter, "-I", "-m", "datalens_dev_mcp.cli", "stdio"], cwd=tmp_path,
                               env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    # Windows select() supports sockets only. Keep a bounded wait for pipe reads.
    output = Queue()

    def responses():
        for line in process.stdout:
            output.put(line)

    reader = Thread(target=responses, daemon=True)
    reader.start()
    request_id = 0
    def call(name, arguments):
        nonlocal request_id
        request_id += 1
        process.stdin.write(json.dumps({"id": request_id, "method": "tools/call", "params": {
            "name": name, "arguments": arguments}}) + "\n")
        process.stdin.flush()
        response = json.loads(output.get(timeout=8))
        assert response["id"] == request_id
        return response.get("result", {}).get("structuredContent", response)
    try:
        identity = call("dl_server_info", {})
        if os.environ.get("DATALENS_TEST_PYTHON"):
            assert identity["runtime"]["import_kind"] == "site-packages"
            assert identity["build"]["commit_status"] == "clean"
        args = {"changes": [{"object_type": "dataset", "object_id": "synthetic-dataset",
                             "patch": {"dataset": {"description": "after"}}}], "operation_id": "local-fault"}
        if fault == "slow_write":
            args["changes"].append({"object_type": "dataset", "object_id": "synthetic-second",
                                    "patch": {"dataset": {"description": "second"}}})
        result = call("dl_object_update", args)
        assert result.get("operation_id") == "local-fault", result
        if fault in {"slow_write", "preflight_slow"}:
            assert blocked.is_set(), (requests, result)
        assert len(effects) == (0 if fault in {"preflight_slow", "oversize", "oversize_gzip"} else 1), (requests, result)
        if fault in {"slow_write", "preflight_slow"}:
            if result.get("worker_active"):
                info = call("dl_server_info", {})
                # The worker may finish between the deadline reply and this probe.
                assert info["domain"]["available"] is not info["domain"]["worker_active"]
            else:
                assert result["status"] in {"failed", "uncertain"}
            release_response.set()
            deadline = time.monotonic() + 3
            while call("dl_server_info", {})["domain"]["worker_active"]:
                assert time.monotonic() < deadline, "worker did not release the completed request"
                time.sleep(0.05)
            assert len(effects) == int(fault == "slow_write")
        if fault in {"lost_response", "readback_429"}:
            assert result["status"] == "uncertain", result
            row = result["results"][0]
            assert row["effect_outcome"] == ("applied" if fault == "readback_429" else "unknown")
            repeated = call("dl_object_update", args)
            assert repeated["status"] == "uncertain"
            assert len(effects) == 1
        if fault == "receipt_storage":
            directory = tmp_path / "datalens-dev-mcp" / "operations"
            permissions(directory, 0o700)
            with (directory / ".store.lock").open("r+b"):
                pass
            assert result["code"] == "receipt_storage_failed", result
            assert result["receipt_persisted"] is False
            assert result["results"][0]["effect_outcome"] == "applied"
        if fault in {"lost_response", "readback_429", "receipt_storage"}:
            another = call("dl_object_update", {**args, "operation_id": "new-id"})
            assert another.get("ok") is not True
            assert len(effects) == 1
            reconciled = call("dl_operation_reconcile", {"operation_id": "local-fault"})
            assert len(effects) == 1
            assert reconciled["status"] == ("uncertain" if fault == "readback_429" else "completed"), reconciled
        if fault == "healthy":
            assert result["status"] == "completed", result
        receipt = call("dl_operation_get", {"operation_id": "local-fault"})
        assert receipt["operation_id"] == "local-fault"
        if effects:
            assert json.loads(durable.read_text())["effects"] == 1
        process.stdin.close()
        process.wait(timeout=3)
        # Reload the durable receipt in a new installed process, without provider effects.
        probe = subprocess.run([interpreter, "-I", "-c",
                                ("import json; from datalens_dev_mcp.server import dl_operation_get; "
                                 "print(json.dumps(dl_operation_get('local-fault')))")], cwd=tmp_path, env=env,
                               capture_output=True, text=True, check=True, timeout=5)
        assert json.loads(probe.stdout)["results"] == receipt["results"]
        reader.join(3)
        assert not reader.is_alive() and output.empty(), "late duplicate stdio response"
    finally:
        release_response.set()
        if process.poll() is None:
            process.kill()
            process.wait()
        reader.join(3)
        http.shutdown()
        http.server_close()
        thread.join(2)


def test_dashboard_wrong_wrapper_rejected_before_effect_and_corrected_once(install_runtime):
    initial = dashboard_state()
    initial['entry']['data']['tabs'].append({**deepcopy(initial['entry']['data']['tabs'][1]), 'id': 'cancelled'})
    provider = Provider(initial)
    install_runtime(provider)
    retained = deepcopy(initial['entry']['data']['tabs'][:2])
    change = {'object_type': 'dashboard', 'object_id': 'synthetic-dashboard', 'expected_revision': 'S2',
              'patch': {'data': {'tabs': retained}}}
    rejected = call_tool('dl_object_update', {'changes': [change], 'operation_id': 'wrong-wrapper'})
    assert rejected['status'] == 'failed'
    assert rejected['results'][0]['effect_outcome'] == 'not_applied'
    assert 'entry/data' in rejected['results'][0]['error']
    assert provider.writes == []
    change['patch'] = {'entry': {'data': {'tabs': retained}}}
    saved = call_tool('dl_object_update', {'changes': [change], 'operation_id': 'correct-wrapper'})
    assert saved['status'] == 'completed'
    assert provider.state['entry']['data']['tabs'] == retained
    assert len(provider.writes) == 1
    assert provider.state['entry']['publishedId'] == initial['entry']['publishedId']


@pytest.mark.parametrize("installation", ["yacloud", "enterprise"])
@pytest.mark.parametrize("access", ["absent", "deny", "allow_trusted", "allow", None])
@pytest.mark.parametrize("create", [False, True])
def test_connection_preserves_observed_access_without_sdk_defaults(install_runtime, installation, access, create):
    class ConnectionProvider(Provider):
        def handle(self, request):
            method = request.url.path.rsplit("/", 1)[-1]
            if method in {"createConnection", "updateConnection"}:
                payload = json.loads(request.content)
                self.writes.append((method, payload))
                self.state.update(payload if create else payload["data"])
                return httpx.Response(200, json={"id": self.state["id"]})
            return super().handle(request)

    initial = {"id": "synthetic-connection", "name": "Synthetic", "type": "clickhouse", "revId": "S2",
               "host": "synthetic.invalid", "description": "before", "port": 8443, "username": "synthetic",
               "data_export_forbidden": True, "future_setting": {"preserve": [False, None, ""]}}
    if access != "absent":
        initial["ai_access_level"] = access
    provider = ConnectionProvider(initial)
    install_runtime(provider, installation)
    if create:
        result = call_tool("dl_object_create", {
            "drafts": [{"object_type": "connection", "client_ref": "connection", "name": "Synthetic",
                        "snapshot": initial}], "destination": {"workbook_id": "synthetic-workbook"},
            "operation_id": "access-create",
        })
    else:
        result = update("connection", "synthetic-connection", {"description": "after"})
    assert result["status"] == "completed", result
    assert len(provider.writes) == 1
    if create:
        payload = provider.writes[0][1]
    else:
        # Test what is preserved on the provider. A narrow patch must not
        # resubmit read-only, unsupported or independently managed fields.
        required = {"host": "synthetic.invalid", "port": 8443} if installation == "enterprise" else {}
        assert provider.writes[0][1]["data"] == {"description": "after", **required}
        payload = provider.state
    assert ("ai_access_level" in payload) == (access != "absent")
    if access != "absent":
        assert payload["ai_access_level"] == access
    assert payload["data_export_forbidden"] is True
    assert payload["future_setting"] == initial["future_setting"]
    assert payload["host"] == initial["host"]
    assert payload["description"] == ("before" if create else "after")


def test_sdk_dataset_raw_replacement_still_drops_inner_revision():
    # Qualifies the remaining narrow adapter: do not remove its revision guard
    # merely because a newer SDK exposes a raw replace method.
    from datalens_sdk.converter.raw.dataset import dataset_content_from_snapshot
    from datalens_sdk.serialization.artifacts import DatasetSnapshotView

    original = dataset_state()
    payload = dataset_content_from_snapshot(DatasetSnapshotView.from_raw(original))
    assert "revision_id" not in payload
    assert original["dataset"]["revision_id"] == "I1"


@pytest.mark.parametrize('installation', ['yacloud', 'enterprise'])
@pytest.mark.parametrize('failure', ['server_error', 'lost_response'])
@pytest.mark.parametrize('evidence', ['unique', 'absent', 'duplicate', 'partial', 'unreadable', 'wrong_workbook', 'drift'])
@pytest.mark.parametrize('raw_import', [False, True])
def test_dashboard_create_recovers_provider_identity_after_lost_ack(install_runtime, installation, failure, evidence, raw_import):
    from datalens_dev_mcp.operation_store import OperationStore

    class LostAck(Provider):
        def handle(self, request):
            method = request.url.path.rsplit('/', 1)[-1]
            payload = json.loads(request.content)
            if method == 'createDashboard':
                self.writes.append((method, payload))
                retained = OperationStore().get('recover-create')['results'][0]
                self.pre_dispatch = retained
                self.state['entry'].update(deepcopy(payload['entry']))
                if failure == 'lost_response':
                    raise httpx.ReadTimeout('synthetic lost acknowledgement', request=request)
                return httpx.Response(500, json={'code': 'INTERNAL_ERROR'})
            if method == 'getWorkbookEntries':
                entries = [{'entryId': 'synthetic-dashboard', 'scope': 'dash', 'type': '',
                            'key': 'Renamed after creation', 'workbookId': 'synthetic-workbook'}]
                if evidence in {'duplicate', 'unreadable'}:
                    entries.append({**entries[0], 'entryId': 'second'})
                return httpx.Response(200, json={'entries': entries,
                                                'nextPageToken': 'more' if evidence == 'partial' else ''})
            if method == 'getDashboard':
                value = deepcopy(self.state)
                value['entry']['entryId'] = payload['dashboardId']
                if evidence == 'unreadable' and payload['dashboardId'] == 'second':
                    return httpx.Response(403, json={'code': 'FORBIDDEN'})
                if evidence == 'absent':
                    value['entry']['meta'] = {}
                if evidence == 'wrong_workbook':
                    value['entry']['workbookId'] = 'other-workbook'
                if evidence == 'drift':
                    value['entry']['data']['tabs'][0]['title'] = 'Manual change'
                return httpx.Response(200, json=value)
            return super().handle(request)

    provider = LostAck(dashboard_state())
    install_runtime(provider, installation)
    draft = {'client_ref': 'd', 'object_type': 'dashboard', 'name': 'Synthetic',
             'dashboard': {'tabs': [{'title': 'Recovery', 'tab_id': 'recovery', 'items': [
                 {'kind': 'text', 'item_id': 'text', 'text': 'Synthetic', 'at': [0, 0, 36, 4]}]}]}}
    if raw_import:
        draft.pop('dashboard')
        draft['snapshot'] = dashboard_state()
        draft['snapshot']['entry']['meta'] = {'user_setting': 'preserved', 'datalens_dev_mcp_create_id': 'source-marker'}
    result = call_tool('dl_object_create', {'drafts': [draft],
        'destination': {'workbook_id': 'synthetic-workbook'}, 'operation_id': 'recover-create'})
    if raw_import:
        sent_meta = provider.writes[0][1]['entry']['meta']
        assert sent_meta['user_setting'] == 'preserved'
        assert sent_meta['datalens_dev_mcp_create_id'] != 'source-marker'
    item = result['results'][0]
    if evidence != 'unique':
        assert result['status'] == 'uncertain', result
        if evidence == 'drift':
            assert item['target']['object_id'] == 'synthetic-dashboard'
            assert item['effect_outcome'] == 'applied' and not item.get('write_verified')
        else:
            assert 'target' not in item and item['effect_outcome'] == 'unknown'
        assert len(provider.writes) == 1
        if evidence == 'absent':
            # A later explicit reconcile uses the persisted marker after restart;
            # the provider became visible, with no resubmitted mutation.
            evidence = 'unique'
            recovered = call_tool('dl_operation_reconcile', {'operation_id': 'recover-create'})
            assert recovered['status'] == 'completed', recovered
            assert len(provider.writes) == 1
        return
    assert result['status'] == 'completed', json.dumps(result, indent=2)
    assert item['target']['object_id'] == 'synthetic-dashboard'
    assert item['effect_evidence'] == 'persisted_create_marker_and_full_readback'
    assert item['verification_checks']['content'] is True
    assert provider.pre_dispatch['desired']['entry']['data'] == provider.writes[0][1]['entry']['data']
    marker = provider.pre_dispatch['create_recovery']['marker']
    assert provider.writes[0][1]['entry']['meta']['datalens_dev_mcp_create_id'] == marker
    assert len(provider.writes) == 1
    again = call_tool('dl_operation_reconcile', {'operation_id': 'recover-create'})
    assert again['status'] == 'completed' and len(provider.writes) == 1


def test_raw_dataset_create_checks_payload_not_template_identity(install_runtime):
    source = dataset_state()
    provider = Provider(source)
    def created(p):
        method, payload = p.writes[-1]
        if method == 'createDataset':
            assert payload["workbook_id"] == "synthetic-workbook"
            p.state = {'id': 'created-dataset', 'name': payload['name'], 'revId': 'C1',
                       'workbook_id': payload['workbook_id'], 'dataset': deepcopy(payload['dataset'])}
    provider.after_write = created
    install_runtime(provider)
    result = call_tool('dl_object_create', {
        'drafts': [{'object_type': 'dataset', 'name': 'Imported Dataset',
                    'client_ref': 'imported', 'snapshot': source}],
        'destination': {'workbook_id': 'synthetic-workbook'}, 'operation_id': 'dataset-import'})
    item = result['results'][0]
    assert item['status'] == 'completed', item
    assert item['target']['object_id'] == 'created-dataset'
    assert item['verification_checks']['identity'] is True
    assert len(provider.writes) == 1


def test_acknowledged_dataset_create_can_resolve_changed_provider_state(install_runtime):
    source = dataset_state()
    provider = Provider(source)
    def created(p):
        method, payload = p.writes[-1]
        if method == 'createDataset':
            assert payload["workbook_id"] == "synthetic-workbook"
            p.state = {'id': 'created-dataset', 'name': payload['name'], 'revId': 'C1',
                       'workbook_id': payload['workbook_id'], 'dataset': deepcopy(payload['dataset'])}
            p.state['dataset']['description'] = 'Provider normalized content'
    provider.after_write = created
    install_runtime(provider)
    result = call_tool('dl_object_create', {
        'drafts': [{'object_type': 'dataset', 'name': 'Imported Dataset',
                    'client_ref': 'imported', 'snapshot': source}],
        'destination': {'workbook_id': 'synthetic-workbook'}, 'operation_id': 'dataset-normalized'})
    assert result['results'][0]['status'] == 'uncertain'
    resolved = call_tool('dl_operation_reconcile', {'operation_id': 'dataset-normalized'})
    item = resolved['results'][0]
    assert item['status'] == 'resolved', item
    assert item['effect_outcome'] == 'applied'
    assert item['write_verified'] is False
    assert item['continuation_requires_fresh_cas'] is True
    assert resolved['write_replayed'] is False
    assert len(provider.writes) == 1


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize("location", ["folder", "workbook"])
def test_typed_connection_uses_edition_and_exact_location(install_runtime, edition, location):
    class NewConnection(Provider):
        def handle(self, request):
            if request.url.path.endswith("/createConnection"):
                body = json.loads(request.content)
                self.writes.append(("createConnection", body))
                self.state.update(body)
                self.state.pop("dir_path", None)
                return httpx.Response(200, json={"id": "new"})
            return super().handle(request)

    provider = NewConnection({"id": "new"})
    install_runtime(provider, installation=edition)
    destination = {"path": "Synthetic"} if location == "folder" else {"workbook_id": "book"}
    params = {"port": 5432, "host": "synthetic.invalid", "description": "Synthetic"}
    if edition == "enterprise" and location == "workbook":
        params["dir_path"] = "Synthetic"
    draft = {"object_type": "connection", "client_ref": "db", "name": "Postgres", "connection": {"type": "postgres", "parameters": params}}
    result = call_tool("dl_object_create", {"drafts": [draft], "destination": destination})
    assert result["status"] == "completed", result
    expected = {"name": "Postgres", "type": "postgres", **params,
                **({"dir_path": "Synthetic"} if location == "folder" else destination)}
    assert provider.writes == [("createConnection", expected)]
    assert result["results"][0]["target"]["object_id"] == "new"


@pytest.mark.parametrize("patch", [{"port": "wrong"}, {"future_unconfirmed": True}, {"host": 123}])
def test_connection_update_only_accepts_supported_changes(install_runtime, patch):
    provider = Provider({"id": "sample", "name": "Postgres", "type": "postgres", "host": "synthetic.invalid",
                         "port": 5432, "future": {"kept": True}})
    install_runtime(provider)
    result = call_tool("dl_object_update", {"changes": [{"object_type": "connection", "object_id": "sample",
                                                        "patch": patch}]})
    assert result["status"] == "failed" and not provider.writes, result


def test_typed_enterprise_incomplete_batch_preflight(install_runtime):
    provider = Provider({})
    install_runtime(provider, installation="enterprise")
    draft = {"object_type": "connection", "client_ref": "db", "name": "Postgres",
             "connection": {"type": "postgres", "parameters": {"port": 5432, "host": "synthetic.invalid"}}}
    first = deepcopy(draft)
    first["client_ref"] = "first"
    first["connection"]["parameters"]["dir_path"] = "Synthetic"
    result = call_tool("dl_object_create", {"drafts": [first, draft], "destination": {"workbook_id": "book"}})
    assert result["status"] == "failed" and not provider.writes, result
    assert "dir_path" in str(result["results"][1])


@pytest.mark.parametrize("mode,kind,level", [("sql", "postgres", "dashsql"), ("promql", "promql", None),
                                            ("monitoringql", "monitoring", None)])
def test_ql_chart_builder_keeps_direct_source_and_query(install_runtime, mode, kind, level):
    class QLProvider(Provider):
        def handle(self, request):
            method = request.url.path.rsplit("/", 1)[-1]
            if method == "getConnection":
                return httpx.Response(200, json={"id": "db", "name": "Source", "type": kind,
                                                 "raw_sql_level": level, "data_export_forbidden": True})
            if method == "createQLChart":
                wire = json.loads(request.content)
                self.writes.append((method, wire))
                self.state.update(wire)
            return httpx.Response(200, json=self.state)

    provider = QLProvider({"entryId": "chart", "type": "ql", "name": "Series", "revId": "r1", "savedId": "r1"})
    install_runtime(provider)
    ql = {"visualization": "line", "language": mode, "connection_id": "db",
          "roles": {"x": [{"name": "day", "cast": "genericdatetime"}], "y": [{"name": "n", "cast": "integer"}]}}
    if mode == "sql":
        ql.update(query="SELECT\n  day,\n  count(*) AS n\nFROM events\nWHERE region IN ({{region}})\nGROUP BY day",
                  params=[{"name": "region", "type": "string", "default": "sample"}])
    else:
        ql.update(queries=[{"name": "A", "value": "sum(up)" if mode == "promql" else "sum({sensor='sample'})"}])
    draft = {"client_ref": "ql", "object_type": "ql_chart", "name": "Series", "ql": ql}
    report = call_tool("dl_editor_validate", {"drafts": [draft]})
    assert report["ok"] and "ql_static_contract" in str(report), report
    assert not provider.writes
    result = call_tool("dl_object_create", {"drafts": [draft], "destination": {"workbook_id": "book"}})
    assert result["status"] == "completed", result
    assert [method for method, _ in provider.writes] == ["createQLChart"]
    data = provider.writes[0][1]["data"]
    assert data["connection"] == {"type": kind, "entryId": "db", "dataExportForbidden": True}
    assert data["chartType"] == mode and data["extraSettings"]["legendMode"] == "hide"
    assert all(p["settings"]["grid"] == "off" for p in data["visualization"]["placeholders"] if "grid" in p["settings"])
    if mode == "sql":
        assert data["queryValue"] == ql["query"] and data["params"][0]["defaultValue"] == "sample"
    else:
        assert data["queries"][0]["value"] == ql["queries"][0]["value"] and not data["queryValue"]


@pytest.mark.parametrize("kind,level", [("postgres", "off"), ("mysql", "subselect"), ("promql", None),
                                        ("postgres", None), ("monitoring", "template")])
def test_ql_preflight_without_rights_never_dispatches_write(install_runtime, kind, level):
    provider = Provider({"id": "db", "type": kind, "name": "Source", "raw_sql_level": level})
    install_runtime(provider)
    draft = {"client_ref": "chart", "object_type": "ql_chart", "name": "Chart",
             "ql": {"connection_id": "db", "visualization": "indicator", "language": "sql",
                    "query": "SELECT count(*) AS n FROM events", "roles": {"measures": ["n"]}}}
    result = call_tool("dl_object_create", {"drafts": [draft], "destination": {"workbook_id": "book"}})
    assert result["status"] == "failed" and not provider.writes and provider.reads >= 1, result


def test_activity_patch_checks_context_with_existing_activity_tab(install_runtime):
    provider = Provider(editor_state())
    provider.state["type"] = "advanced-chart_node"
    provider.state["data"]["activities"] = "module.exports = {};"
    install_runtime(provider)
    for key in ("prepare", "sources"):
        result = update("editor_chart", "synthetic-editor", {"data": {key: "Editor.runActivity({});"}}, operation=key)
        assert result["results"][0]["code"] == "input_error" and not provider.writes
    valid = "module.exports = Editor.wrapFn(() => { Editor.runActivity({}); });"
    result = update("editor_chart", "synthetic-editor", {"data": {"prepare": valid}})
    assert result["status"] == "completed", result
    assert provider.writes[0][1]["entry"]["data"]["activities"] == "module.exports = {};"
