"""Overlapping batches must respect unfinished items even when the new envelope differs."""
from copy import deepcopy

import pytest
from test_l06_object_lifecycle import FakeBackend, FakeReader, rb, service

from datalens_dev_mcp.api.errors import DataLensApiError, DataLensSafetyError, UncertainWriteError


def _chart(name):
    return {"client_ref": name, "object_type": "editor_chart", "name": name, "snapshot": {"name": name}}


@pytest.mark.parametrize("phase", ["admission", "unknown", "legacy"])
def test_create_cannot_replay_an_item_in_a_new_envelope(tmp_path, phase):
    one, two = _chart("one"), _chart("two")
    destination = {"workbook_id": "book"}
    backend = FakeBackend([{"object_id": "one"}, UncertainWriteError("lost response"), {"object_id": "two"}])
    reader = FakeReader({("editor_chart", name, "saved"): [rb("editor_chart", name, "r1", {"name": name})]
                         for name in ("one", "two")})
    writer = service(tmp_path, reader, backend)
    writer.provider_scope = "scope"
    if phase == "admission":
        writer._record("create", {"drafts": [one, two], "destination": destination}, "original")
        backend.outcomes = [{"object_id": "two"}]
    else:
        result = writer.create_objects([one, two], destination, operation_id="original")
        assert [row["status"] for row in result["results"]] == ["completed", "uncertain"]
        assert writer.reconcile("original")["write_replayed"] is False
        if phase == "legacy":
            record = writer.store.get("original")
            record.pop("create_targets", None)
            writer.store.put(record)
    count = len(backend.calls)
    retry = {**two, "client_ref": "moved"}
    with pytest.raises(DataLensSafetyError, match="original"):
        writer.create_objects([retry], destination, operation_id="another")
    assert len(backend.calls) == count and writer.store.get("another") is None
    assert writer.create_objects([retry], {"workbook_id": "other"}, operation_id="independent")["ok"]
    assert len(backend.calls) == count + 1
    writer.provider_scope = "another-scope"
    backend.outcomes.append({"object_id": "two"})
    assert writer.create_objects([retry], destination, operation_id="different-scope")["ok"]


def test_acknowledged_dataset_is_not_recreated_while_retrying_rejected_sibling(tmp_path):
    destination = {"workbook_id": "book"}
    dataset = {"object_type": "dataset", "client_ref": "dataset", "name": "Data", "snapshot": {"name": "Data"}}
    drafts = [dataset, _chart("chart")]
    reader = FakeReader({
        ("dataset", "data", "saved"): [rb("dataset", "data", "r1", {"name": "Changed", "workbook_id": "book"})],
        ("editor_chart", "chart", "saved"): [rb("editor_chart", "chart", "r2", {"name": "chart"})],
    })
    backend = FakeBackend([{"object_id": "data"}, DataLensApiError("rejected", http_status=400, response_received=True),
                           {"object_id": "chart"}])
    writer = service(tmp_path, reader, backend)
    writer.provider_scope = "scope"
    first = writer.create_objects(drafts, destination, operation_id="batch")
    assert [row["status"] for row in first["results"]] == ["uncertain", "failed"]
    second = writer.reconcile("batch")
    assert [row["status"] for row in second["results"]] == ["resolved", "failed"]
    before = deepcopy(second["results"][0])
    final = writer.create_objects(drafts, destination, operation_id="batch")
    assert [row["status"] for row in final["results"]] == ["resolved", "completed"]
    assert final["results"][0] == before and not final["ok"]
    assert [payload["draft"]["client_ref"] for _, payload in backend.calls] == ["dataset", "chart", "chart"]


@pytest.mark.parametrize("effect", ["update", "publish"])
def test_reserved_sibling_stays_protected_between_dispatched_items(tmp_path, effect):
    from datalens_dev_mcp.operation_store import OperationStore

    store = OperationStore(tmp_path)
    store.put({"operation_id": "batch", "status": "uncertain", "effect": effect, "provider_scope": "scope",
               "write_targets": ["first", "second"], "results": [
                   {"target": {"object_id": "first"}, "status": "uncertain"}, {"status": "pending"}]})
    with pytest.raises(DataLensSafetyError, match="batch"):
        store.claim({"operation_id": "separate", "effect": effect, "request_digest": "changed", "status": "pending",
                     "write_targets": ["second"], "provider_scope": "scope"})


def test_retention_does_not_parse_unchanged_history_per_save_or_hide_new_claims(tmp_path, monkeypatch):
    import os
    from pathlib import Path

    from datalens_dev_mcp.operation_store import OperationStore

    store = OperationStore(tmp_path)
    for index in range(8):
        store.put({"operation_id": f"previous-{index}", "status": "completed", "results": []})
    active = store.put({"operation_id": "current", "status": "pending", "results": []})
    calls = []
    original = Path.read_text

    def track(path, *args, **kwargs):
        if path.parent == tmp_path and path.name.startswith("previous-"):
            calls.append(path.name)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", track)
    for i in range(4):
        active["step"] = i
        OperationStore(tmp_path).put(active)
    assert not calls
    # A different writer can replace a receipt at the same path. Even matching
    # timestamps and a warm retention hint may never authorize another effect.
    path = tmp_path / "previous-1.json"
    stamp = path.stat().st_mtime_ns
    change = store.get("previous-1")
    change.update(status="uncertain", effect="update", request_digest="digest",
                  results=[{"status": "uncertain", "target": {"object_id": "blocked"}}])
    OperationStore(tmp_path).put(change)
    os.utime(path, ns=(stamp, stamp))
    with pytest.raises(DataLensSafetyError, match="previous-1"):
        store.claim({"operation_id": "other", "effect": "update", "request_digest": "other",
                     "write_targets": ["blocked"], "status": "pending"})
    OperationStore(tmp_path, max_records=1).put(active)
    assert "detail_pruned" not in store.get("previous-1")
    assert store.get("previous-2")["detail_pruned"] is True


@pytest.mark.parametrize("effect", ["create", "update", "publish"])
def test_resume_reserves_a_previously_rejected_item_before_preflight(tmp_path, effect):
    from datalens_dev_mcp.operation_store import OperationStore

    store = OperationStore(tmp_path)
    claim = {"operation_id": "original", "status": "pending", "effect": effect, "provider_scope": "scope",
             "sender_contract": "leased_v1", "request_digest": "digest", "results": []}
    if effect == "create":
        claim["create_targets"] = ["first", "second"]
    else:
        claim["write_targets"] = ["first", "second"]
    # A compacted or older receipt may have no reservation list. Restore the
    # targets only after matching the original digest and account.
    for retained in (True, False):
        prior = dict(claim, status="partial", results=[
            {"status": "completed", "target": {"object_id": "first"}},
            {"status": "failed", "target": {"object_id": "second"}, "effect_outcome": "not_applied"}])
        if not retained:
            prior.pop("create_targets", None)
            prior.pop("write_targets", None)
        prior["store_version"] = (store.get("original") or {}).get("store_version", 0)
        store.put(prior)
        with store.mutation_lease("original") as owned:
            assert owned and store.claim(claim)[0]
            with pytest.raises(DataLensSafetyError, match="original"):
                store.claim(dict(claim, operation_id="other", request_digest="different"))
