"""An SDK default omitted on Enterprise must not leave a successful save uncertain."""
from copy import deepcopy

import pytest
from test_enterprise_26_10 import _active_site
from test_enterprise_swagger import enterprise_spec
from test_public_provider_writes import _stub

from datalens_dev_mcp.operation_store import OperationStore


def _save_indicator(installation, monkeypatch, tmp_path):
    doc = enterprise_spec("getDataset", "createWizardChart", "getWizardChart")
    site = _active_site(installation, tmp_path, doc)
    state = _stub(site, "WizardChart", True, monkeypatch)
    entry = state["entry"]
    entry.update(type="metric_wizard_node", publishedId="next")
    save = site.routes["createWizardChart"]

    def echo(request):
        data = deepcopy(request)
        data["data"]["visualization"].pop("metricComparison", None)
        return save(data)

    site.routes["createWizardChart"] = echo
    draft = {"object_type": "wizard_chart", "client_ref": "indicator", "name": "Page",
             "wizard": {"dataset_id": "dataset", "visualization": "indicator", "roles": {"measures": ["field"]}}}
    result = site.invoke("object_create", operation_id="indicator", destination={"workbook_id": "book"},
                         drafts=[draft], delivery_mode="save")
    return site, result, entry


def test_indicator_create_omits_unadvertised_sdk_default(installation, monkeypatch, tmp_path):
    site, result, entry = _save_indicator(installation, monkeypatch, tmp_path)
    assert result["ok"] and result["results"][0]["write_verified"], result
    wire = dict(site.calls)["createWizardChart"]["data"]["visualization"]
    assert "metricComparison" not in wire
    assert wire == entry["data"]["visualization"] and wire["measures"]["items"][0]["guid"] == "field"
    assert entry["revId"] == entry["savedId"] == entry["publishedId"] == "next"
    assert {"getWizardChart", "createWizardChart"} <= site.validated


@pytest.mark.parametrize("case", [
    "empty", "measure", "settings", "null", "changed", "extra_settings", "missing_format", "wrong_revision",
])
def test_old_indicator_receipt_reconciles_only_missing_exact_default(installation, monkeypatch, tmp_path, case):
    site, _, entry = _save_indicator(installation, monkeypatch, tmp_path)
    store = OperationStore()
    record = store.get("indicator")
    row = record["results"][0]
    row.update(status="uncertain", code="readback_mismatch", write_verified=False)
    record.update(status="uncertain", ok=False)
    visual = row["desired"]["data"]["visualization"]
    comparison = visual["metricComparison"] = {"items": []}
    if case == "measure":
        comparison["items"].append({"datasetId": "dataset", "guid": "different"})
    elif case == "settings":
        comparison["settings"] = {"period": "week"}
    elif case == "null":
        entry["data"]["visualization"]["metricComparison"] = None
    elif case == "changed":
        entry["data"]["visualization"]["metricComparison"] = {"items": [{"guid": "different"}]}
    elif case == "extra_settings":
        entry["data"]["visualization"]["metricComparison"] = {"items": [], "settings": {"period": "week"}}
    elif case == "missing_format":
        visual["measures"]["items"][0]["formatting"] = {"precision": 3}
    elif case == "wrong_revision":
        entry.update(savedId="other", revId="other")
    store.put(record)
    site.calls.clear()
    check = site.invoke("operation_reconcile", operation_id="indicator")
    assert not check["write_replayed"] and [name for name, _ in site.calls] == ["getWizardChart"]
    item, = check["results"]
    assert check["ok"] is (case == "empty"), check
    if case == "empty":
        assert item["write_verified"] and item["code"] == "reconciled_applied" and not item["readback_diff"]
        assert item["normalizations"][0]["path"] == "/data/visualization/metricComparison"
        assert store.get("indicator")["results"][0]["desired"]["data"]["visualization"] == visual
    else:
        assert item["status"] == "uncertain" and not item["write_verified"]
        if case in ("measure", "settings", "null", "changed", "extra_settings"):
            assert not item["normalizations"] and item["readback_diff"]
