"""Workbook-scoped validation uses the destination or saved parent, never the connection owner."""
from copy import deepcopy

import pytest
from test_enterprise_26_10 import _active_site, _data_doc, _secured_dataset
from test_public_provider_writes import _draft, _stub

from datalens_dev_mcp.api.errors import DataLensApiError


def _edit(site, patch, *, operation="edit"):
    return site.invoke("object_update", operation_id=operation, changes=[{
        "object_type": "dataset", "object_id": "dataset", "expected_revision": "saved", "patch": patch,
    }])


def _restricted(payload):
    if payload.get("workbookId") != "book":
        raise DataLensApiError("Wrong context", method="validateDataset", response_received=True, http_status=403)


def test_subselect_edit_uses_dataset_parent_and_preserves_policies(installation, tmp_path, monkeypatch):
    site = _active_site(installation, tmp_path, _data_doc())
    row = _stub(site, "Dataset", False, monkeypatch)
    row.update(_secured_dataset())
    source, = row["dataset"]["sources"]
    source.update(source_type="CH_SUBSELECT", parameters={"subsql": "SELECT 1 AS count", "manual": True})
    original = deepcopy(row)

    def validate(payload):
        _restricted(payload)
        return original

    site.routes["validateDataset"] = validate
    check = site.invoke("dataset_validate", dataset_id="dataset", provider=True, refresh_source_ids=["source"])
    assert check["ok"] and check["validation"]["status"] == "valid", check
    changed = deepcopy(source)
    changed["parameters"]["subsql"] = "SELECT 2 AS count"
    result = _edit(site, {"dataset": {"sources": [changed]}})
    assert result["ok"] and result["results"][0]["write_verified"], result
    expected = deepcopy(original["dataset"])
    del expected["rls"]
    expected["sources"] = [changed]
    assert dict(site.calls)["updateDataset"] == {
        "datasetId": "dataset", "workbookId": "book", "data": {"dataset": expected, "mode": "save"},
    }
    assert "private-" not in str(result) and row["dataset"]["rls2"] == original["dataset"]["rls2"]


@pytest.mark.parametrize("mode", ["correct", "different", "absent"])
def test_create_validation_uses_only_destination(installation, tmp_path, monkeypatch, mode):
    site = _active_site(installation, tmp_path, _data_doc())
    state = _stub(site, "Dataset", True, monkeypatch)
    validate = site.routes["validateDataset"]
    destination = {"workbook_id": "book"}
    if mode == "absent":
        destination = {"collection_id": "parent"}
        state.pop("workbook_id")

    def scoped(payload):
        if mode == "absent":
            assert "workbookId" not in payload
            return validate(payload)
        _restricted(payload)
        return {**validate(payload), "workbook_id": "book" if mode == "correct" else "wrong"}

    site.routes["validateDataset"] = scoped
    result = site.invoke("object_create", drafts=[_draft("Dataset")], destination=destination, operation_id="new")
    if mode == "different":
        assert not result["ok"] and "createDataset" not in dict(site.calls)
        assert result["results"][0]["code"] == "identity_mismatch"
    else:
        assert result["ok"], result
        assert dict(site.calls)["createDataset"].get("workbook_id") == destination.get("workbook_id")


def test_parentless_validation_and_update_omit_selector(installation, tmp_path, monkeypatch):
    site = _active_site(installation, tmp_path, _data_doc())
    row = site.routes["validateDataset"] = _stub(site, "Dataset", False, monkeypatch)
    row.pop("workbook_id")
    assert site.invoke("dataset_validate", dataset_id="dataset", provider=True)["ok"]
    assert _edit(site, {"dataset": {"description": "After"}})["ok"]
    assert all("workbookId" not in payload for _, payload in site.calls)


@pytest.mark.parametrize("moment", ["validation", "second_read", "readback", "patch", "absent", "ack"])
def test_changed_workbook_blocks_or_leaves_save_unverified(installation, tmp_path, monkeypatch, moment):
    site = _active_site(installation, tmp_path, _data_doc())
    row = _stub(site, "Dataset", False, monkeypatch)
    if moment == "validation":
        site.routes["validateDataset"] = {**row, "workbook_id": "other"}
        result = site.invoke("dataset_validate", dataset_id="dataset", provider=True, include_provider_state=True)
        assert not result["ok"] and result["code"] == "identity_mismatch" and "validated_dataset" not in result
        return
    reads = 0

    def current(payload):
        nonlocal reads
        reads += 1
        if moment == "absent" and reads == 3:
            return {k: v for k, v in row.items() if k != "workbook_id"}
        if (moment == "second_read" and reads == 2) or (moment == "readback" and reads == 3):
            return {**row, "workbook_id": "other"}
        return row

    site.routes["getDataset"] = current
    patch = {"dataset": {"description": "After"}}
    if moment == "ack":
        save = site.routes["updateDataset"]
        site.routes["updateDataset"] = lambda payload: {**save(payload), "workbook_id": "other"}
    if moment == "patch":
        patch["workbook_id"] = "other"
    result = _edit(site, patch)
    item, = result["results"]
    assert not result["ok"]
    if moment == "ack":
        assert item["status"] == "uncertain" and [name for name, _ in site.calls].count("updateDataset") == 1
    elif moment in ("readback", "absent"):
        assert item["status"] == "uncertain" and not item["verification_checks"]["identity"]
        assert [name for name, _ in site.calls].count("updateDataset") == 1
    else:
        assert item["dispatch_state"] == "not_dispatched" and "updateDataset" not in dict(site.calls)


@pytest.mark.parametrize("method", ["validateDataset", "updateDataset"])
def test_changed_workbook_selector_contract_never_falls_back(installation, tmp_path, monkeypatch, method):
    site = _active_site(installation, tmp_path, _data_doc())
    _stub(site, "Dataset", False, monkeypatch)
    doc = _data_doc()
    schema = doc["paths"]["/rpc/" + method]["post"]["requestBody"]["content"]["application/json"]["schema"]
    schema["properties"]["workbookId"] = {"type": "integer"}
    site.runtime.capabilities.apply(doc)
    if method == "validateDataset":
        result = site.invoke("dataset_validate", dataset_id="dataset", provider=True)
    else:
        result = _edit(site, {"dataset": {"description": "After"}})["results"][0]
    assert result["code"] == "schema_mismatch" and result["dispatch_state"] == "not_dispatched"
    assert method not in dict(site.calls)
