"""Temporary Object Storage URLs stay outside the IAM transport and HTTP diagnostics."""

from __future__ import annotations

import base64
import hashlib
import http.client
import re
import secrets
import time
from datetime import UTC, datetime
from urllib.parse import parse_qsl, unquote, urlsplit

from datalens_dev_mcp.api.budget import check_dispatch
from datalens_dev_mcp.api.errors import DataLensApiError, DataLensSafetyError, UncertainWriteError


def post_file(runtime, form, filename, data):
    """A single signed form POST. DataLens IAM headers and redirects are never forwarded."""
    try:
        url, fields = form["url"], form["fields"]
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        lower = {k.lower(): v for k, v in fields.items()}
        if (parsed.scheme != "https" or parsed.username is not None or parsed.password is not None
                or parsed.port not in (None, 443) or parsed.query or parsed.fragment or "\\" in url
                or not re.fullmatch(r"(?:[a-z0-9][a-z0-9.-]*\.)?storage\.yandexcloud\.net", host)
                or not re.fullmatch(r"/(?:[a-z0-9][a-z0-9.-]*/?)?", parsed.path or "/")
                or any(ord(c) < 33 or ord(c) > 126 for c in url)
                or not fields.get("key") or not lower.get("policy")
                or not (lower.get("x-amz-signature") or lower.get("signature"))
                or len(lower) != len(fields) or "file" in lower or "success_action_redirect" in lower
                or any(not re.fullmatch(r"[A-Za-z0-9_.-]+", k) for k in fields)
                or any(ord(c) < 32 or c in '/"\\' for c in filename)):
            raise ValueError
    except (TypeError, AttributeError, ValueError, KeyError):
        raise DataLensSafetyError("Invalid temporary Object Storage form for file upload") from None
    boundary = secrets.token_hex(24)
    start = "--" + boundary + "\r\nContent-Disposition: form-data; name="
    parts = [(start + '"' + k + '"\r\n\r\n' + v + '\r\n').encode() for k, v in fields.items()]
    parts.append((start + '"file"; filename="' + filename + '"\r\nContent-Type: application/octet-stream\r\n\r\n').encode())
    body = b"".join([*parts, data, ("\r\n--" + boundary + "--\r\n").encode()])
    headers = {"Content-Length": str(len(body)), "Content-Type": "multipart/form-data; boundary=" + boundary}
    remaining = check_dispatch(readonly=False)
    timeout = runtime.config.request_timeout_sec
    connection = http.client.HTTPSConnection(host, timeout=min(timeout, remaining) if remaining else timeout,
                                            context=runtime.config.tls_context())
    try:
        connection.request("POST", parsed.path or "/", body=body, headers=headers)
        response = connection.getresponse()
        if response.status not in (200, 201, 204):
            raise UncertainWriteError("Storage did not confirm the upload. Do not repeat the transfer.",
                                      stage="storage", response_received=True)
    except (OSError, http.client.HTTPException, UnicodeError, ValueError):
        raise UncertainWriteError("File transfer outcome unknown. Do not repeat the upload.", stage="storage") from None
    finally:
        connection.close()


def checksum(content):
    """S3 requires base64 MD5 for transport integrity. File identity uses SHA-256."""
    raw = hashlib.md5(content, usedforsecurity=False).digest()
    return base64.b64encode(raw).decode("ascii"), raw.hex()


def validate(url, path):
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        if (
            parsed.scheme != "https"
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port not in (None, 443)
            or parsed.fragment
            or not parsed.query
            or not re.fullmatch(r"(?:[a-z0-9][a-z0-9.-]*\.)?storage\.yandexcloud\.net", host)
            or any(ord(c) < 33 or ord(c) > 126 for c in url)
            or "\\" in url
        ):
            raise ValueError
        normalized = unquote(parsed.path, errors="strict")
        # The bucket is either a hostname prefix or exactly one leading path
        # component. A matching suffix alone also accepts a different object.
        if host == "storage.yandexcloud.net":
            bucket, sep, key = normalized[1:].partition("/")
            if not sep or not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", bucket):
                raise ValueError
        else:
            key = normalized[1:]
        if key != path or any(piece in ("", ".", "..") for piece in key.split("/")):
            raise ValueError
        pairs = parse_qsl(parsed.query, strict_parsing=True, max_num_fields=50)
        query = {k.lower(): v for k, v in pairs}
        if len(query) != len(pairs) or not (query.get("x-amz-signature") or query.get("signature")):
            raise ValueError
        now = time.time()
        expiry = now + 900
        if "x-amz-expires" in query or "x-amz-date" in query:
            stamp = datetime.strptime(query["x-amz-date"], "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
            expiry = min(expiry, stamp.timestamp() + int(query["x-amz-expires"]))
        if "expires" in query:
            expiry = min(expiry, int(query["expires"]))
        if expiry <= now:
            raise ValueError
    except (UnicodeError, ValueError, KeyError, OverflowError, TypeError):
        raise DataLensSafetyError(
            "The temporary storage URL is invalid, expired or outside its reviewed object"
        ) from None
    return host, parsed.path + "?" + parsed.query, expiry


def exchange(runtime, *, url, path, expected_size, etag, data=None):
    """One fixed HTTPS GET or PUT. No automatic redirects, cookies, bearer headers or retries."""
    host, target, _ = validate(url, path)
    uploading = data is not None
    headers = {"Accept-Encoding": "identity"}
    if etag:
        headers["If-Match"] = '"' + etag + '"'
    if uploading:
        if not etag:
            headers["If-None-Match"] = "*"
        headers.update({"Content-MD5": checksum(data)[0], "Content-Length": str(len(data))})
    remaining = check_dispatch(readonly=not uploading)
    timeout = runtime.config.request_timeout_sec
    conn = http.client.HTTPSConnection(
        host, timeout=min(timeout, remaining) if remaining else timeout, context=runtime.config.tls_context()
    )
    try:
        conn.request("PUT" if uploading else "GET", target, body=data, headers=headers)
        response = conn.getresponse()
        if response.status != 200:
            raise DataLensApiError(
                "Storage did not confirm the selected object transfer",
                stage="storage",
                http_status=response.status,
                dispatch_state="dispatched",
                response_received=True,
            )
        fingerprint = (response.getheader("ETag") or "").strip('"')
        if not re.fullmatch(r"[a-fA-F0-9]{32}(-[1-9][0-9]{0,8})?", fingerprint):
            fingerprint = None
        if uploading:
            return None, fingerprint
        length = response.getheader("Content-Length")
        if (
            length is not None
            and int(length) != expected_size
            or response.getheader("Content-Encoding") not in (None, "identity")
        ):
            raise DataLensSafetyError("Unexpected object length or encoding")
        content = response.read(expected_size + 1)
        if len(content) != expected_size:
            raise DataLensSafetyError("Incomplete or oversized object")
        return content, fingerprint
    except (OSError, http.client.HTTPException, UnicodeError, ValueError):
        if uploading:
            raise UncertainWriteError(
                "Upload outcome unknown. Check the original object before any new request"
            ) from None
        raise DataLensApiError("Storage download failed", stage="storage") from None
    finally:
        conn.close()
