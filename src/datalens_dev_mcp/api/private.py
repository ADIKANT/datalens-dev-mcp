"""Private, size-bounded transfer inputs. Never echo filenames, URLs or credential values on failure."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import stat
import tempfile
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from datalens_dev_mcp.api.errors import DataLensApiError, DataLensSafetyError, InputContractError


def create_private(path: Path) -> int:
    """Create exclusively, with private permissions from the first byte."""
    if os.name == "nt":
        from datalens_dev_mcp.api.windows_private import file_descriptor

        return file_descriptor(path.absolute(), create=True)
    return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)


def private_temp(*, prefix: str, dir: Path, suffix: str = "") -> tuple[int, str]:
    if os.name != "nt":
        return tempfile.mkstemp(prefix=prefix, suffix=suffix, dir=dir)
    path = dir.absolute() / (prefix + secrets.token_hex(12) + suffix)
    return create_private(path), str(path)


def read_private(path: str | Path, *, limit: int, sha256: str | None = None) -> bytes:
    try:
        location = Path(path).expanduser()
        if not location.is_absolute() or location.is_symlink():
            raise ValueError
        if os.name == "nt":
            from datalens_dev_mcp.api.windows_private import file_descriptor

            fd = file_descriptor(location, create=False)
        else:
            fd = os.open(location, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or (os.name != "nt" and (info.st_uid != os.getuid() or info.st_mode & 0o077))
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


def secure_delivery_url(value: object) -> bool:
    """Validate provider-issued HTTPS capabilities without fetching or logging them."""
    if not isinstance(value, str) or re.search(r"[\s\x00-\x1f\x7f\\]", value):
        return False
    try:
        link = urlsplit(value)
        return bool(link.scheme == "https" and link.hostname and link.username is None
                    and link.password is None and link.port != 0)
    except ValueError:
        return False


def persistent_asset_url(value: object) -> bool:
    """A stored asset outlives a temporary signed delivery URL and can be visible to other viewers."""
    if not secure_delivery_url(value) or _SECRET_TEXT.search(value):
        return False
    link = urlsplit(value)
    for part in (link.query, link.fragment):
        for name, _ in parse_qsl(part, keep_blank_values=True):
            if _SENSITIVE.fullmatch(name) or name.lower() in {
                "signature", "x-amz-signature", "x-amz-credential", "x-amz-security-token", "x-goog-signature",
                "x-goog-credential", "api_key", "api-key", "oauth_token",
            }:
                return False
    return True


def _check_result_headers(schema: list, rows: list) -> None:
    # The result may contain several columns with the same name. Keep their positions.
    positions = []
    for index, field in enumerate(schema):
        if isinstance(field, dict):
            names = (field.get(key) for key in ("name", "title", "guid"))
        else:
            names = (field,)
        if any(isinstance(name, str) and _SENSITIVE.fullmatch(name.strip()) for name in names):
            positions.append(index)
    if positions and any(
        isinstance(row, list) and any(index < len(row) and row[index] not in (None, "") for index in positions)
        for row in rows
    ):
        raise DataLensSafetyError("Result contains a credential column. Select only authorized non-secret fields")


def check_result_cells(names, rows) -> None:
    """Check all values before delivery, including rows excluded from the sample."""
    _check_result_headers(names, rows)
    check_portable(rows)


def check_query_output(method: str, table: dict) -> None:
    """Protect provider tables, state and opaque Editor data before copying anything into a sample or file."""
    try:
        check_portable(table)
        if "rawData" not in table:
            if "schema" in table and "rows" in table:
                _check_result_headers(table["schema"], table["rows"])
            return

        raw = table["rawData"]["data"]
        # Editor.setRawData can use a header row, an object with columns or arbitrary nested JSON.
        if isinstance(raw, list) and raw and isinstance(raw[0], list):
            _check_result_headers(raw[0], raw[1:])
        queue = [raw]
        while queue:
            item = queue.pop()
            if isinstance(item, dict):
                fields = item.get("schema", item.get("columns"))
                values = item.get("rows", item.get("data"))
                if isinstance(fields, list) and isinstance(values, list):
                    _check_result_headers(fields, values)
                queue.extend(item.values())
            elif isinstance(item, list):
                queue.extend(item)
    except DataLensSafetyError:
        raise DataLensApiError(
            "The result includes credential fields or temporary access material. No rows or files were returned.",
            method=method,
            remote_code="sensitive_result",
            stage="response_validation",
            response_received=True,
            dispatch_state="dispatched",
        ) from None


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


def upload_contents(runtime, change):
    path = Path(change["source_file"]).expanduser()
    resolved = path.resolve()
    protected = [v for v in (runtime.config.service_account_key_file, runtime.config.secret_dir) if v]
    if (
        any(k in resolved.parts for k in (".git", ".ssh", ".aws", ".codex"))
        or resolved.name.startswith(".env")
        or resolved.suffix.lower() in {".pem", ".key", ".env", ".p12", ".pfx", ".kdbx"}
        or any(resolved.is_relative_to(Path(v).expanduser().resolve()) for v in protected)
    ):
        raise DataLensSafetyError("Choose a reviewed data file outside configuration and credential directories")
    data = read_private(path, limit=runtime.config.max_response_bytes, sha256=change["sha256"])
    text = data.decode("utf-8", errors="ignore")
    check_portable(text)
    if re.search(
        r"(?im)^\s*(?:password|DATALENS_TOKEN|DATALENS_IAM_TOKEN|access[_-]?key|client[_-]?secret)\s*[:=]", text
    ):
        raise DataLensSafetyError("Storage input appears to contain credentials")
    if text.lstrip().startswith(("{", "[")):
        try:
            check_portable(json.loads(text))
        except json.JSONDecodeError:
            pass
    return data
