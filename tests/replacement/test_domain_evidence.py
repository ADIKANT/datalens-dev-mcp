import pytest
from test_report_lifecycle import report_site

from datalens_dev_mcp.api.errors import DataLensApiError
from datalens_dev_mcp.server import _cleanup_service


def test_generated_operation_id_can_be_used_after_lost_ownership_response(installation):
    site = installation()
    site.routes["createEntryLock"] = TimeoutError("lost")
    result = site.invoke("entry_lock", action="acquire", entry_id="entry", duration_ms=5000)
    assert result["code"] == "write_outcome_unknown"
    receipt = site.invoke("operation_get", operation_id=result["operation_id"])
    assert receipt["status"] == "uncertain" and len(site.calls) == 1


def test_folder_model_checked_before_directory_read(installation):
    site = installation()
    site.routes["getTenantDetails"] = {
        **site.sample("getTenantDetails"),
        "orgId": site.config.org_id,
        "foldersEnabled": False,
    }
    result = site.invoke("navigation", action="directory")
    assert result.get("code") == "feature_disabled", result
    assert site.calls == [("getTenantDetails", {})]


@pytest.mark.parametrize("edition", ["enterprise", "yacloud"])
def test_a_hidden_point_lookup_does_not_authorize_cleanup_or_prove_deletion(installation, edition):
    site, _ = report_site(installation, edition)
    site.routes["getReport"] = DataLensApiError("hidden", http_status=404, response_received=True)
    item = {"object_type": "report", "object_id": "report"}
    result = site.invoke("cleanup_preview", candidates=[item], preserve_roots=[])
    assert not result["complete"], result
    service = _cleanup_service()
    with pytest.raises(DataLensApiError):
        service._already_absent(item)
    site.routes["getEntries"] = {"entries": [], "nextPageToken": "more"}
    assert not service._already_absent({**item, "write_returned": True})
    site.routes["getEntries"] = {"entries": []}
    assert service._already_absent({**item, "write_returned": True})
    assert site.calls[-1][1]["ids"] == ["report"]
