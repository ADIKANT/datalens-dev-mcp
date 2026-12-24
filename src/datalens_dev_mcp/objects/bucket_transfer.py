"""Separate the reviewed temporary capability, transfer and conditional replacement."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
import time
from pathlib import Path

from datalens_dev_mcp.api import signed_storage
from datalens_dev_mcp.api.errors import DataLensApiError, DataLensSafetyError, InputContractError
from datalens_dev_mcp.api.evidence import private_result
from datalens_dev_mcp.api.platform_sdk import storage
from datalens_dev_mcp.api.private import check_portable, read_private
from datalens_dev_mcp.objects.inventory import fingerprint
from datalens_dev_mcp.objects.navigation import invalid
from datalens_dev_mcp.objects.platform_access import authorized, page, permission, require
from datalens_dev_mcp.objects.preview import check_preview, check_scope, preview_result
from datalens_dev_mcp.objects.storage import metadata, object_path, parent
from datalens_dev_mcp.operation_store import OperationStore


def _contents(runtime, change):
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


def _existing(runtime, environment_id, key):
    """Prove presence or absence by the exact key in a complete prefix inventory."""
    args = {"cloudEnvironmentId": environment_id, "pageSize": 100, "prefix": key}
    tokens = set()
    for _ in range(50):
        batch = page(storage(runtime).list(args), "keys", args)
        if any(not k.startswith(key) for k in batch["items"]):
            raise invalid("Bucket listing escaped the requested prefix")
        if key in batch["items"]:
            return metadata(runtime, environment_id, key)
        if batch["complete"]:
            return None
        token = batch["next_page_token"]
        if token in tokens:
            raise invalid("Bucket listing did not make progress")
        tokens.add(token)
        args = {**args, "pageToken": token}
    raise DataLensSafetyError("The object listing was incomplete. Overwrite state has not been verified")


def _review(runtime, change):
    upload = change["action"] == "upload"
    method = "createBucketUploadUrl" if upload else "createBucketDownloadUrl"
    registry = require(runtime, method)
    env = change["environment_id"]
    key = object_path(change["path"])
    file = None
    md5 = None
    if upload:
        if change.get("source_file"):
            file = _contents(runtime, change)
            size = len(file)
            md5 = signed_storage.checksum(file)[0]
        else:
            size = change["size"]
            md5 = change["content_md5"]
            try:
                decoded = base64.b64decode(md5, validate=True)
                if len(decoded) != 16 or base64.b64encode(decoded).decode() != md5:
                    raise ValueError
            except (binascii.Error, ValueError):
                raise InputContractError("Expected a base64-encoded 16-byte MD5") from None
    account = parent(runtime, env)
    verified = permission(account, "upload" if upload else "download")
    current = _existing(runtime, env, key)
    overwrite = upload and current is not None
    if upload and overwrite != ("expected_etag" in change):
        raise DataLensSafetyError(
            "Existing uploads require the current ETag. New uploads cannot replace an existing object"
        )
    if not upload:
        if current is None:
            raise DataLensSafetyError("The requested bucket key is absent from the accessible inventory")
        size = current["size"]
    body = {"cloudEnvironmentId": env, "path": key}
    if upload:
        body.update(contentMd5=md5, size=str(size))
        maximum = int(account["storage"]["maxSize"])
        if maximum and size > maximum:
            raise DataLensSafetyError("The object alone exceeds the environment's storage limit")
    registry.validate(method, body)
    return (
        preview_result(
            runtime,
            change,
            evidence=[account, current, body],
            size=size,
            sha256=change.get("sha256"),
            current=current,
            overwrite=overwrite,
            permission_verified=verified,
            transferred=False,
            external_only=(upload and file is None) or size > runtime.config.max_response_bytes,
            required_authority=["allow_temporary_link"] + (["allow_overwrite"] if overwrite else []),
        ),
        body,
        file,
    )


def preview(runtime, **change):
    return _review(runtime, change)[0]


def _prune(runtime):
    now = time.time()
    for key in list(runtime.bucket_links):
        if runtime.bucket_links[key]["expiry"] <= now:
            runtime.bucket_links.pop(key, None)


def issue(runtime, change, provider_scope, preview_digest, operation_id=None, export_to_file=False, **grants):
    scope = check_scope(runtime, provider_scope)
    plan, body, _ = _review(runtime, change)
    authorized(plan, preview_digest, grants)
    if plan["external_only"] and not export_to_file:
        raise DataLensSafetyError("This link requires an explicitly requested private file for separate use")
    if export_to_file and plan["overwrite"]:
        raise DataLensSafetyError("A replacement must use a conditional upload inside the original process")
    api = storage(runtime)
    store = OperationStore()
    intent = {"preview": preview_digest, "external": export_to_file}
    key = fingerprint([change["environment_id"], change["path"]])
    with store.domain_claim(scope, operation_id, "storage_link", intent, targets=("storage-link:" + key,)) as (
        record,
        prior,
    ):
        if prior:
            return prior
        link_id = record["operation_id"]
        raw = api.create_upload_url(body) if change["action"] == "upload" else api.create_download_url(body)
        progress = {
            "transferred": False,
            "temporary": True,
            "external": export_to_file,
            "action": change["action"],
            "overwrite": plan["overwrite"],
        }
        store.finish_domain(record, progress, status="accepted", effect_outcome="accepted")
        try:
            _, _, expiry = signed_storage.validate(raw["url"], change["path"])
            extra = {}
            if export_to_file:
                extra["artifact"] = private_result(raw["url"].encode(), "url", scope)
            else:
                with runtime.bucket_lock:
                    _prune(runtime)
                    if len(runtime.bucket_links) >= 64:
                        raise DataLensSafetyError("Temporary storage link limit reached")
                    runtime.bucket_links[link_id] = {
                        "scope": scope,
                        "change": change,
                        "digest": preview_digest,
                        "expiry": expiry,
                        "url": raw["url"],
                    }
                progress["use_before_unix"] = int(expiry)
        except (OSError, DataLensSafetyError):
            return store.finish_domain(
                record,
                progress,
                status="inconclusive",
                next_action="A link was issued but could not be retained safely. Nothing was transferred",
            )
        return {**store.finish_domain(record, progress), **extra}


def transfer(runtime, link_operation_id, operation_id=None, allow_transfer=False, allow_overwrite=False):
    scope = runtime.config.scope_id()
    store = OperationStore()
    record = store.scoped(link_operation_id, scope, effect="storage_link")
    if (
        record["status"] != "completed"
        or not allow_transfer
        or (record["progress"]["overwrite"] and not allow_overwrite)
    ):
        raise DataLensSafetyError("Authorize this specific byte transfer and any replacement separately")
    with runtime.bucket_lock:
        _prune(runtime)
        link = runtime.bucket_links.get(link_operation_id)
    if not link or link["scope"] != scope:
        raise DataLensSafetyError("No unconsumed in-process link for this scope. Inspect existing transfer evidence")
    change = link["change"]
    plan, _, data = _review(runtime, change)
    check_preview(plan, link["digest"])
    upload = change["action"] == "upload"
    if plan["external_only"] or (upload and data is None):
        raise DataLensSafetyError("An external link cannot be used for an in-process transfer")
    env = change["environment_id"]
    path = change["path"]
    target = "bucket-object:" + fingerprint([env, path])
    with store.domain_claim(
        scope, operation_id, "storage_transfer", {"link": link_operation_id}, targets=(target,)
    ) as (receipt, prior):
        if prior:
            return prior
        with runtime.bucket_lock:
            if runtime.bucket_links.pop(link_operation_id, None) is not link or link["expiry"] <= time.time():
                raise DataLensSafetyError("The temporary link expired or was already consumed")
        content, etag = signed_storage.exchange(
            runtime, url=link["url"], path=path, expected_size=plan["size"], etag=change.get("expected_etag"), data=data
        )
        observed = data if upload else content
        sha = hashlib.sha256(observed).hexdigest()
        progress = {
            "link_operation_id": link_operation_id,
            "action": change["action"],
            "transferred": True,
            "bytes": len(observed),
            "sha256": sha,
            "etag": etag,
            "checksum_verified": False,
        }
        store.finish_domain(receipt, progress, status="accepted", effect_outcome="accepted")
        verified = change.get("sha256", sha) == sha
        if etag and "-" not in etag:
            verified = verified and signed_storage.checksum(observed)[1] == etag.lower()
        elif not upload and not change.get("sha256"):
            verified = False
        try:
            after = metadata(runtime, env, path)
            verified = verified and after["size"] == len(observed) and (upload or after == plan["current"])
        except (DataLensApiError, DataLensSafetyError, ValueError):
            verified = False
        if not verified:
            return store.finish_domain(
                receipt,
                progress,
                status="inconclusive",
                effect_outcome="unknown",
                next_action="The transfer was acknowledged but the checksum, version or size is unverified. Do not repeat automatically",
            )
        progress["checksum_verified"] = True
        extra = {}
        if not upload:
            try:
                extra["artifact"] = private_result(content, "bin", scope)
            except OSError:
                return store.finish_domain(
                    receipt,
                    progress,
                    status="inconclusive",
                    next_action="Download verified but private file unavailable",
                )
        return {**store.finish_domain(receipt, progress, verified=True), **extra}
