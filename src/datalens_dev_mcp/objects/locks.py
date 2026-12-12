"""Object locks are process-local capabilities. The provider lock token never leaves this module."""

from __future__ import annotations

import time
from uuid import uuid4

from datalens_dev_mcp.api.errors import DataLensSafetyError, InputContractError, UncertainWriteError
from datalens_dev_mcp.operation_store import OperationStore


def entry_lock(
    runtime,
    action: str,
    entry_id: str,
    duration_ms: int | None = None,
    handle: str | None = None,
    operation_id: str | None = None,
) -> dict:
    active = runtime.entry_locks
    started = time.monotonic()
    for key in list(active):
        if active[key]["deadline"] <= started:
            active.pop(key)
    if action not in {"acquire", "extend", "release"}:
        raise InputContractError("Unknown lock action")
    scope = runtime.config.scope_id()
    owned = active.get(handle)
    if action != "acquire" and (not owned or owned["entry_id"] != entry_id or owned["scope"] != scope):
        raise DataLensSafetyError("Missing, expired or foreign lock. Re-read the current entry and revision")
    if action == "acquire" and any(
        row["entry_id"] == entry_id and (not operation_id or row["operation_id"] != operation_id)
        for row in active.values()
    ):
        raise DataLensSafetyError("Already locked here. Extend the existing handle")
    intent = {"action": action, "entry_id": entry_id, "duration": duration_ms, "handle": handle}
    store = OperationStore()
    with store.domain_claim(scope, operation_id, "entry_lock", intent, targets=("entry-lock:" + entry_id,)) as (
        record,
        previous,
    ):
        if previous:
            if previous.get("handle") and previous["handle"] not in active:
                raise DataLensSafetyError("A historical lock receipt is not proof of current ownership")
            return previous
        if action == "acquire":
            row = runtime.api.write("createEntryLock", {"entryId": entry_id, "data": {"duration": duration_ms}})
            handle = uuid4().hex
        elif action == "extend":
            row = runtime.api.write(
                "extendEntryLock", {"entryId": entry_id, "data": {"duration": duration_ms, "lockToken": owned["token"]}}
            )
        else:
            row = runtime.api.write("deleteEntryLock", {"entryId": entry_id, "params": {"lockToken": owned["token"]}})
        if (
            not row["lockToken"]
            or action != "acquire"
            and (row["entryId"] != entry_id or owned.get("lock_id") and row["lockId"] != owned["lock_id"])
        ):
            active.pop(handle, None)
            raise UncertainWriteError("Lock ownership could not be verified")
        result = {"entry_id": entry_id, "released": action == "release"}
        if action == "release":
            active.pop(handle, None)
        else:
            active[handle] = {
                "entry_id": entry_id,
                "scope": scope,
                "token": row["lockToken"],
                "lock_id": row.get("lockId"),
                "deadline": started + duration_ms / 1000,
                "operation_id": record["operation_id"],
            }
            result.update(handle=handle, duration_ms=duration_ms)
        if row.get("lockId"):
            result.update(lock_id=row["lockId"], expiry_date=row["expiryDate"])
        return store.finish_domain(record, result)
