"""Private, size-bounded transfer inputs. Never echo filenames, URLs or credential values on failure."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from pathlib import Path

from datalens_dev_mcp.api.errors import DataLensSafetyError, InputContractError


def read_private(path: str | Path, *, limit: int, sha256: str | None = None) -> bytes:
    try:
        location = Path(path).expanduser()
        if not location.is_absolute() or location.is_symlink():
            raise ValueError
        fd = os.open(location, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_mode & 0o077
                or info.st_size > limit
            ):
                raise ValueError
            raw = stream.read(limit + 1)
        if len(raw) > limit or sha256 and hashlib.sha256(raw).hexdigest() != sha256:
            raise ValueError
        return raw
    except (OSError, ValueError, TypeError) as exc:
        raise InputContractError("Expected a bounded private regular file with matching SHA-256 and owner") from exc


def private_json(path: str | Path, *, limit: int, sha256: str | None = None) -> dict:
    raw = read_private(path, limit=limit, sha256=sha256)
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise TypeError
        return data
    except (ValueError, TypeError, UnicodeError, RecursionError) as exc:
        raise InputContractError("Invalid private JSON artifact") from exc


_SENSITIVE = re.compile(
    r"(?i)^(?:private[_-]?key|(?:access|refresh|iam|sa|lock)?[_-]?token|password|"
    r"authorization|client[_-]?secret|secret[_-]?(?:key|access[_-]?key)|credential)$"
)
_SECRET_TEXT = re.compile(
    r"(?i)(?:-----BEGIN [^-]*PRIVATE KEY-----|(?:^|\s)Bearer\s+[A-Za-z0-9_-]{12,}|"
    r"[?&](?:x-amz-signature|signature|access_token)=)"
)


def check_result_cells(names, rows) -> None:
    """Do not materialize credentials in tool output, even with duplicate column names."""
    sensitive = [index for index, name in enumerate(names) if _SENSITIVE.fullmatch(name)]
    if any(any(row[i] not in (None, "") for i in sensitive) for row in rows):
        raise DataLensSafetyError("Result contains a credential column. Select only authorized non-secret fields")
    for row in rows:
        if any(isinstance(value, str) and _SECRET_TEXT.search(value) for value in row):
            raise DataLensSafetyError("Result contains sensitive key or authorization material")


def check_portable(value) -> None:
    """Fail closed instead of mutating or persistently copying a sensitive export."""
    queue = [value]
    while queue:
        item = queue.pop()
        if isinstance(item, list):
            queue.extend(item)
        elif isinstance(item, dict):
            for key, val in item.items():
                if (
                    _SENSITIVE.fullmatch(str(key))
                    and val
                    and val != {"$protected_value": "unverifiable"}
                    and not (isinstance(val, str) and set(val) == {"*"})
                ):
                    raise DataLensSafetyError("Export may contain credentials. Reconfigure the source before transfer")
                queue.append(val)
        elif isinstance(item, str) and _SECRET_TEXT.search(item):
            raise DataLensSafetyError("Sensitive export material detected. No portable copy is allowed")
