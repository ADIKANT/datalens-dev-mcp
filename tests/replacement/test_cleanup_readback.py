import pytest
from test_l08_maintenance import Deleter, Reader

from datalens_dev_mcp.api.errors import DataLensApiError
from datalens_dev_mcp.objects.cleanup import CleanupService
from datalens_dev_mcp.operation_store import compact_operation


@pytest.mark.parametrize("phase, delay", [
    ("object", None), ("object", 15), ("relations", None), ("relations", 15), ("local", 2),
])
def test_rate_limit_stops_discovery_and_keeps_unread_scope(phase, delay):
    reader = Reader()
    seen = []
    real_get = reader.object_get

    def get(kind, identity, **params):
        seen.append(("object", identity))
        if phase == "object":
            raise DataLensApiError("slow down", http_status=429, retry_after_sec=delay, response_received=True)
        return real_get(kind, identity, **params)

    def relations(identity, **_):
        seen.append(("relations", identity))
        if phase == "local":
            return {"complete": False, "code": "rate_limited", "stage": "local_rate_limit",
                    "response_received": False, "dispatch_state": "not_dispatched", "retry_after_sec": delay}
        return {"complete": False, "http_status": 429, "retry_after_sec": delay, "response_received": True}

    reader.object_get, reader.object_relations = get, relations
    preview = CleanupService(reader=reader, deleter=Deleter()).preview(
        [{"object_type": "dataset", "object_id": "shared"}],
        preserve_roots=[{"object_type": "dashboard", "object_id": "dash"}],
    )
    assert seen == [("object", "dash")] + ([] if phase == "object" else [("relations", "dash")])
    assert not preview["complete"] and preview["code"] == "rate_limited" and not preview["delete"]
    issue, = preview["issues"]
    if phase == "local":
        assert "http_status" not in issue and not issue.get("provider_code")
        assert issue["stage"] == "local_rate_limit" and issue["response_received"] is False
    else:
        assert issue["http_status"] == 429 and issue["response_received"] is True
    assert preview.get("retry_after_sec") == delay
    assert ("retry_after_sec" in preview) == (delay is not None)
    assert preview["progress"]["remaining_read_count"] == (5 if phase == "object" else 4)


def test_rate_limited_recheck_keeps_preflight_result_and_delay_without_deletion():
    reader, deleter = Reader(), Deleter()
    service = CleanupService(reader=reader, deleter=deleter)
    preview = service.preview([{"object_type": "dataset", "object_id": "shared"}], preserve_roots=[])
    reader.object_relations = lambda *_a, **_k: {
        "complete": False, "http_status": 429, "response_received": True, "retry_after_sec": 12,
    }
    receipt = service.apply(preview, confirmed_delete=preview["delete"])
    for result in (receipt, compact_operation(receipt)):
        assert result["status"] == "preview_changed" and not result["new_delete_dispatched"]
        assert result["code"] == "rate_limited" and result["retry_after_sec"] == 12
        assert result["results"][0]["dispatch_state"] == "not_dispatched"
    assert not deleter.calls


def test_preserved_dependency_reached_through_non_candidate_is_kept():
    reader = Reader()
    reader.relations = {
        "dash": [{"id": "middle", "type": "wizard_chart"}],
        "middle": [{"id": "shared", "type": "dataset"}],
        "shared": [],
    }
    # The old fixture ignored direction and returned an empty outbound list
    # as inbound evidence. Exercise the actual complete consumer contract.
    reader.object_relations = lambda identity, direction="to": {
        "complete": True,
        "relations": (reader.relations.get(identity, []) if direction == "from" else
                      [{"id": consumer} for consumer, dependencies in reader.relations.items()
                       if any(item["id"] == identity for item in dependencies)]),
    }
    result = CleanupService(reader=reader, deleter=Deleter()).preview(
        [{"object_type": "dataset", "object_id": "shared"}],
        preserve_roots=[{"object_type": "dashboard", "object_id": "dash"}],
    )
    assert not result["complete"]
    assert result["code"] == "dependency_conflict"
    assert {item["object_id"] for item in result["progress"]["completed_reads"]} == {"dash", "shared"}


def test_incomplete_dependency_preview_cannot_be_applied():
    reader, deleter = Reader(), Deleter()
    reader.object_relations = lambda _: {"complete": False, "relations": []}
    service = CleanupService(reader=reader, deleter=deleter)
    preview = service.preview(
        [{"object_type": "dataset", "object_id": "shared"}],
        preserve_roots=[{"object_type": "dashboard", "object_id": "dash"}],
    )
    with pytest.raises(ValueError, match="complete dependency preview"):
        service.apply(preview, confirmed_delete=preview["delete"])
    assert deleter.calls == []


def test_successful_delete_response_is_not_proof_of_absence():
    service = CleanupService(reader=Reader(), deleter=Deleter())
    preview = service.preview([{"object_type": "dataset", "object_id": "shared"}], preserve_roots=[])
    result = service.apply(preview, confirmed_delete=preview["delete"])
    assert not result["ok"]
    assert result["results"][0]["status"] == "uncertain"


@pytest.fixture(autouse=True)
def isolated_cleanup_receipts(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
