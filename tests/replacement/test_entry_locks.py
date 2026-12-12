import json
import time

import pytest

from datalens_dev_mcp.api.errors import DataLensApiError
from datalens_dev_mcp.operation_store import OperationStore


@pytest.mark.parametrize(
    "edition,installation", [("yacloud", "3"), ("enterprise", "3"), ("yacloud", "2")], indirect=["installation"]
)
def test_own_lock_only_and_no_plaintext_receipt(installation, edition):
    site = installation(edition)
    secret = "synthetic-ownership-material"
    reply = {
        "entryId": "e",
        "expiryDate": "2099-01-01T00:00:00Z",
        "lockId": "lock",
        "lockToken": secret,
        "login": "owner",
    }
    site.routes.update(createEntryLock={"lockToken": secret}, extendEntryLock=reply, deleteEntryLock=reply)
    create = {"action": "acquire", "entry_id": "e", "duration_ms": 30000, "operation_id": "lock1"}
    assert not site.invoke("entry_lock", **create, force=True)["ok"]
    acquired = site.invoke("entry_lock", **create)
    assert acquired["ok"], acquired
    assert site.invoke("entry_lock", **create)["handle"] == acquired["handle"]
    assert len(site.calls) == 1
    lock = {"handle": acquired["handle"], "entry_id": "e"}
    assert not site.invoke("entry_lock", action="release", **{**lock, "entry_id": "other"})["ok"]
    extended = site.invoke("entry_lock", action="extend", duration_ms=60000, operation_id="lock2", **lock)
    assert extended["lock_id"] == "lock"
    released = site.invoke("entry_lock", action="release", operation_id="lock3", **lock)
    assert released["ok"] and released["released"]
    assert not site.invoke("entry_lock", action="release", **lock)["ok"]
    assert site.calls == [
        ("createEntryLock", {"entryId": "e", "data": {"duration": 30000}}),
        ("extendEntryLock", {"entryId": "e", "data": {"duration": 60000, "lockToken": secret}}),
        ("deleteEntryLock", {"entryId": "e", "params": {"lockToken": secret}}),
    ]
    assert secret not in json.dumps([acquired, extended, released])
    for file in OperationStore().root.glob("*.json"):
        assert secret not in file.read_text() and "lockToken" not in file.read_text()


def test_lock_expiry_and_other_installation_are_not_ownership(installation, monkeypatch):
    site = installation()
    site.routes["createEntryLock"] = {"lockToken": "private"}
    acquired = site.invoke("entry_lock", action="acquire", entry_id="e", duration_ms=50, operation_id="owned")
    assert acquired["ok"]
    future = time.monotonic() + 100
    monkeypatch.setattr(time, "monotonic", lambda: future)
    args = {"entry_id": "e", "action": "release", "handle": acquired["handle"]}
    assert not site.invoke("entry_lock", **args)["ok"]
    assert len(site.calls) == 1
    other = installation("enterprise")
    assert other.invoke("operation_get", operation_id="owned")["code"] == "scope_mismatch"
    assert not other.invoke("entry_lock", **args)["ok"] and not other.calls


def test_ambiguous_response_cannot_be_replayed_under_another_id(installation):
    site = installation()
    site.routes["createEntryLock"] = TimeoutError("lost response")
    args = {"action": "acquire", "entry_id": "a", "duration_ms": 15000}
    result = site.invoke("entry_lock", operation_id="lost", **args)
    assert not result["ok"] and result["code"] == "write_outcome_unknown", result
    assert site.invoke("operation_get", operation_id="lost")["status"] == "uncertain"
    assert not site.invoke("entry_lock", operation_id="lost", **args)["ok"]
    assert not site.invoke("entry_lock", operation_id="new-id", **args)["ok"]
    assert len(site.calls) == 1


def test_contested_lock_never_forces_or_retries(installation):
    site = installation()
    site.routes["createEntryLock"] = DataLensApiError("busy", http_status=423, response_received=True)
    result = site.invoke("entry_lock", action="acquire", entry_id="a", duration_ms=15000)
    assert result["code"] == "object_locked", result
    assert len(site.calls) == 1 and "force" not in site.calls[0][1]["data"]
