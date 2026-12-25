"""Dataset references are sets within one dependency, without weakening ordered readback."""

from copy import deepcopy

import pytest
from test_public_provider_objects import _dataset
from test_public_provider_writes import _stub

from datalens_dev_mcp.operation_store import OperationStore

BASE = "/dataset/result_schema_aux/inter_dependencies/deps"
REFS = BASE + "/1/ref_field_ids"


def _snapshot():
    state = _dataset()
    content = state["dataset"]
    field = content["result_schema"][0]
    direct = [
        dict(field, guid=key, title=key.title(), avatar_id=key, source=key)
        for key in ("revenue", "cost")
    ]
    formula = {"calc_mode": "formula", "type": "MEASURE", "cast": "integer",
               "data_type": "integer", "aggregation": "sum", "valid": True}
    content["result_schema"] = [*direct,
        dict(formula, guid="charge", title="Charge", formula="[Cost] * 2"),
        dict(formula, guid="net", title="Net", formula="[Revenue] - [Charge]"),
    ]
    for key in ("revenue", "cost"):
        content["source_avatars"].append({"id": key, "source_id": "src-" + key,
                                           "is_root": key == "revenue", "managed_by": "user"})
    content["sources"] = [
        {"id": "src-" + k, "title": k, "source_type": "CH_SUBSELECT", "connection_id": "connection",
         "parameters": {"manual": True, "subsql": f"SELECT 1 AS product, {n} AS {k}"}, "valid": True}
        for k, n in (("revenue", 15), ("cost", 4))
    ]
    on = {"calc_mode": "direct", "source": "product"}
    content["avatar_relations"] = [{
        "id": "join", "left_avatar_id": "revenue", "right_avatar_id": "cost",
        "join_type": "left", "required": False, "managed_by": "user",
        "conditions": [{"left": on, "right": on, "type": "binary", "operator": "eq"}],
    }]
    content["result_schema_aux"] = {"inter_dependencies": {"deps": [
        {"dep_field_id": "charge", "ref_field_ids": ["cost"]},
        {"dep_field_id": "net", "ref_field_ids": ["revenue", "charge"]},
    ]}}
    return state


def _deps(content):
    return content["result_schema_aux"]["inter_dependencies"]["deps"]


def _create(site, monkeypatch, change=None, snapshot=None):
    row = _stub(site, "Dataset", True, monkeypatch)
    send = site.routes["createDataset"]

    def create(payload):
        reply = send(payload)
        row["publishedId"] = row["revId"]
        _deps(row["dataset"])[1]["ref_field_ids"].reverse()
        if change:
            change(row)
        return reply

    site.routes["createDataset"] = create
    original = deepcopy(snapshot or _snapshot())
    draft = {"client_ref": "profit", "object_type": "dataset", "name": "Profit", "snapshot": snapshot or _snapshot()}
    result = site.invoke("object_create", drafts=[draft], destination={"workbook_id": "book"}, operation_id="create")
    assert draft["snapshot"] == original
    return row, result


@pytest.mark.parametrize("swap_coordinates", [False, True])
def test_geopoint_dependency_order_does_not_authorize_coordinate_swap(enterprise_26_10, monkeypatch, swap_coordinates):
    state = _snapshot()
    content = state["dataset"]
    lat, lon, _, point = content["result_schema"]
    for field, name in ((lat, "Latitude"), (lon, "Longitude")):
        field.update(title=name, cast="float", data_type="float", type="DIMENSION", aggregation="none")
    point.update(title="Position", type="DIMENSION", cast="geopoint", data_type="geopoint",
                 formula="GEOPOINT([Latitude], [Longitude])", aggregation="none")
    _deps(content)[1]["ref_field_ids"] = [lat["guid"], lon["guid"]]

    def edit(row):
        if swap_coordinates:
            row["dataset"]["result_schema"][-1]["formula"] = "GEOPOINT([Longitude], [Latitude])"

    row, result = _create(enterprise_26_10, monkeypatch, edit, state)
    item, = result["results"]
    assert item["code"] == ("readback_mismatch" if swap_coordinates else "readback_verified"), result
    assert _deps(row["dataset"])[1]["ref_field_ids"] == [lon["guid"], lat["guid"]]
    assert point["formula"] == "GEOPOINT([Latitude], [Longitude])"


def test_native_creation_preserves_authored_and_observed_orders(wire, monkeypatch):
    site = wire
    assert site.invoke("auth_check")["ok"]
    site.calls.clear()
    row, result = _create(site, monkeypatch)
    item, = result["results"]
    assert result["status"] == "completed" and item["code"] == "readback_verified", item
    assert item["write_verified"] and item["returned_revision"] == item["observed_revision"] == "next"
    assert item["dataset_validation"]["status"] == "valid" and not item["readback_diff"]
    assert item["normalizations"] == [{"path": REFS, "classification": "dataset_reference_order", "count": 2}]
    assert [m for m, _ in site.calls] == ["createDataset", "getDataset"]
    sent = site.calls[0][1]["dataset"]
    assert _deps(sent)[1]["ref_field_ids"] == ["revenue", "charge"]
    retained = OperationStore().get("create")["results"][0]
    assert retained["desired"]["dataset"] == sent
    expected = deepcopy(sent)
    _deps(expected)[1]["ref_field_ids"] = ["charge", "revenue"]
    assert retained["readback"]["object"]["dataset"] == row["dataset"] == expected
    assert row["savedId"] == row["publishedId"] == row["revId"] == "next"
    published = site.invoke("object_get", object_type="dataset", object_id="dataset", branch="published")
    assert published["object"]["dataset"] == expected
    assert site.invoke("operation_reconcile", operation_id="create")["status"] == "completed"
    assert [m for m, _ in site.calls if m != "getDataset"] == ["createDataset"]
    site.routes["validateDataset"] = deepcopy(row)
    checked = site.invoke("dataset_validate", dataset_id="dataset", provider=True, include_provider_state=True)
    assert checked["ok"] and checked["validated_dataset"] == expected
    validated, = [p for m, p in site.calls if m == "validateDataset"]
    assert validated == {"datasetId": "dataset", "workbookId": "book", "data": {"dataset": expected}}


@pytest.mark.parametrize("drift,path", [
    ("loss", REFS), ("duplicate", REFS), ("replacement", REFS),
    ("owner", BASE + "/1/dep_field_id"), ("dependency_order", BASE),
    ("field_order", "/dataset/result_schema/0/"), ("formula", "/dataset/result_schema/3/formula"),
    ("source_order", "/dataset/sources/0/"), ("join", "/dataset/avatar_relations/0/required"),
])
def test_order_cannot_hide_changed_content(enterprise_26_10, monkeypatch, drift, path):
    def change(row):
        content = row["dataset"]
        deps = _deps(content)
        if drift == "loss":
            deps[1]["ref_field_ids"].pop()
        elif drift == "duplicate":
            deps[1]["ref_field_ids"] = ["revenue", "charge", "charge"]
        elif drift == "replacement":
            deps[1]["ref_field_ids"][1] = "cost"
        elif drift == "owner":
            deps[1]["dep_field_id"] = "revenue"
        elif drift == "dependency_order":
            deps.reverse()
        elif drift == "field_order":
            content["result_schema"].reverse()
        elif drift == "formula":
            content["result_schema"][3]["formula"] = "[Charge] - [Revenue]"
        elif drift == "source_order":
            content["sources"].reverse()
        elif drift == "join":
            content["avatar_relations"][0]["required"] = True

    site = enterprise_26_10
    _, result = _create(site, monkeypatch, change)
    item, = result["results"]
    assert item["status"] == "uncertain" and item["code"] == "readback_mismatch"
    assert item["effect_outcome"] == "applied" and not item.get("write_verified")
    assert any(row["path"].startswith(path) for row in item["readback_diff"])
    assert [m for m, _ in site.calls] == ["createDataset", "getDataset"]


@pytest.mark.parametrize("mode", ["save", "publish"])
def test_update_sends_original_order_and_confirms_only_the_returned_revision(enterprise_26_10, monkeypatch, mode):
    site = enterprise_26_10
    row = _stub(site, "Dataset", False, monkeypatch)
    row.update(_snapshot())
    send = site.routes["updateDataset"]

    def save(body):
        reply = send(body)
        if mode == "publish":
            row["publishedId"] = row["savedId"]
        _deps(row["dataset"])[1]["ref_field_ids"].reverse()
        return reply

    site.routes["updateDataset"] = save
    target = {"object_type": "dataset", "object_id": "dataset"}
    expected = deepcopy(row["dataset"]["result_schema_aux"])
    expected["inter_dependencies"]["deps"][1]["ref_field_ids"] = ["charge", "revenue"]
    change = {"dataset": {"result_schema_aux": expected, "description": "Updated"}}
    diff = site.invoke("object_diff", **target, patch=change, include_proposed=True)
    assert BASE in [c["path"] for c in diff["changes"]]
    assert diff["proposed"]["dataset"]["result_schema_aux"] == expected
    saved = site.invoke("object_update", changes=[{**target, "expected_revision": "saved", "patch": change}],
                        delivery_mode=mode, operation_id="edit")
    item, = saved["results"]
    assert saved["status"] == "completed" and item["write_verified"], item
    assert item["normalizations"][0]["path"] == REFS and not item["readback_diff"]
    sent, = [p for m, p in site.calls if m == "updateDataset"]
    assert sent["data"]["dataset"]["result_schema_aux"] == expected
    assert row["dataset"]["description"] == "Updated"
    assert _deps(row["dataset"])[1]["ref_field_ids"] == ["revenue", "charge"]
    assert row["publishedId"] == ("next" if mode == "publish" else "published")


def test_cloud_snapshot_keeps_positional_comparison(installation, monkeypatch):
    site = installation()
    _, result = _create(site, monkeypatch)
    item, = result["results"]
    assert item["code"] == "readback_mismatch" and not item["normalizations"]
    assert [d["path"] for d in item["readback_diff"]] == [REFS + "/0", REFS + "/1"]


def test_malformed_references_never_become_equal_through_set_conversion():
    from datalens_dev_mcp.dataset.observed import align_reference_order

    expected = _snapshot()
    for wanted, observed in [
        (["A", "B", "A"], ["A", "B", "B"]),
        (["A", "B", "A"], ["A", "A", "B"]),
        (["A", "B"], ["B", "B"]), (["A", "B"], ["b", "A"]),
        ([True, "A"], ["A", True]), ([" ", "A"], ["A", " "]),
        (["A", {}], [{}, "A"]), (["A", "B"], "BA"),
    ]:
        _deps(expected["dataset"])[1]["ref_field_ids"] = wanted
        actual = deepcopy(expected)
        _deps(actual["dataset"])[1]["ref_field_ids"] = observed
        prior = deepcopy(actual)
        assert not align_reference_order(actual, expected) and actual == prior


@pytest.mark.parametrize("drift", ["access", "revision", "pointer"])
def test_unverified_result_keeps_the_original_mismatch(enterprise_26_10, monkeypatch, drift):
    site = enterprise_26_10
    row = _stub(site, "Dataset", True, monkeypatch)

    def read(body):
        current = deepcopy(row)
        _deps(current["dataset"])[1]["ref_field_ids"].reverse()
        if drift == "access":
            current["dataset"]["sources"][0]["error"] = {"code": "SOURCE_FAILURE"}
        elif drift == "revision":
            current.update(revId="other", savedId="other")
        else:
            current["savedId"] = "newer"
        return current

    site.routes["getDataset"] = read
    draft = {"client_ref": "profit", "object_type": "dataset", "name": "Profit", "snapshot": _snapshot()}
    result = site.invoke("object_create", drafts=[draft], destination={"workbook_id": "book"}, operation_id="create")
    item, = result["results"]
    assert not item.get("write_verified") and not item.get("normalizations")
    assert not result["ok"] and item["effect_outcome"] == "applied"
    assert [m for m, _ in site.calls].count("createDataset") == 1


def _legacy(site, monkeypatch, *, resolve=True):
    with monkeypatch.context() as old:
        old.setattr("datalens_dev_mcp.dataset.observed.align_reference_order", lambda *_: [])
        row, initial = _create(site, old)
        item, = initial["results"]
        assert initial["status"] == "uncertain" and item["code"] == "readback_mismatch"
        assert [delta["path"] for delta in item["readback_diff"]] == [REFS + "/0", REFS + "/1"]
        if resolve:
            prior = site.invoke("operation_reconcile", operation_id="create")
            assert prior["status"] == "resolved" and not prior["write_replayed"]
            assert prior["results"][0]["code"] == "applied_history_unverified"
            assert prior["results"][0]["continuation_requires_fresh_cas"]
    assert [m for m, _ in site.calls].count("createDataset") == 1
    site.calls.clear()
    return row, OperationStore().get("create")


@pytest.mark.parametrize("stage", ["uncertain", "resolved", "original_order"])
def test_reconcile_is_read_only_and_preserves_both_receipts(enterprise_26_10, monkeypatch, stage):
    site = enterprise_26_10
    row, receipt = _legacy(site, monkeypatch, resolve=stage != "uncertain")
    if stage == "original_order":
        _deps(row["dataset"])[1]["ref_field_ids"].reverse()
    prior, = receipt["results"]
    result = site.invoke("operation_reconcile", operation_id="create")
    assert result["status"] == "completed" and result["ok"] and not result["write_replayed"], result
    item, = result["results"]
    assert result["operation_id"] == receipt["operation_id"] == "create"
    assert item["target"] == prior["target"] == {"object_type": "dataset", "object_id": "dataset"}
    assert item["code"] == "reconciled_applied" and item["write_verified"]
    assert not item.get("continuation_requires_fresh_cas") and not item["readback_diff"]
    assert item["observed_revision"] == item["returned_revision"] == "next"
    assert site.calls == [("getDataset", {"datasetId": "dataset"})]
    stored = OperationStore().get("create")["results"][0]
    assert stored["history"] == prior.pop("history", []) + [prior]
    assert stored["readback"]["object"] == row
    site.calls.clear()
    again = site.invoke("operation_reconcile", operation_id="create")
    assert again["status"] == "completed" and not again["write_replayed"] and not site.calls


@pytest.mark.parametrize("drift", [
    "revision", "workbook", "formula", "added_metadata", "missing_reference", "policy",
    "incomplete", "missing_history", "fabricated_diff", "changed_evidence", "wrong_scope",
])
def test_reconciliation_requires_intact_evidence_and_current_identity(enterprise_26_10, monkeypatch, drift):
    site = enterprise_26_10
    row, record = _legacy(site, monkeypatch)
    item, = record["results"]
    if drift == "revision":
        row.update(revId="other", savedId="other", publishedId="other")
    elif drift == "workbook":
        row["workbook_id"] = "other"
    elif drift == "formula":
        row["dataset"]["result_schema"][-1]["formula"] = "[Revenue] + [Charge]"
    elif drift == "added_metadata":
        row["dataset"]["result_schema"][0]["description"] = "Extra"
    elif drift == "missing_reference":
        _deps(row["dataset"])[1]["ref_field_ids"].pop()
    elif drift == "policy":
        from test_enterprise_26_10 import _secured_dataset

        row["dataset"]["rls2"] = _secured_dataset()["dataset"]["rls2"]
    elif drift == "incomplete":
        item["readback_diff_complete"] = False
    elif drift == "missing_history":
        item.pop("history")
    elif drift == "fabricated_diff":
        item["readback_diff"][0]["observed"] = "other"
    elif drift == "changed_evidence":
        item["history"][-1]["readback"]["object"]["dataset"]["description"] = "Extra"
    elif drift == "wrong_scope":
        record["provider_scope"] = "different"

    original = OperationStore().put(record)
    result = site.invoke("operation_reconcile", operation_id="create")
    assert not result["ok"] and "private-" not in str(result)
    if drift == "wrong_scope":
        assert result["code"] == "scope_mismatch"
    else:
        assert result["status"] == "resolved" and result["results"][0]["continuation_requires_fresh_cas"]
        assert not result["write_replayed"]
    assert OperationStore().get("create") == original
    reads = drift in {"revision", "workbook", "formula", "added_metadata", "missing_reference", "policy"}
    assert site.calls == ([("getDataset", {"datasetId": "dataset"})] if reads else [])


def test_rechecking_one_dataset_keeps_the_other_item_on_hold(enterprise_26_10, monkeypatch):
    site = enterprise_26_10
    states = {}

    def create(body):
        key = body["name"]
        row = {**_dataset(), "id": key, "name": key, "revId": "new", "savedId": "new", "publishedId": "new",
               "dataset": deepcopy(body["dataset"])}
        _deps(row["dataset"])[1]["ref_field_ids"].reverse()
        if key == "changed":
            row["dataset"]["result_schema"][-1]["formula"] = "[Charge] - [Revenue]"
        states[key] = row
        return row

    site.routes.update(createDataset=create, getDataset=lambda body: states[body["datasetId"]])
    drafts = [{"client_ref": name, "object_type": "dataset", "name": name, "snapshot": _snapshot()}
              for name in ("reordered", "changed")]
    with monkeypatch.context() as old:
        old.setattr("datalens_dev_mcp.dataset.observed.align_reference_order", lambda *_: [])
        start = site.invoke("object_create", drafts=drafts, destination={"workbook_id": "book"}, operation_id="pair")
        assert [item["status"] for item in start["results"]] == ["uncertain", "uncertain"]
        prior = site.invoke("operation_reconcile", operation_id="pair")
        assert prior["status"] == "resolved"
    site.calls.clear()
    confirmed = site.invoke("operation_reconcile", operation_id="pair")
    assert not confirmed["ok"] and not confirmed["write_replayed"] and confirmed["status"] == "resolved"
    good, held = confirmed["results"]
    assert good["code"] == "reconciled_applied" and good["write_verified"]
    assert held["code"] == "applied_history_unverified" and held["continuation_requires_fresh_cas"]
    assert site.calls == [("getDataset", {"datasetId": "reordered"})]
