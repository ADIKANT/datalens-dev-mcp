"""An embedded denial may be rechecked only with the parent and revision from a verified Dataset read."""
from copy import deepcopy

import pytest
from test_enterprise_26_10 import _secured_dataset
from test_public_provider_writes import _draft, _stub

from datalens_dev_mcp.api.budget import operation_budget
from datalens_dev_mcp.api.errors import DataLensApiError
from datalens_dev_mcp.operation_store import OperationStore

DENIED = "ERR.DS_API.REFERENCED_ENTRY_ACCESS_DENIED"


def _restricted(site, state, change=None):
    def read(body):
        result = deepcopy(state)
        result["revId"] = body.get("rev_id", result["revId"])
        source = result["dataset"]["sources"][0]
        if "workbookId" not in body:
            source["error"] = {"code": DENIED, "message": "private-comment", "details": {"query": "private-sql"}}
        elif change:
            change(result, source)
        return result
    site.routes["getDataset"] = read


@pytest.mark.parametrize("options,revision", [
    ({}, "saved"), ({"branch": "published"}, "published"), ({"revision_id": "historic"}, "historic"),
])
def test_embedded_denial_rechecks_the_exact_selected_revision(enterprise_26_10, options, revision):
    site = enterprise_26_10
    state = _secured_dataset()
    _restricted(site, state)
    read = site.invoke("object_get", object_type="dataset", object_id="dataset", **options)
    assert read["ok"] and read["object"] == dict(state, revId=revision), read.get("code")
    assert read["identity"]["revision_id"] == revision
    assert site.calls[-1] == ("getDataset", {"datasetId": "dataset", "workbookId": "book", "rev_id": revision})
    assert len(site.calls) == (3 if revision == "published" else 2)
    assert all(k == "getDataset" for k, _ in site.calls) and "private-comment" not in str(read)
    site.calls.clear()
    site.routes["getDataset"] = state
    assert site.invoke("object_get", object_type="dataset", object_id="dataset")["ok"]
    assert site.calls == [("getDataset", {"datasetId": "dataset"})]


@pytest.mark.parametrize("drift", [
    "denied", "http", "wrong_id", "parent", "missing_parent", "pointer", "revision", "inner_revision",
    "source", "connection", "subsql", "policy", "other_error", "type_change", "extra",
])
def test_real_denials_and_context_drift_cannot_repair_an_unscoped_read(enterprise_26_10, drift):
    site = enterprise_26_10
    state = _secured_dataset()
    state["dataset"]["sources"][0].update(source_type="CH_SUBSELECT", parameters={"subsql": "SELECT 1", "manual": True})

    def change(row, source):
        if drift == "denied":
            source["error"] = {"code": DENIED, "message": "private-comment"}
        elif drift == "http":
            raise DataLensApiError("permission denied", method="getDataset", http_status=403, response_received=True)
        elif drift == "wrong_id":
            row["id"] = "different"
        elif drift == "parent":
            row["workbook_id"] = "different"
        elif drift == "missing_parent":
            del row["workbook_id"]
        elif drift == "pointer":
            row["savedId"] = "other"
        elif drift == "revision":
            row["revId"] = "other"
        elif drift == "inner_revision":
            row["dataset"]["revision_id"] = "another"
        elif drift == "source":
            source["id"] = "substitute"
        elif drift == "connection":
            source["connection_id"] = "substitute"
        elif drift == "subsql":
            source["parameters"]["subsql"] = "SELECT 2"
        elif drift == "policy":
            row["dataset"]["rls2"] = {}
        elif drift == "other_error":
            source["error"] = {"code": "DIFFERENT", "message": "private-comment"}
        elif drift == "type_change":
            source["parameters"]["manual"] = 1
        else:
            row["dataset"]["sources"].append({**source, "id": "second"})

    _restricted(site, state, change)
    result = site.invoke("dataset_validate", dataset_id="dataset", provider=True)
    assert not result["ok"] and "private-" not in str(result) and result["provider_writes"] == 0, result
    assert [k for k, _ in site.calls] == ["getDataset", "getDataset"]
    if drift in ("denied", "http"):
        assert result["code"] == "permission_denied"
    else:
        assert result["code"] in {"identity_mismatch", "invalid_response", "source_error"}


@pytest.mark.parametrize("missing", ["parent", "source_id", "connection", "budget", "duplicate"])
def test_no_requery_without_a_proven_scope_and_remaining_budget(wire, missing):
    site = wire
    state = _secured_dataset()
    source = state["dataset"]["sources"][0]
    if missing == "parent":
        state.pop("workbook_id")
    elif missing == "connection":
        del source["connection_id"]
    elif missing == "source_id":
        source["id"] = ""
    elif missing == "duplicate":
        state["dataset"]["sources"].append(deepcopy(source))
    _restricted(site, state)
    with operation_budget(30, 1 if missing == "budget" else 10):
        result = site.invoke("object_get", object_type="dataset", object_id="dataset")
    assert not result["ok"] and "private-" not in str(result)
    assert [(k, p) for k, p in site.calls if k == "getDataset"] == [("getDataset", {"datasetId": "dataset"})]
    if missing == "budget":
        assert result["code"] == "operation_budget_exhausted", result


def test_context_bound_read_flows_through_validate_update_and_wizard(wire, monkeypatch):
    site = wire
    assert site.invoke("auth_check")["ok"]
    data = _stub(site, "Dataset", False, monkeypatch)
    data.update(_secured_dataset())
    _stub(site, "WizardChart", True, monkeypatch)
    _restricted(site, data)
    site.routes["validateDataset"] = data
    assert site.invoke("dataset_validate", dataset_id="dataset", provider=True)["ok"]
    request = dict(site.calls)["validateDataset"]
    assert request["workbookId"] == "book" and "error" not in request["data"]["dataset"]["sources"][0]
    change = {"object_type": "dataset", "object_id": "dataset", "expected_revision": "saved",
              "patch": {"dataset": {"description": "Changed"}}}
    result = site.invoke("object_update", changes=[change], operation_id="edit")
    assert result["ok"] and result["results"][0]["write_verified"], result
    updated = dict(site.calls)["updateDataset"]
    assert updated["workbookId"] == "book" and "error" not in updated["data"]["dataset"]["sources"][0]
    assert updated["data"]["dataset"]["rls2"] and updated["data"]["dataset"]["revision_id"] == "version"
    site.calls.clear()
    result = site.invoke("object_create", drafts=[_draft("WizardChart")], destination={"workbook_id": "book"},
                         operation_id="chart")
    assert result["ok"] and result["results"][0]["write_verified"], result
    assert any(k == "getDataset" and p.get("workbookId") == "book" for k, p in site.calls)


@pytest.mark.parametrize("mode", ["clean", "earlier_receipt", "real_denial", "changed_config"])
def test_dataset_create_and_reconciliation_never_replay_an_acknowledged_write(wire, monkeypatch, mode):
    site = wire
    assert site.invoke("auth_check")["ok"]
    row = _stub(site, "Dataset", True, monkeypatch)

    def change(result, source):
        if mode == "real_denial":
            source["error"] = {"code": DENIED, "message": "private-message"}
        if mode == "changed_config":
            result["dataset"]["description"] = "Changed"

    validate = site.routes["validateDataset"]

    def validation(body):
        result = validate(body)
        result["dataset"]["sources"][0]["error"] = None
        return result

    site.routes["validateDataset"] = validation
    _restricted(site, row, change)
    draft = _draft("Dataset")
    with monkeypatch.context() as previous:
        if mode == "earlier_receipt":
            # The older reader used only the first, unscoped response. Keep
            # the resulting real receipt intact for the new reconciliation.
            previous.setattr("datalens_dev_mcp.dataset.observed.access_recheck", lambda *_: None)
        result = site.invoke("object_create", drafts=[draft], destination={"workbook_id": "book"}, operation_id="new")
    assert result["ok"] is (mode == "clean"), result
    if mode == "earlier_receipt":
        item = result["results"][0]
        assert item["code"] == "readback_mismatch" and item["write_returned"]
        assert [row["path"] for row in item["readback_diff"]] == ["/dataset/sources/0/error"]
    site.calls.clear()
    resolved = site.invoke("operation_reconcile", operation_id="new")
    item = resolved["results"][0]
    assert not resolved["write_replayed"] and item["write_returned"] and item["effect_outcome"] == "applied"
    assert not any(k.startswith(("create", "update")) for k, _ in site.calls)
    if mode == "earlier_receipt":
        assert [k for k, _ in site.calls] == ["getDataset", "getDataset"]
        assert item["code"] == "reconciled_applied" and not item["readback_diff"]
        previous = OperationStore().get("new")["results"][0]["history"][-1]
        assert previous["readback_diff"][0]["path"] == "/dataset/sources/0/error"
    if mode in {"clean", "earlier_receipt"}:
        assert resolved["ok"] and item["write_verified"]
    else:
        assert not resolved["ok"] and not item.get("write_verified") and "private-message" not in str(resolved)


def test_refresh_during_recheck_does_not_resolve_a_new_branch(wire):
    from io import BytesIO
    from urllib.error import HTTPError

    state = _secured_dataset()
    _restricted(wire, state)
    read = wire.routes["getDataset"]
    requests = []

    def fetch(body):
        requests.append(body)
        if len(requests) == 2:
            raise HTTPError("https://example.invalid", 401, "expired", {}, BytesIO(b"{}"))
        return read(body)

    wire.routes["getDataset"] = fetch
    result = wire.invoke("object_get", object_type="dataset", object_id="dataset")
    assert result["ok"] and result["object"] == state and len(wire.tokens) == 2
    exact = {"datasetId": "dataset", "rev_id": "saved", "workbookId": "book"}
    assert requests == [{"datasetId": "dataset"}, exact, exact]


def test_an_error_on_one_source_never_authorizes_substituting_another(enterprise_26_10):
    site = enterprise_26_10
    state = _secured_dataset()
    sources = state["dataset"]["sources"]
    sources.append(dict(sources[0], id="another", connection_id="different"))
    _restricted(site, state)
    result = site.invoke("object_get", object_type="dataset", object_id="dataset")
    assert result["ok"] and result["object"] == state

    def drift(row, _):
        row["dataset"]["sources"][1]["connection_id"] = "connection"

    _restricted(site, state, drift)
    result = site.invoke("object_get", object_type="dataset", object_id="dataset")
    assert not result["ok"] and result["code"] == "identity_mismatch" and "private-" not in str(result)


def test_unrelated_source_error_does_not_trigger_a_scoped_retry(enterprise_26_10):
    site = enterprise_26_10
    state = _secured_dataset()
    state["dataset"]["sources"][0].update(valid=False, error={"code": "ERR.DS_API.DB.SYNTAX"})
    site.routes["getDataset"] = state
    result = site.invoke("object_get", object_type="dataset", object_id="dataset")
    assert result["object"] == state and site.calls == [("getDataset", {"datasetId": "dataset"})]


def test_published_revision_cannot_redirect_the_follow_up_to_another_workbook(enterprise_26_10):
    site = enterprise_26_10
    _restricted(site, _secured_dataset())
    read = site.routes["getDataset"]

    def switch_parent(body):
        result = read(body)
        if body.get("rev_id"):
            result["workbook_id"] = "different"
        return result

    site.routes["getDataset"] = switch_parent
    result = site.invoke("object_get", object_type="dataset", object_id="dataset", branch="published")
    assert not result["ok"] and result["code"] == "identity_mismatch"
    assert [p for _, p in site.calls] == [{"datasetId": "dataset"}, {"datasetId": "dataset", "rev_id": "published"}]
    site.calls.clear()
    _restricted(site, dict(_secured_dataset(), workbook_id="different"))
    assert site.invoke("object_get", object_type="dataset", object_id="dataset")["ok"]
    assert site.calls[-1][1]["workbookId"] == "different"


@pytest.fixture()
def resolved_create(wire, monkeypatch):
    """Exercise both the initial write and the old reader's first reconciliation."""
    site = wire
    row = _stub(site, "Dataset", True, monkeypatch)
    validate = site.routes["validateDataset"]

    def validation(body):
        result = validate(body)
        result["dataset"]["sources"][0]["error"] = None
        return result

    site.routes["validateDataset"] = validation
    _restricted(site, row)
    with monkeypatch.context() as previous:
        previous.setattr("datalens_dev_mcp.dataset.observed.access_recheck", lambda *_: None)
        initial = site.invoke("object_create", drafts=[_draft("Dataset")], destination={"workbook_id": "book"},
                              operation_id="created")
        assert initial["status"] == "uncertain"
        prior = site.invoke("operation_reconcile", operation_id="created")
    assert prior["status"] == "resolved" and prior["results"][0]["continuation_requires_fresh_cas"]
    assert [k for k, _ in site.calls].count("createDataset") == 1
    site.calls.clear()
    return site, row, OperationStore().get("created")


def test_reverify_resolved_dataset_retains_evidence_and_releases_only_the_exact_hold(resolved_create):
    from test_containers import apply, book, structure

    site, _, receipt = resolved_create
    _, books, entries = structure(site)
    books["book"] = book(site, "book", "a")
    entries["book"] = [dict(site.sample("getWorkbookEntries")["entries"][0], entryId="dataset", workbookId="book",
                            scope="dataset", isLocked=False, hidden=False)]
    delete = {"action": "delete_workbooks", "workbook_ids": ["book"],
              "preserve": [{"object_type": "workbook", "object_id": "keep"}]}
    plan = site.invoke("container_preview", **delete)
    assert plan["ok"] and {x["object_id"] for x in plan["confirmed_delete"]} == {"book", "dataset"}, plan
    held = apply(site, plan, operation_id="held")
    assert not held["ok"] and "deleteWorkbooks" not in dict(site.calls) and "created" in str(held), held
    site.calls.clear()

    result = site.invoke("operation_reconcile", operation_id="created")
    item = result["results"][0]
    assert result["status"] == "completed" and result["ok"] and not result["write_replayed"], result
    assert result.get("task_complete") is not False
    assert item["code"] == "reconciled_applied" and item["write_verified"] and not item["readback_diff"]
    assert not item.get("continuation_requires_fresh_cas") and "private-" not in str(result)
    assert site.calls == [("getDataset", {"datasetId": "dataset"}),
                          ("getDataset", {"datasetId": "dataset", "rev_id": "next", "workbookId": "book"})]
    previous = receipt["results"][0]
    assert OperationStore().get("created")["results"][0]["history"] == previous.pop("history") + [previous]
    site.calls.clear()
    assert site.invoke("operation_reconcile", operation_id="created")["ok"] and not site.calls

    plan = site.invoke("container_preview", **delete)
    assert not apply(site, plan, confirmed_delete=[])["ok"] and "deleteWorkbooks" not in dict(site.calls)
    removed = apply(site, plan, operation_id="reviewed")
    assert removed["ok"] and removed["readback_verified"] and "book" not in books and "keep" in books, removed
    assert [k for k, _ in site.calls if not k.startswith("get")] == ["deleteWorkbooks"]


@pytest.mark.parametrize("change", [
    "other_account", "legacy", "pruned", "incomplete", "lost_ack", "wrong_result", "other_difference",
    "revision", "workbook", "new_field", "changed_source", "changed_policy", "still_denied", "budget",
])
def test_unsuitable_history_or_changed_dataset_keeps_the_original_cas_requirement(resolved_create, change):
    site, row, receipt = resolved_create
    item = receipt["results"][0]
    if change == "other_account":
        receipt["provider_scope"] = "other"
    elif change == "legacy":
        receipt.pop("semantic_contract")
    elif change == "pruned":
        receipt["detail_pruned"] = True
    elif change == "incomplete":
        del item["desired"]["dataset"]["result_schema"]
    elif change == "lost_ack":
        item["write_returned"] = False
    elif change == "wrong_result":
        item["returned_revision"] = "unrelated"
    elif change == "other_difference":
        item["readback_diff"].append({"path": "/dataset/description"})
    elif change == "revision":
        row.update(revId="newer", savedId="newer")
    elif change == "workbook":
        row["workbook_id"] = "another"
    elif change == "new_field":
        row["dataset"]["result_schema"][0]["description"] = "unexpected"
    elif change == "changed_source":
        row["dataset"]["sources"][0]["connection_id"] = "another"
    elif change == "changed_policy":
        row["dataset"]["rls2"] = _secured_dataset()["dataset"]["rls2"]
    elif change == "still_denied":
        _restricted(site, row, lambda _, s: s.update(error={"code": DENIED}))
    original = OperationStore().put(receipt)
    with operation_budget(30, 1 if change == "budget" else 10):
        result = site.invoke("operation_reconcile", operation_id="created")
    assert not result["ok"]
    if change == "other_account":
        assert result["code"] == "scope_mismatch"
    else:
        assert result["status"] == "resolved" and result["results"][0]["continuation_requires_fresh_cas"]
    assert "private-" not in str(result)
    if change == "still_denied":
        assert result["results"][0]["reconciliation_error"]["code"] == "permission_denied"
        assert result["results"][0]["readback_diff"][0]["observed"] == {"code": DENIED}
    assert OperationStore().get("created") == original
    assert all(k == "getDataset" for k, _ in site.calls)
    if change in {"revision", "workbook", "budget"}:
        assert site.calls == [("getDataset", {"datasetId": "dataset"})]
    elif change in {"new_field", "changed_source", "changed_policy", "still_denied"}:
        assert len(site.calls) == 2
    else:
        assert not site.calls
