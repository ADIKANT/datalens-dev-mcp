from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import time
from contextlib import contextmanager
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from typing import Any

from datalens_dev_mcp.api.errors import (
    ERROR_DIAGNOSTIC_FIELDS,
    REFERENCED_ENTRY_DENIED,
    DataLensApiError,
    DataLensSafetyError,
    InputContractError,
    UncertainWriteError,
)
from datalens_dev_mcp.api.private import private_temp

_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


@contextmanager
def _file_lock(path: Path, *, blocking: bool):
    """Closing the stable lock file releases ownership even after a receipt was replaced."""
    with path.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt

            stream.seek(0)
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                if blocking or exc.errno != errno.EACCES:
                    raise
                yield False
                return
        else:
            try:
                import fcntl
            except ImportError as exc:
                raise DataLensSafetyError("Durable receipts require OS file locking") from exc

            try:
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
            except BlockingIOError:
                if blocking:
                    raise
                yield False
                return
        yield True


def _replace_receipt(temporary: Path, target: Path) -> None:
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        move = ctypes.WinDLL("kernel32", use_last_error=True).MoveFileExW
        move.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD)
        move.restype = wintypes.BOOL
        # The temporary file lives beside the receipt. Never allow a copy across volumes.
        replace_existing, write_through = 0x01, 0x08
        if not move(str(temporary), str(target), replace_existing | write_through):
            raise ctypes.WinError(ctypes.get_last_error())
        return
    temporary.replace(target)
    directory = os.open(target.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def default_operation_root() -> Path:
    state_home = os.environ.get("XDG_STATE_HOME")
    root = Path(state_home).expanduser() if state_home else Path.home() / ".local" / "state"
    return root / "datalens-dev-mcp" / "operations"


def _can_compact(value: Any) -> bool:
    return (isinstance(value, dict) and not value.get("detail_pruned")
            and value.get("status") in {"completed", "completed_with_absent", "failed"}
            and not any(isinstance(row, dict) and row.get("status") in {"uncertain", "pending"}
                        for row in value.get("results") or ()))


@lru_cache(maxsize=4096)
def _retained_detail(path: Path, stamp: tuple[int, ...]) -> bool:
    """Cache a retention hint only. Never cache the record or use a hint to admit a write."""
    return _can_compact(json.loads(path.read_text(encoding="utf-8")))


class OperationStore:
    """Small durable records for modifying API calls, not a task journal."""

    def __init__(
        self,
        root: Path | str | None = None,
        *,
        max_records: int = 200,
        max_bytes: int = 16 * 1024 * 1024,
        max_age_seconds: int = 30 * 24 * 60 * 60,
    ) -> None:
        self.root = Path(root) if root is not None else default_operation_root()
        self.max_records = max_records
        self.max_bytes = max_bytes
        self.max_age_seconds = max_age_seconds

    def get(self, operation_id: str) -> dict[str, Any] | None:
        path = self._path(operation_id)
        if not path.exists():
            return None
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise TypeError(f"invalid operation record: {operation_id}")
        return value

    def scoped(self, operation_id: str, scope: str, *, effect: str | None = None) -> dict:
        """Bind long-running provider identifiers and reusable receipts to the original profile."""
        from datalens_dev_mcp.api.discovery import unavailable

        record = self.get(operation_id)
        if not record:
            raise InputContractError("No operation with this local operation_id")
        if record.get("provider_scope") != scope:
            raise unavailable("scope_mismatch", "Continue with the original installation and account")
        if effect and record.get("effect") != effect:
            raise InputContractError("Operation kind mismatch")
        return record

    @staticmethod
    def intent_digest(intent: dict) -> str:
        try:
            encoded = json.dumps(intent, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
        except (ValueError, TypeError) as exc:
            raise InputContractError("Operation inputs must contain finite JSON values") from exc
        return hashlib.sha256(encoded).hexdigest()

    @staticmethod
    def create_target(draft: dict, destination: dict) -> str | None:
        """A new batch or client reference cannot identify a different workbook entry."""
        from datalens_dev_mcp.objects.relations import canonical_object_type

        name = draft.get("name")
        if not name:
            contract = draft.get("visual_contract") or draft.get("config")
            descriptor = contract.get("object_name") if isinstance(contract, dict) else None
            name = descriptor.get("value") if isinstance(descriptor, dict) else None
        kind = draft.get("object_type")
        if not isinstance(name, str) or not name or not isinstance(kind, str):
            return None
        try:
            kind = canonical_object_type(kind)
        except InputContractError:
            # Invalid drafts receive per-item errors from the normal preflight.
            return None
        location = {key: str(destination[key]) for key in ("workbook_id", "collection_id", "path")
                    if destination.get(key)}
        return OperationStore.intent_digest({"kind": kind, "name": name, "location": location})

    @staticmethod
    def _create_targets(record: dict, *, reserving: bool) -> set[str]:
        if record.get("effect") != "create":
            return set()
        items = record.get("results") or []
        claims = record.get("create_targets") or []
        targets = set()
        for index in range(max(len(items), len(claims))):
            item = items[index] if index < len(items) else {}
            status = item.get("status", "pending")
            if status in {"completed", "resolved"} or (not reserving and status not in {"pending", "uncertain"}):
                continue
            # Before per-item claims, an interrupted create retained its resolved
            # intent just before dispatch. Use that evidence without replaying it.
            intent = item.get("intent") or {}
            key = claims[index] if index < len(claims) else None
            key = key or OperationStore.create_target(intent, intent.get("destination") or {})
            if key:
                targets.add(key)
        return targets

    def prior_domain_result(self, scope: str, operation_id: str | None, effect: str, intent: dict) -> dict | None:
        """A completed edit may have advanced the revision checked by its own preview."""
        if not operation_id or not self.get(operation_id):
            return None
        record = self.scoped(operation_id, scope, effect=effect)
        if record.get("semantic_contract") != "domain_v1" or record.get("request_digest") != self.intent_digest(intent):
            raise InputContractError("operation_id is already bound to a different request")
        return self.domain_result(record, reused=True)

    @contextmanager
    def domain_claim(self, scope: str, operation_id: str | None, effect: str, intent: dict, *,
                     targets: tuple[str, ...] = ()):
        """Use the same write lease, durable intent and unknown outcome fence for typed domain changes.

        Enter after read-only checks, immediately before the provider call. Store only a digest of
        the intent. In particular no SQL, secrets, raw provider responses or signed URLs belong here.
        """
        from uuid import uuid4

        from datalens_dev_mcp.api.errors import error_response

        key = operation_id or str(uuid4())
        digest = self.intent_digest(intent)
        with self.mutation_lease(key) as owned:
            if not owned:
                raise DataLensSafetyError("This operation is already being sent. Read dl_operation_get")
            if self.get(key):
                self.scoped(key, scope, effect=effect)
            admitted, record = self.claim({"ok": False, "status": "pending", "operation_id": key, "effect": effect,
                                           "request_digest": digest, "provider_scope": scope, "write_targets": list(targets),
                                           "semantic_contract": "domain_v1", "results": [],
                                           "next_action": "Inspect the original receipt before any new attempt."})
            if not admitted:
                yield record, self.domain_result(record, reused=True)
                return
            try:
                yield record, None
            except Exception as exc:
                if record.get("status") == "pending":
                    failure = error_response(exc, effect_possible=True)
                    uncertain = failure.get("code") == "write_outcome_unknown"
                    record.update(ok=False, status="uncertain" if uncertain else "rejected",
                                  code=failure["code"], effect_outcome="unknown" if uncertain else "not_applied",
                                  next_action=failure["next_action"])
                    self.put(record)
                    if uncertain:
                        unknown = UncertainWriteError(
                            f"Outcome unknown for operation_id {key}. Do not repeat the write.",
                            method=getattr(exc, "method", ""), stage=getattr(exc, "stage", "transport"),
                            response_received=getattr(exc, "response_received", False),
                        )
                        unknown.operation_id = key
                        raise unknown from exc
                if isinstance(exc, DataLensApiError):
                    exc.operation_id = key
                raise

    @staticmethod
    def domain_result(record: dict, *, reused: bool = False) -> dict:
        return {**deepcopy(record.get("progress", {})),
                **{field: record[field] for field in ("ok", "operation_id", "effect", "status", "code",
                                                        "next_action", "readback_verified", "effect_outcome")
                   if field in record}, "write_replayed": False, "reused_receipt": reused}

    def finish_domain(self, record: dict, progress: dict, *, status: str = "completed",
                      verified: bool = False, next_action: str | None = None, effect_outcome: str = "applied") -> dict:
        """Persist selected safe metadata, including provider process IDs before subsequent reads."""
        record.update(ok=status in {"completed", "running", "accepted"}, status=status, progress=progress,
                      readback_verified=verified, effect_outcome=effect_outcome)
        if next_action:
            record["next_action"] = next_action
        else:
            record.pop("next_action", None)
        try:
            self.put(record)
        except (OSError, UncertainWriteError, ValueError, TypeError) as exc:
            raise UncertainWriteError("Could not persist the accepted effect. Inspect operation_id "
                                      + record["operation_id"] + " before continuing.") from exc
        return self.domain_result(record)

    @contextmanager
    def mutation_lease(self, operation_id: str):
        """Hold sender ownership until return or process exit, without a timeout guess."""
        self._path(operation_id)  # Validate before creating an ownership file.
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        name = hashlib.sha256(operation_id.encode()).hexdigest()
        with _file_lock(self.root / f".sender-{name}.lock", blocking=False) as acquired:
            yield acquired

    @contextmanager
    def cleanup_lock(self, scope: str):
        """A nonblocking process lease, separate from short receipt transactions."""
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        name = hashlib.sha256(scope.encode()).hexdigest()
        with _file_lock(self.root / f".cleanup-{name}.lock", blocking=False) as acquired:
            if not acquired:
                raise DataLensSafetyError("Another cleanup owns this provider scope; no new dispatch admitted")
            yield

    @contextmanager
    def _locked(self):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Short filesystem transactions only: never held across provider calls.
        with _file_lock(self.root / ".store.lock", blocking=True):
            yield

    def claim(self, record: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
        with self._locked():
            existing = self.get(record["operation_id"])
            if existing is not None:
                if (existing.get("provider_scope") and record.get("provider_scope")
                        and existing["provider_scope"] != record["provider_scope"]):
                    raise InputContractError("operation_id belongs to a different provider scope")
                if any(existing.get(key) != record.get(key) for key in ("effect", "request_digest")):
                    raise InputContractError("operation_id is already bound to a different request")
                # A typed single-effect call is never a resumable batch. Failed provider
                # operations can have partial effects and need a separate, fresh review.
                if existing.get("semantic_contract") == "domain_v1":
                    return False, existing
                if existing.get("effect") == "cleanup":
                    if cleanup_can_resume(existing):
                        self._check_cleanup_claim(existing)
                        # Only the previous, undispatched preflight is superseded. Keep the
                        # exact scope, grant and targets when reserving the next check.
                        for key in ("preview", "new_delete_dispatched", "code", "retry_after_sec", "next_action", "progress"):
                            existing.pop(key, None)
                        existing.update(status="pending", ok=False,
                                        store_version=int(existing.get("store_version", 0)) + 1)
                        return True, self._write(existing)
                    return False, existing
                if existing.get("status") in {"partial", "failed"}:
                    items = existing.get("results", [])
                    if any(item.get("status") == "uncertain" or (
                            item.get("write_returned") and item.get("status") not in {"completed", "resolved"})
                           for item in items):
                        return False, normalize_operation(existing)
                    # Rebuild reservations missing from compacted and pre-upgrade
                    # receipts only after checking the original scope and digest.
                    for field in ("create_targets", "write_targets", "cas_targets", "sender_contract"):
                        if field in record:
                            existing[field] = record[field]
                    for item in items:
                        if item.get("status") == "failed":
                            item["status"] = "pending"
                    self._check_mutation_claim(existing)
                    # Reserve the resumed batch before releasing the transaction.
                    existing.pop("detail_pruned", None)
                    existing["status"] = "pending"
                    existing["ok"] = False
                    existing["store_version"] = int(existing.get("store_version", 0)) + 1
                    return True, self._write(existing)
                return False, existing
            if record.get("effect") == "cleanup":
                self._check_cleanup_claim(record)
            else:
                self._check_mutation_claim(record)
            record["store_version"] = 1
            return True, self._write(record)

    def _check_mutation_claim(self, record: dict[str, Any]) -> None:
        """A new caller ID cannot escape an unresolved intent or target claim."""
        creates = self._create_targets(record, reserving=True)
        targets = set(record.get("write_targets", []))
        targets -= {item.get("target", {}).get("object_id") for item in record.get("results", [])
                    if item.get("status") in {"completed", "resolved"}}
        for path in self.root.glob("*.json"):
            other = json.loads(path.read_text(encoding="utf-8"))
            if other.get("operation_id") == record.get("operation_id") or other.get("effect") == "cleanup":
                continue
            if (other.get("provider_scope") and record.get("provider_scope")
                    and other["provider_scope"] != record["provider_scope"]):
                continue
            items = other.get("results") or []
            released_targets = {item.get("target", {}).get("object_id") for item in items
                                if item.get("continuation_requires_fresh_cas") and
                                (not item.get("reconciled_provider_scope") or
                                 item["reconciled_provider_scope"] == record.get("provider_scope"))}
            if targets.intersection(released_targets) - set(record.get("cas_targets", [])):
                raise DataLensSafetyError("Historical applied effect requires a fresh full read and expected revision "
                                          "for every new target change; reconcile operation_id " + other["operation_id"])
            pending = any(item.get("status") == "pending" for item in items)
            unresolved = other.get("status") in {"pending", "uncertain"} or any(
                item.get("status") == "uncertain" for item in items)
            # A live sender can have written a partial receipt between items. A
            # completed preflight rejection must still permit a corrected request.
            if pending and not unresolved and other.get("sender_contract") == "leased_v1":
                with self.mutation_lease(other["operation_id"]) as available:
                    unresolved = not available
            # A process ID is proof of dispatch even before its resource becomes visible.
            # Reconcile the original process instead of creating another paid resource.
            if (other.get("status") in {"accepted", "running", "inconclusive"}
                    and (other.get("progress") or {}).get("lakehouse_operation_id")):
                unresolved = True
            if (other.get("effect") == "state_create" and
                    other.get("status") in {"accepted", "readback_inconclusive", "state_mismatch"}):
                unresolved = True
            if not unresolved:
                continue
            same_intent = (other.get("effect") == record.get("effect")
                           and other.get("request_digest") == record.get("request_digest"))
            unknown_targets = {item.get("target", {}).get("object_id") for item in items
                               if item.get("status") in {"pending", "uncertain"}}
            known_targets = {item.get("target", {}).get("object_id") for item in items}
            if pending or other.get("status") == "pending" or other.get("semantic_contract") == "domain_v1":
                unknown_targets.update(set(other.get("write_targets", [])) - known_targets)
            same_create = creates and creates.intersection(self._create_targets(other, reserving=False))
            if same_intent or same_create or targets.intersection(unknown_targets):
                raise DataLensSafetyError("An earlier mutation has an unresolved intent or target; reconcile operation_id "
                                          + other["operation_id"] + "; a new ID does not authorize replay")

    def _check_cleanup_claim(self, record: dict[str, Any]) -> None:
        """Called under the store lock; an explicit grant never clears old evidence."""
        targets = {item["object_id"] for item in record.get("results", [])}
        refs = {(ref["operation_id"], ref["object_id"]): ref for ref in record.get("repeat_of", [])}
        required: dict[tuple[str, str], dict[str, Any]] = {}
        for path in self.root.glob("*.json"):
            other = json.loads(path.read_text(encoding="utf-8"))
            if (other.get("operation_id") == record["operation_id"] or other.get("effect") != "cleanup"
                    or other.get("provider_scope", other.get("auth_scope"))
                    != record.get("provider_scope", record.get("auth_scope"))):
                continue
            for item in other.get("results", []):
                if item.get("object_id") not in targets:
                    continue
                if other.get("status") == "pending":
                    raise DataLensSafetyError("An earlier cleanup is pending; reconcile operation_id "
                                              + other["operation_id"] + " before any new delete")
                if item.get("effect_outcome") == "unknown":
                    required[(other["operation_id"], item["object_id"])] = other
            for ref in other.get("repeat_of", []):
                key = (ref["operation_id"], ref["object_id"])
                if key in refs and (other["operation_id"], ref["object_id"]) not in refs and any(
                                       item.get("object_id") == ref["object_id"]
                                       and item.get("effect_outcome") != "not_applied"
                                       for item in other.get("results", [])):
                    raise DataLensSafetyError("Repeat authorization was already used by operation_id "
                                              + other["operation_id"] + "; inspect its outcome")
        if refs.keys() != required.keys():
            raise DataLensSafetyError(
                "An earlier cleanup has an unknown effect, or repeat_of does not match the exact unknown targets. "
                "Reconcile the original receipts. Only separate informed user authorization permits repeat_of "
                "with their current receipt versions: " + ", ".join(sorted({key[0] for key in required}))
            )
        for key, ref in refs.items():
            other = required[key]
            if (other.get("auth_scope") != record.get("auth_scope")
                    or other.get("store_version") != ref["receipt_version"]):
                raise DataLensSafetyError("repeat_of receipt version or authentication scope changed; "
                                          "read the original operation before considering another effect")

    def put(self, record: dict[str, Any]) -> dict[str, Any]:
        with self._locked():
            existing = self.get(str(record.get("operation_id") or ""))
            if existing is not None and existing.get("store_version", 0) != record.get("store_version", 0):
                raise UncertainWriteError("operation receipt changed concurrently; re-read and reconcile")
            pending = {**record, "store_version": int(record.get("store_version", 0)) + 1}
            result = self._write(pending)
            record["store_version"] = pending["store_version"]
            self._prune(keep=self._path(record["operation_id"]))
            return result

    def _write(self, record: dict[str, Any]) -> dict[str, Any]:
        operation_id = str(record.get("operation_id") or "")
        path = self._path(operation_id)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor, filename = private_temp(prefix=f".{operation_id}-", suffix=".tmp", dir=self.root)
        temporary = Path(filename)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(record, stream, ensure_ascii=False, sort_keys=True, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            _replace_receipt(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
        return deepcopy(record)

    def _prune(self, *, keep: Path) -> None:
        now = time.time()
        terminal = []
        total = 0
        for path in self.root.glob("*.json"):
            try:
                meta = path.stat()
                stamp = (meta.st_dev, meta.st_ino, meta.st_size, meta.st_mtime_ns, meta.st_ctime_ns)
                if not _retained_detail(path, stamp):
                    continue
            except (OSError, ValueError, TypeError):
                continue
            terminal.append((meta.st_mtime, path, meta.st_size))
            total += meta.st_size
        count = len(terminal)
        for mtime, path, size in sorted(terminal):
            if count <= self.max_records and total <= self.max_bytes and now - mtime <= self.max_age_seconds:
                break
            if path == keep:
                continue
            # Recheck the actual receipt under the lock. Even a filesystem
            # timestamp collision must never compact uncertain recovery state.
            value = json.loads(path.read_text(encoding="utf-8"))
            if _can_compact(value):
                self._compact_receipt(value)
            count -= 1
            total -= size

    def _compact_receipt(self, record: dict[str, Any]) -> None:
        # Retain identity/digest forever: forgetting a successful claim permits
        # the same operation ID to cause another external effect after pruning.
        compact = compact_operation(record)
        compact.update({key: record[key] for key in ("request_digest", "store_version") if key in record})
        compact["detail_pruned"] = True
        self._write(compact)

    def _path(self, operation_id: str) -> Path:
        if not _SAFE_ID.fullmatch(operation_id):
            raise InputContractError("operation_id must contain only letters, digits, dot, underscore or hyphen")
        return self.root / f"{operation_id}.json"


def cleanup_can_resume(record: dict[str, Any]) -> bool:
    """Only resume an interrupted check that issued no deletion for any target."""
    items = record.get("results")
    return (record.get("effect") == "cleanup" and record.get("status") == "preview_changed"
            and record.get("new_delete_dispatched") is False and isinstance(items, list)
            and all(isinstance(row, dict) and row.get("status") == "skipped"
                    and row.get("dispatch_state") == "not_dispatched"
                    and row.get("effect_outcome") == "not_applied" for row in items))


def cleanup_complete(record: dict[str, Any]) -> bool:
    """Require terminal evidence for every target before retiring a preflight warning."""
    items = record.get("results")
    return (record.get("effect") == "cleanup" and record.get("ok") is True
            and record.get("status") in {"completed", "completed_with_absent"}
            and isinstance(items, list) and bool(items)
            and all(isinstance(row, dict) and row.get("status") in {"deleted", "already_absent"}
                    and row.get("absence_verified") is True and row.get("effect_outcome") in {"applied", "not_applied"}
                    for row in items))


def normalize_operation(record: dict[str, Any]) -> dict[str, Any]:
    """Derive recovery guidance from receipt facts, including historical receipts.

    This is a view, not admission or another provider attempt. Never clear an
    uncertain outcome merely because a later read reported a rejection.
    """
    result = deepcopy(record)
    if result.get("effect") == "cleanup":
        # Earlier releases could retain a rejected preflight after a successful
        # continuation. Correct the public view without changing the receipt.
        if cleanup_complete(result) and result.get("new_delete_dispatched") is False:
            result.pop("preview", None)
            result.pop("new_delete_dispatched")
            if result.get("code") == "rate_limited":
                result.pop("code")
                result.pop("retry_after_sec", None)
        return result
    if result.get("semantic_contract") == "domain_v1":
        return result
    items = [item for item in result.get("results", []) if isinstance(item, dict)]
    if not items:
        if result.get("status") == "completed":
            result.pop("next_action", None)
        elif result.get("status") in {"failed", "blocked", "partial"}:
            result["next_action"] = (
                "Inspect the retained failure details and effect evidence before continuing; "
                "a changed request requires a new operation_id."
            )
        return result
    for item in items:
        if result.get("semantic_contract") != "typed_v2" and item.get("write_verified") is True:
            item.update(write_verified=False, verification_status="historical_content_unverified")
            if item.get("status") == "completed":
                item["status"] = "resolved" if item.get("write_returned") else "uncertain"
        if item.get("status") == "completed":
            item.pop("next_action", None)
        if item.get("write_returned"):
            item["effect_outcome"] = "applied"
            if item.get("status") not in {"completed", "resolved"}:
                item["status"] = "uncertain"
        if item.get("status") == "uncertain":
            item["next_action"] = (
                "Inspect this operation_id and reconcile exact target readback; do not replay the write. "
                "An unavailable reconciliation, missing ID or empty inventory is not not_applied evidence; "
                "a new operation_id does not make a repeat safe."
            )
        if item.get("status") == "uncertain" and not item.get("target"):
            investigation = item.get("investigation") or {}
            if investigation.get("next_action"):
                item["next_action"] = investigation["next_action"]
    statuses = {item.get("status", "pending") for item in items}
    # An overall unknown outcome is itself evidence; do not downgrade it on read.
    if "uncertain" in statuses or record.get("status") == "uncertain":
        status = "uncertain"
        action = "Reconcile unknown items using this operation_id and exact target readback; the write must not be replayed."
    elif "resolved" in statuses and statuses <= {"completed", "resolved"}:
        status = "resolved"
        action = ("Historical effects are applied; content verification remains incomplete. "
                  "Read current full targets and use fresh expected revisions for intentional new changes; do not replay.")
    elif statuses == {"completed"}:
        status, action = "completed", None
    elif "blocked" in statuses:
        status, action = "blocked", "Resolve the stated preconditions for blocked items."
    elif "completed" in statuses or "resolved" in statuses:
        status, action = "partial", "Inspect individual item outcomes; do not repeat the entire batch."
    elif "failed" in statuses:
        status, action = "failed", "Correct the stated rejection before a new attempt."
    else:
        status = "pending"
        action = "Inspect the existing receipt and dependencies before continuing unattempted items."
    if status in {"failed", "blocked", "partial"}:
        details = []
        for item in items:
            if item.get("status") not in {"failed", "blocked"}:
                continue
            if item.get("code") in {"revision_changed", "revision_conflict", "saved_revision_missing"}:
                detail = "Read the exact current full target, preserve intervening edits and recompute the patch."
            else:
                detail = item.get("next_action") or "Resolve the stated item precondition before dispatch."
            if detail not in details:
                details.append(detail)
        prefix = [action] if status == "partial" else []
        action = " ".join([*prefix, *details, "A changed request requires a new operation_id."])
    if len(statuses) > 1 and status != "partial":
        action = f"{action} Preserve completed items and distinguish unattempted, rejected and unknown items; do not repeat the entire batch."
    result.update(status=status, ok=status == "completed")
    if "resolved" in statuses:
        result["task_complete"] = False
    if any(item.get("dataset_validation", {}).get("status") == "invalid" for item in items):
        result.update(ok=False, task_complete=False)
        action = "Write outcomes are retained; Dataset validation is invalid. Inspect validation before claiming data or render success."
    result.pop("next_action", None)
    if action:
        result["next_action"] = action
    return result


def compact_operation(record: dict[str, Any]) -> dict[str, Any]:
    """Project a durable operation record onto the default public response."""
    if record.get("status") == "not_found":
        return deepcopy(record)
    record = normalize_operation(record)
    result: dict[str, Any] = {
        key: deepcopy(record[key])
        for key in ("ok", "operation_id", "effect", "status", "warnings", "write_replayed", "next_action", "detail_pruned",
                    "auth_scope", "provider_scope", "ordered_delete_digest", "preserve_roots", "dependency_fingerprint",
                    "preview_digest", "progress", "new_delete_dispatched", "observed_objects", "runtime",
                    "store_version", "repeat_of", "task_complete", "semantic_contract", "owner_active",
                    "readback_verified", "effect_outcome", "code", "retry_after_sec")
        if key in record
    }
    compact_items = []
    for item in record.get("results") or []:
        if not isinstance(item, dict):
            continue
        compact_items.append(
            {
                key: deepcopy(item[key])
                for key in (
                    *ERROR_DIAGNOSTIC_FIELDS,
                    "key",
                    "status",
                    "code",
                    "target",
                    "observed_revision",
                    "expected_revision",
                    "returned_revision",
                    "error",
                    "next_action",
                    "evidence",
                    "write_returned",
                    "write_verified",
                    "dispatch_state",
                    "effect_outcome",
                    "verification_status", "effect_evidence", "response_revision", "response_revision_role",
                    "continuation_requires_fresh_cas", "reconciled_provider_scope", "normalizations",
                    "readback_diff", "readback_diff_complete", "verification_checks",
                    "intent",
                    "dataset_validation", "investigation", "content_status", "delivery_mode", "artifact_sha256",
                    "object_id", "object_type", "absence_verified", "reconciliation_error",
                )
                if key in item
            }
        )
        # A pre-upgrade receipt can contain a provider's message and SQL.
        # Preserve the exact mismatch path and code, never the error body.
        if (item.get("target") or {}).get("object_type") == "dataset":
            for diff in compact_items[-1].get("readback_diff", []):
                path = diff.get("path", "")
                # A mismatch can replace a whole source or just its SQL. Keep
                # the path and classification in compact and retained replies.
                if re.fullmatch(r"/dataset/sources(?:/[0-9]+(?:/parameters(?:/subsql)?)?)?", path):
                    for side in ("expected", "observed"):
                        if diff.get(side) is not None:
                            diff[side] = {"value_omitted": True}
                observed = diff.get("observed")
                if (re.fullmatch(r"/dataset/sources/[0-9]+/error", path)
                        and isinstance(observed, dict) and observed.get("code") == REFERENCED_ENTRY_DENIED):
                    diff["observed"] = {"code": REFERENCED_ENTRY_DENIED}
        if "changes" in item:
            paths = [change["path"] for change in item["changes"]]
            compact_items[-1].update(changed_fields=paths[:50], changed_field_count=len(paths))
        elif "changed_fields" in item:
            # Preserve the projection when compacting a retained tombstone again.
            compact_items[-1].update(changed_fields=deepcopy(item["changed_fields"]),
                                     changed_field_count=item["changed_field_count"])
    result["results"] = compact_items
    if result.get("operation_id"):
        result["detail_reference"] = {"operation_id": result["operation_id"], "include_detail": True}
    return result
