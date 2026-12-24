"""Only admit envelopes matching the selected endpoint and the active installation."""

import datalens_sdk
import httpx
import pytest

from datalens_dev_mcp.api.errors import DataLensApiError, InputContractError, UncertainWriteError
from datalens_dev_mcp.api.sdk_adapter import _ConfiguredHTTPClient


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize("installation", ["3", "2"], indirect=True, ids=["v3", "v2"])
def test_active_contract_controls_older_http_domains(installation, edition):
    site = installation(edition)
    site.verify_export(
        ["getWorkbookEntries", "getWorkbook", "updateHtmlPage"]
        if edition == "yacloud"
        else ["getWorkbookEntries", "getWorkbook"]
    )
    site.routes.update(getWorkbookEntries={"entries": []}, getWorkbook={"success": True})
    with pytest.raises(InputContractError):
        site.runtime.api.read("getWorkbookEntries", {"workbookId": "book", "undocumented": True})
    assert not site.calls
    with pytest.raises(DataLensApiError):
        site.runtime.api.read("getWorkbook", {"workbookId": "book"})
    assert [name for name, _ in site.calls] == ["getWorkbook"]


@pytest.mark.parametrize("installation", ["3", "2"], indirect=True, ids=["v3", "v2"])
def test_sdk_validates_body_and_never_retries_an_invalid_acknowledgement(installation):
    site = installation("enterprise")
    site.verify_export(["createWorkbook", "getWorkbook"])
    site.routes.update(getWorkbook={"bad": True}, createWorkbook={"bad": True})
    client = _ConfiguredHTTPClient(
        site.config,
        auth=None,
        installation=site.config.installation,
        sdk_version=datalens_sdk.__version__,
        base_url=site.config.base_url,
        transport=httpx.MockTransport(site.http),
    )
    client.capabilities = site.runtime.capabilities
    try:
        with pytest.raises(InputContractError):
            client.post_json("/rpc/createWorkbook", {"title": "Example", "unreviewed": True})
        assert not site.calls
        with pytest.raises(UncertainWriteError):
            client.post_json("/rpc/createWorkbook", site.sample("createWorkbook", response=False))
        with pytest.raises(DataLensApiError):
            client.post_json("/rpc/getWorkbook", {"workbookId": "target"})
        assert [name for name, _ in site.calls] == ["createWorkbook", "getWorkbook"]
    finally:
        client.close()


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize("installation", ["3", "2"], indirect=True, ids=["v3", "v2"])
def test_workbook_requires_real_permissions_only_supplied_on_request(installation, edition):
    site = installation(edition)
    site.verify_export(["getWorkbook"])
    reply = site.sample("getWorkbook")
    reply.update(workbookId="book", title="Example")

    def provider(body):
        return {
            key: value for key, value in reply.items() if key != "permissions" or body.get("includePermissionsInfo")
        }

    site.routes["getWorkbook"] = provider
    result = site.invoke("object_get", object_type="workbook", object_id="book")
    assert result["ok"], result
    assert site.calls == [("getWorkbook", {"workbookId": "book", "includePermissionsInfo": True})]
    site.routes["getWorkbook"] = provider({})
    fail = site.invoke("object_get", object_type="workbook", object_id="book")
    assert not fail["ok"], fail
    assert len(site.calls) == 2


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_schema_explains_live_response_and_legacy_authoring_limits(edition):
    from datalens_dev_mcp.api.schemas import OperationRegistry

    archived = OperationRegistry.load(edition, "2")
    latest = OperationRegistry.load(edition, "3")
    for name in ("createWizardChart", "updateWizardChart", "createDashboard", "updateDashboard"):
        assert "v2" in archived.schema(name)["adapter_note"]
        assert "v2" not in latest.schema(name).get("adapter_note", "")
    if edition == "yacloud":
        assert "publish" in archived.schema("updateHtmlPage")["adapter_note"]
    assert "unverified_source_type" in latest.schema("getDataset")["adapter_note"]
    assert "adapter_note" not in latest.get("getDataset")
