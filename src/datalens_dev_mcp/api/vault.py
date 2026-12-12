"""Store one-time embedding keys exclusively in the configured private directory."""

from __future__ import annotations

import json
import os
import re
import secrets
import stat
from contextlib import contextmanager
from pathlib import Path

from datalens_dev_mcp.api.discovery import unavailable
from datalens_dev_mcp.api.errors import DataLensSafetyError, InputContractError
from datalens_dev_mcp.api.private import private_json


def directory(runtime) -> Path:
    configured = runtime.config.secret_dir
    try:
        root = Path(configured).expanduser()
        if not configured or not root.is_absolute() or root.is_symlink():
            raise ValueError
        root = root.resolve(strict=True)
        info = root.stat()
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o700
            or not os.access(root, os.W_OK | os.X_OK)
            or any((base / ".git").exists() for base in (root, *root.parents))
        ):
            raise ValueError
        return root
    except (ValueError, RuntimeError, OSError) as exc:
        raise DataLensSafetyError(
            "Set DATALENS_SECRET_DIR to a private writable directory outside Git (owner only, 0700)"
        ) from exc


@contextmanager
def reserve(runtime):
    """Reserve an exclusive file before dispatch, keep the descriptor open through fsync."""
    parent = None
    output = None
    stored = False
    handle = secrets.token_hex(24)
    name = "embedding-" + handle + ".json"
    try:
        try:
            parent = os.open(directory(runtime), os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
            meta = os.fstat(parent)
            if meta.st_uid != os.getuid() or stat.S_IMODE(meta.st_mode) != 0o700:
                raise DataLensSafetyError("Unsafe private directory")
            output = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
        except OSError:
            raise DataLensSafetyError("Cannot reserve private storage for the one-time key") from None

        def store(secret_id: str, workbook_id: str, private_key: str):
            nonlocal stored
            if not private_key or not isinstance(private_key, str):
                raise ValueError("Missing one-time key")
            body = json.dumps(
                {
                    "provider_scope": runtime.config.scope_id(),
                    "workbook_id": workbook_id,
                    "secret_id": secret_id,
                    "private_key": private_key,
                },
                ensure_ascii=True,
            ).encode()
            # Keep recoverable bytes private even if final synchronization fails.
            stored = True
            with os.fdopen(os.dup(output), "wb") as stream:
                stream.write(body)
                stream.flush()
                os.fsync(stream.fileno())
            os.fsync(parent)
            return handle

        yield store
    finally:
        if output is not None:
            os.close(output)
            if not stored:
                try:
                    os.unlink(name, dir_fd=parent)
                except OSError:
                    pass
        if parent is not None:
            os.close(parent)


def load_key(runtime, handle, workbook_id):
    if not re.fullmatch("[a-f0-9]{48}", handle):
        raise InputContractError("Expected a local embedding key handle")
    data = private_json(directory(runtime) / ("embedding-" + handle + ".json"), limit=128 * 1024)
    if data.get("provider_scope") != runtime.config.scope_id() or data.get("workbook_id") != workbook_id:
        raise unavailable("scope_mismatch", "The key belongs to a different profile or workbook")
    if not data.get("private_key") or not data.get("secret_id"):
        raise DataLensSafetyError("The stored key is incomplete")
    return data["secret_id"], data["private_key"]
