"""A provider URL, a single byte transfer and an overwrite have separate authority."""

import base64
import hashlib
import io
import json
import ssl
from pathlib import Path

import pytest
from private_files import assert_private, permissions
from test_access_bindings import submit
from test_platform_environments import ready

from datalens_dev_mcp.operation_store import OperationStore

SOURCE = b"field,value\nx,12\n"
SHA = hashlib.sha256(SOURCE).hexdigest()
DIGEST = hashlib.md5(SOURCE, usedforsecurity=False).digest()
MD5 = base64.b64encode(DIGEST).decode()
DEST = {"path": "source/item.csv", "environment_id": "env"}
URL = "https://synthetic.storage.yandexcloud.net/source/item.csv?X-Amz-Signature=synthetic-signature"
TRANSFER = {"link_operation_id": "link", "operation_id": "bytes", "allow_transfer": True}


def objects(site, exists=False):
    ready(site)
    site.routes.update(
        listBucketObjects={"keys": [DEST["path"]] if exists else [], "nextPageToken": ""},
        getBucketObjectMetadata={"size": str(len(SOURCE)), "lastModified": {"seconds": "123"}},
        createBucketUploadUrl={"url": URL},
        createBucketDownloadUrl={"url": URL},
    )


def upload(site, tmp_path):
    path = tmp_path / "synthetic.csv"
    path.write_bytes(SOURCE)
    permissions(path, 0o600)
    return {**DEST, "action": "upload", "source_file": str(path), "sha256": SHA}


def link(site, change, **opts):
    plan = site.invoke("storage_preview", **change)
    assert plan["ok"], plan
    return submit(site, plan, "storage_link", operation_id="link", allow_temporary_link=True, **opts)


@pytest.fixture
def bucket(monkeypatch):
    requests = []
    state = {"status": 200, "data": b"", "etag": DIGEST.hex()}

    class Bucket:
        def __init__(self, host, *, timeout, context):
            assert host == "synthetic.storage.yandexcloud.net" and timeout > 0
            assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname

        def request(self, method, target, body, headers):
            requests.append((method, target, body, headers))
            if state.get("timeout"):
                raise TimeoutError("synthetic-signature")

        def getresponse(self):
            result = io.BytesIO(state["data"])
            result.status = state["status"]
            headers = {"ETag": '"' + state["etag"] + '"', "Content-Length": str(len(state["data"]))}
            result.getheader = lambda name, default=None: headers.get(name, default)
            return result

        def close(self):
            pass

    monkeypatch.setattr("http.client.HTTPSConnection", Bucket)
    return requests, state


def test_disabled_link_command_stops_before_bucket_access(installation, tmp_path, bucket):
    site = installation()
    objects(site)
    site.verify_export(["createBucketUploadUrl", "createBucketDownloadUrl", "getTenantDetails", "listBucketObjects"])
    for change in (upload(site, tmp_path), {**DEST, "action": "download", "sha256": SHA}):
        plan = site.invoke("storage_preview", **change)
        assert not plan["ok"] and plan["code"] == "provider_mcp_disabled"
        assert plan["dispatch_state"] == "not_dispatched" and "preview_digest" not in plan
    assert not site.calls and not bucket[0]


def test_upload_link_and_transfer_are_separate_and_scoped(installation, tmp_path, bucket):
    site = installation()
    objects(site)
    args = upload(site, tmp_path)
    requests, _ = bucket
    plan = site.invoke("storage_preview", **args)
    assert plan["size"] == len(SOURCE) and plan["sha256"] == SHA and not plan["overwrite"]
    assert not submit(site, plan, "storage_link")["ok"]
    generated = link(site, args)
    assert (
        not requests
        and generated["ok"]
        and not generated["transferred"]
        and "synthetic-signature" not in json.dumps(generated)
    )
    assert site.calls[-1] == (
        "createBucketUploadUrl",
        {"cloudEnvironmentId": "env", "path": DEST["path"], "contentMd5": MD5, "size": str(len(SOURCE))},
    )
    assert not site.invoke("storage_transfer", link_operation_id="link")["ok"]
    assert not requests
    result = site.invoke("storage_transfer", **TRANSFER)
    assert result["readback_verified"] and result["checksum_verified"] and result["bytes"] == len(SOURCE), result
    assert site.calls[-1][0] == "getBucketObjectMetadata"
    method, url, data, headers = requests[0]
    assert method == "PUT" and url.startswith("/source/item.csv?") and data == SOURCE
    assert headers["Content-MD5"] == MD5 and headers["If-None-Match"] == "*"
    assert not any(k.lower() in {"authorization", "x-dl-org-id", "cookie", "x-dl-api-version"} for k in headers)
    assert "synthetic-signature" not in json.dumps(
        [OperationStore().get("link"), OperationStore().get("bytes"), result]
    )
    assert not site.invoke("storage_transfer", **{**TRANSFER, "operation_id": "another"})["ok"] and len(requests) == 1


def test_download_uses_private_output(installation, bucket):
    site = installation()
    objects(site, exists=True)
    requests, state = bucket
    state["data"] = SOURCE
    change = {**DEST, "action": "download", "sha256": SHA}
    assert link(site, change)["ok"] and not requests
    result = site.invoke("storage_transfer", **TRANSFER)
    assert requests[0][0] == "GET" and requests[0][2] is None
    assert result["readback_verified"] and result["artifact"]["sha256"] == SHA, result
    target = Path(result["artifact"]["artifact_path"])
    assert_private(target)
    assert target.read_bytes() == SOURCE
    assert "synthetic-signature" not in json.dumps(result)
    target.unlink()
    target.parent.rmdir()


def test_no_overwrite_by_default_and_condition_bound_to_existing_etag(installation, tmp_path, bucket):
    site = installation()
    objects(site, True)
    change = upload(site, tmp_path)
    assert not site.invoke("storage_preview", **change)["ok"]
    change.update(expected_etag=DIGEST.hex())
    assert not link(site, change)["ok"]
    assert link(site, change, allow_overwrite=True)["ok"]
    assert not site.invoke("storage_transfer", **TRANSFER)["ok"]
    assert not bucket[0]
    assert site.invoke("storage_transfer", **TRANSFER, allow_overwrite=True)["readback_verified"]
    assert bucket[0][0][3]["If-Match"] == '"' + DIGEST.hex() + '"'


@pytest.mark.parametrize("what", ["redirect", "lost", "checksum", "changed", "scope", "profile", "expires", "remote"])
def test_invalid_link_transfer_evidence_never_allows_replay(installation, tmp_path, bucket, what):
    site = installation()
    objects(site)
    args = upload(site, tmp_path)
    req, state = bucket
    if what == "expires":
        site.routes["createBucketUploadUrl"]["url"] += "&X-Amz-Date=20000101T000000Z&X-Amz-Expires=1"
        assert not link(site, args)["ok"] and not req
        return
    assert link(site, args)["ok"]
    if what == "redirect":
        state["status"] = 307
    if what == "lost":
        state["timeout"] = True
    if what == "changed":
        Path(args["source_file"]).write_bytes(b"changed")
    if what == "remote":
        site.routes["listBucketObjects"]["keys"].append(DEST["path"])
    if what == "scope":
        site = installation("enterprise")
    if what == "profile":
        site.runtime.close()
    if what == "checksum":
        state["etag"] = "0" * 32
    result = site.invoke("storage_transfer", **TRANSFER)
    assert not result["ok"] and "synthetic-signature" not in json.dumps(result), result
    if what in ("changed", "scope", "profile", "remote"):
        assert not req
    else:
        assert not site.invoke("storage_transfer", **{**TRANSFER, "operation_id": "retry"})["ok"]
        assert len(req) == 1


@pytest.mark.parametrize(
    "bad",
    [
        "http://synthetic.storage.yandexcloud.net",
        "https://example.org",
        "https://storage.yandexcloud.net.evil.invalid",
        "https://user@storage.yandexcloud.net",
        "https://synthetic.storage.yandexcloud.net:8443",
    ],
)
def test_never_forward_bucket_data_to_untrusted_urls(installation, tmp_path, bucket, bad):
    site = installation()
    objects(site)
    site.routes["createBucketUploadUrl"]["url"] = bad + "/source/item.csv?X-Amz-Signature=synthetic-signature"
    result = link(site, upload(site, tmp_path))
    assert not result["ok"] and "synthetic-signature" not in json.dumps(result) and not bucket[0]


def test_external_link_and_checksum_contract(installation, tmp_path, bucket):
    site = installation()
    objects(site)
    args = {**DEST, "action": "upload", "size": len(SOURCE), "content_md5": MD5}
    assert not site.invoke("storage_preview", **{**args, "content_md5": "!" * 24})["ok"]
    file_args = upload(site, tmp_path)
    permissions(Path(file_args["source_file"]), 0o644)
    assert not site.invoke("storage_preview", **file_args)["ok"]
    assert not link(site, args)["ok"]
    result = link(site, args, export_to_file=True)
    assert result["ok"] and "synthetic-signature" not in json.dumps(result)
    target = Path(result["artifact"]["artifact_path"])
    assert_private(target)
    assert target.read_text() == URL
    assert not site.invoke("storage_transfer", **TRANSFER)["ok"] and not bucket[0]
    target.unlink()
    target.parent.rmdir()
