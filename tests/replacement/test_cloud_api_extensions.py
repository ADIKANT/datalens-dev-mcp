"""Domain boundaries in the Cloud v3 reference. No endpoint is selected by the caller."""
import pytest

from datalens_dev_mcp.api.errors import DataLensApiError
from datalens_dev_mcp.api.schemas import OperationRegistry


def test_lakehouse_jobs_are_discoverable_but_cannot_run(installation):
    site = installation("yacloud")
    names = {op["method"] for op in site.registry.list() if op["group"] == "LakehouseJobs"}
    assert names == {
        "parseLakehouseJobConfig", "createLakehouseJob", "getLakehouseJob", "listLakehouseJobs",
        "deleteLakehouseJob", "downloadLakehouseJobFiles", "executeLakehouseJob", "getLakehouseJobInstance",
        "listLakehouseJobInstances", "cancelLakehouseJobInstance", "deleteLakehouseJobInstance",
        "readLakehouseJobInstanceLogs", "downloadLakehouseJobInstanceFiles",
    }
    for active in (False, True):
        if active:
            site.verify_export(sorted(names | {"listSparkApplications"}))
        for name in sorted(names):
            status = site.invoke("capabilities", method=name)["method_check"]
            assert status["availability"] == "provider_mcp_disabled" and status["tool"] is None
            row = site.invoke("method_schema", method=name)["operation"]
            assert row["execution_blocked"] and row["provider_mcp_disabled"] and not row["implemented"]
            assert row["verification_status"] == "schema_and_refusal_tested" and not row["provider_verified"]
            for route in (site.runtime.api.read, site.runtime.api.write):
                with pytest.raises(DataLensApiError) as blocked:
                    route(name, {})
                assert blocked.value.remote_code == "provider_mcp_disabled"
                assert blocked.value.dispatch_state == "not_dispatched"
        assert not site.calls
    assert site.runtime.capabilities.state("listSparkApplications") == "available"


def test_removed_policy_flag_never_silently_promotes_a_job(installation):
    from test_enterprise_installation import spec

    site = installation()
    method = "executeLakehouseJob"
    site.runtime.capabilities.apply(spec("yacloud", method))
    assert site.runtime.capabilities.state(method) == "schema_mismatch"
    with pytest.raises(DataLensApiError):
        site.runtime.capabilities.require(method)
    assert not site.calls


def test_new_methods_stay_in_cloud_v3():
    for method in ["searchDataCatalog", "getFileSources", "createSkill", "executeLakehouseJob"]:
        assert method in OperationRegistry.load("yacloud").catalog()["operations"]
        for edition, version in (("enterprise", "3"), ("enterprise", "2"), ("yacloud", "2")):
            assert method not in OperationRegistry.load(edition, version).catalog()["operations"]
