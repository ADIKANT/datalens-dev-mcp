from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from datalens_dev_mcp.api.errors import DataLensApiError, DataLensSafetyError, InputContractError, safe_error_text
from datalens_dev_mcp.api.private import check_portable, private_json
from datalens_dev_mcp.authoring.artifacts import write_private_json
from datalens_dev_mcp.objects.write import _recordable, _usable_full_read


class BackupService:
    def __init__(self, reader: Any) -> None:
        self.reader = reader

    def export(self, targets: list[dict[str, Any]], output_dir: str | Path) -> dict[str, Any]:
        root = Path(output_dir).expanduser().resolve()
        if any("expected_saved_revision" in target for target in targets):
            raise ValueError("Backup uses branch/revision_id; expected_saved_revision is a publish precondition")
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        scope = getattr(self.reader, "connection_scope", None)
        path = root / "manifest.json"
        if path.exists() and private_json(path, limit=8 * 1024 * 1024).get("provider_scope") != scope:
            raise InputContractError("Backup directory contains snapshots from another scope")
        entries: list[dict[str, Any]] = []
        for index, target in enumerate(targets):
            object_type = str(target["object_type"])
            object_id = str(target["object_id"])
            branch = str(target.get("branch") or "saved")
            try:
                revision_id = target.get("revision_id")
                readback = self.reader.object_get(object_type, object_id, branch=branch, revision_id=revision_id)
                identity = readback.get("identity") or {}
                identity_checked = identity.get("object_type") == object_type and identity.get("object_id") == object_id
                identity_checked = identity_checked and (not revision_id or identity.get("revision_id") == revision_id)
                identity_checked = identity_checked and identity.get("branch") == (
                    "unbranched" if object_type in {"connection", "workbook"} else branch
                )
                protected = _recordable(readback, object_type)
                content_complete = _usable_full_read(readback) and protected == readback
                if object_type == "html_page":
                    content_complete = content_complete and isinstance(readback.get("object", {}).get("content"), str)
                if not re.fullmatch("[a-z_]+", object_type):
                    raise InputContractError("Invalid object type")
                check_portable(protected)
                protected.update(
                    provider_scope=scope, content_complete=content_complete, target_verified=identity_checked
                )
                slug = re.sub(r"[^A-Za-z0-9._-]+", "_", object_id)[:80] or "object"
                filename = f"{index:04d}-{object_type}-{slug}.json"
                write_private_json(root / filename, protected)
                entries.append(
                    {
                        "object_type": object_type,
                        "object_id": object_id,
                        "branch": branch,
                        "status": "exported",
                        "file": filename,
                        "sha256": hashlib.sha256((root / filename).read_bytes()).hexdigest(),
                        "requested_revision": revision_id,
                        "observed_identity": identity,
                        "file_written": True,
                        "target_verified": identity_checked,
                        "content_complete": content_complete,
                    }
                )
            except (DataLensApiError, DataLensSafetyError, ValueError, TypeError, OSError) as exc:
                entries.append(
                    {
                        "object_type": object_type,
                        "object_id": object_id,
                        "branch": branch,
                        "status": "failed",
                        "error": safe_error_text(exc),
                    }
                )
        complete = bool(entries) and all(
            item.get("target_verified") and item.get("content_complete") for item in entries
        )
        manifest = {
            "schema_version": 2,
            "provider_scope": scope,
            "artifact_kind": "snapshot_not_full_restore",
            "complete": complete,
            "restore_verified": False,
            "objects": entries,
        }
        write_private_json(path, manifest)
        return {"ok": complete, "complete": complete, "manifest_path": str(path), "objects": entries}


_RECOVERABLE = {"report", "dashboard", "dataset", "wizard_chart", "ql_chart", "editor_chart", "html_page"}


def restore_patch(target: dict[str, Any], scope: str | None) -> dict[str, Any]:
    """Recover selected fields from a verified snapshot into the normal save path."""
    request = target["restore"]
    kind, oid = target["object_type"], target["object_id"]
    if (
        not isinstance(request, dict)
        or set(request) != {"snapshot_path", "sha256", "paths"}
        or not re.fullmatch(r"[a-f0-9]{64}", str(request["sha256"]))
        or not isinstance(request["paths"], list)
        or not 1 <= len(request["paths"]) <= 50
        or kind not in _RECOVERABLE
    ):
        raise InputContractError("Restore requires a scoped, revisioned snapshot and explicit fields")
    source = private_json(request["snapshot_path"], sha256=request["sha256"], limit=32 * 1024 * 1024)
    if not scope or source.get("provider_scope") != scope:
        raise InputContractError("Snapshot scope differs from the active connection. Use workbook export for transfer")
    ident = source.get("identity")
    if (
        not isinstance(ident, dict)
        or ident.get("object_type") != kind
        or ident.get("object_id") != oid
        or not ident.get("revision_id")
        or source.get("content_complete") is not True
        or source.get("target_verified") is not True
        or not _usable_full_read(source)
    ):
        raise InputContractError("Restore requires a complete verified snapshot of the same revisioned object")
    patch = {}
    for pointer in request["paths"]:
        if not isinstance(pointer, str) or not pointer.startswith("/") or re.search(r"~(?![01])", pointer):
            raise InputContractError("Expected a JSON Pointer to an authored field")
        keys = [segment.replace("~1", "/").replace("~0", "~") for segment in pointer[1:].split("/")]
        local = keys[1:] if keys[0] == "entry" else keys
        if not local or not (
            len(local) > 1
            and local[0] in {"data", "meta", "annotation", "tabs", "dataset"}
            or local == ["content"]
            and kind == "html_page"
        ):
            raise InputContractError(
                "Select individual authored fields. Whole objects and identity fields cannot be restored"
            )
        node, dst = source["object"], patch
        for index, key in enumerate(keys):
            if not key or not isinstance(node, dict) or key not in node:
                raise InputContractError("Snapshot field is missing. Array edits require an addressed patch")
            node = node[key]
            if index == len(keys) - 1:
                if key in dst or isinstance(node, (dict, list)):
                    raise InputContractError(
                        "Choose distinct scalar fields to preserve adjacent edits and array identifiers"
                    )
                dst[key] = node
            else:
                dst = dst.setdefault(key, {})
    check_portable(patch)
    return patch
