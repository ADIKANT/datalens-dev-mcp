"""Cloud file import contracts. No live HTTP, credential or spreadsheet is used."""
import hashlib
import json
from email.parser import BytesParser
from pathlib import Path
from types import SimpleNamespace

import pytest
from private_files import permissions
from test_access_bindings import submit

from datalens_dev_mcp.api.errors import DataLensApiError
from datalens_dev_mcp.operation_store import OperationStore

_TARGET = {"file_id": "file", "source_id": "source"}
_ROWS = b"month,volume\n12,99\n"
_URL = "https://bucket.storage.yandexcloud.net/"
_FIELDS = {"key": "uploads/data", "policy": "private-policy", "x-amz-signature": "private-signature"}


def _site(installation, **options):
    site = installation(**options)
    schema = site.sample("updateFileSource")
    schema["file_id"] = "file"
    schema["source"].update(source_id="source", is_valid=True, preview=[["sensitive row"]])
    site.routes.update(
        getFileStatus={"file_id": "file", "status": "ready"},
        getFileSources={"file_id": "file", "sources": [{"source_id": "source", "title": "Source", "is_applicable": True}]},
        getFileSourceStatus={**_TARGET, "status": "in_progress"},
        updateFileSource=schema, applySourceSettings={},
        getPresignedUrl={"url": _URL, "fields": _FIELDS.copy()},
        downloadPresignedUrl={"file_id": "file", "title": "Data"},
    )
    return site


def _start(site, plan, **kwargs):
    assert plan["ok"] and not plan["saves_connection"], plan
    return submit(site, plan, "connection_file_apply", allow_import=True, **kwargs)


def test_inspect_and_reprocess_without_implying_connection_save(installation):
    site = _site(installation)
    assert site.invoke("connection_file", action="status", file_id="file")["ready"]
    assert site.invoke("connection_file", action="sources", file_id="file")["sources"][0]["is_applicable"]
    schema = site.invoke("connection_file", action="schema", **_TARGET,
                         column_types=[{"name": "synthetic", "user_type": "date"}])
    assert schema["valid"] and schema["overrides_verified"] and "sensitive row" not in str(schema), schema
    assert site.calls[-1][1] == {"fileId": "file", "sourceId": "source",
                                 "column_types": [{"name": "synthetic", "user_type": "date"}]}
    assert site.invoke("connection_file", action="schema", **_TARGET, sample_rows=1)["rows"] == [["sensitive row"]]
    settings = {"delimiter": "comma", "first_line_is_header": True}
    plan = site.invoke("connection_file_preview", action="settings", **_TARGET, data_settings=settings)
    assert not submit(site, plan, "connection_file_apply", allow_import=False)["ok"]
    result = _start(site, plan)
    assert result["status"] == "accepted" and not result["readback_verified"] and not result["connection_saved"]
    assert site.calls[-1] == ("applySourceSettings", {"fileId": "file", "sourceId": "source", "data_settings": settings})
    assert site.invoke("connection_file", action=result["next_check"], **_TARGET)["status"] == "in_progress"
    site.routes["getFileSourceStatus"]["source_id"] = "wrong"
    assert not site.invoke("connection_file", action="source_status", **_TARGET)["ok"]
    site.routes["updateFileSource"]["source"]["raw_schema"][0]["name"] = "password"
    assert not site.invoke("connection_file", action="schema", **_TARGET, sample_rows=1)["ok"]
    assert not any(m.endswith("Connection") for m, _ in site.calls)


def test_errors_and_other_files_stay_out_of_sample(installation):
    site = _site(installation)
    site.routes["getFileStatus"].update(
        status="failed", errors=[{"code": "bad", "level": "error", "message": "private details",
                                  "details": {"token": "private token", "row": 1, "column": 2}}])
    answer = site.invoke("connection_file", action="status", file_id="file")
    assert answer["status"] == "failed" and answer["issues"] == 1 and "private" not in str(answer)
    assert not site.invoke("connection_file", action="sources", file_id="file")["ok"]
    assert not site.invoke("connection_file", action="schema", **_TARGET)["ok"]
    assert not site.invoke("connection_file", action="status", file_id="other")["ok"]
    assert all(m == "getFileStatus" for m, _ in site.calls)


def test_a_ready_file_can_have_a_failed_sheet_and_an_independent_valid_sheet(installation):
    site = _site(installation)
    site.routes["getFileSources"]["sources"].append(
        {"source_id": "other", "title": "Another sheet", "is_applicable": True, "error": {"code": "private-error"}})
    bad = {"file_id": "file", "source_id": "other"}
    error = site.invoke("connection_file", action="schema", **bad)
    assert not error["ok"] and "private-error" not in str(error)
    assert not any(method == "updateFileSource" for method, _ in site.calls)
    assert site.invoke("connection_file", action="schema", **_TARGET)["valid"]
    row = site.routes["updateFileSource"]["source"]
    row.update(is_valid=False, preview=[["not validated"]])
    assert not site.invoke("connection_file", action="schema", sample_rows=1, **_TARGET)["ok"]
    assert not site.invoke("connection_file", action="schema", **_TARGET)["valid"]


def _upload(site, tmp_path):
    path = tmp_path / "example.csv"
    path.write_bytes(_ROWS)
    permissions(path, 0o600)
    return site.invoke("connection_file_preview", action="upload", source_file=str(path),
                       sha256=hashlib.sha256(_ROWS).hexdigest())


@pytest.mark.parametrize("interruption", [None, "processing", "redirect"])
def test_private_signed_post_file_last_separate_processing_and_no_replay(installation, tmp_path, monkeypatch, interruption):
    site = _site(installation)
    calls = []

    class Storage:
        def __init__(self, host, timeout, context):
            assert host == "bucket.storage.yandexcloud.net" and timeout > 0 and context.check_hostname

        def request(self, verb, path, body, headers):
            assert verb == "POST" and path == "/"
            assert set(headers) == {"Content-Length", "Content-Type"} and int(headers["Content-Length"]) == len(body)
            parts = BytesParser().parsebytes(b"Content-Type: " + headers["Content-Type"].encode() + b"\r\n\r\n" + body)
            fields = [(part.get_param("name", header="content-disposition"), part.get_payload(decode=True))
                      for part in parts.get_payload()]
            assert fields == [(k, v.encode()) for k, v in _FIELDS.items()] + [("file", _ROWS)]
            calls.append(verb)

        def getresponse(self):
            return SimpleNamespace(status=307 if interruption == "redirect" else 204)

        def close(self):
            pass

    monkeypatch.setattr("datalens_dev_mcp.api.signed_storage.http.client.HTTPSConnection", Storage)
    if interruption == "processing":
        site.routes["downloadPresignedUrl"] = DataLensApiError("unconfirmed", http_status=500, response_received=True)
    plan = _upload(site, tmp_path)
    assert not _start(site, plan)["ok"] and not site.calls
    options = {"allow_upload": True, "operation_id": "transfer"}
    result = _start(site, plan, **options)
    if interruption:
        assert not result["ok"], result
        assert OperationStore().get("transfer")["status"] == "uncertain"
    else:
        assert result["file_id"] == "file" and result["status"] == "accepted"
        assert {"getPresignedUrl", "downloadPresignedUrl"} <= site.validated
    if interruption != "redirect":
        assert site.calls[-1] == ("downloadPresignedUrl", {"key": _FIELDS["key"], "filename": "example.csv"})
    else:
        assert [m for m, _ in site.calls] == ["getPresignedUrl"]
    assert _start(site, plan, **options)["reused_receipt"] and calls == ["POST"]
    for secret in [_URL, *_FIELDS.values(), "example.csv"]:
        assert secret not in str(result) + str(OperationStore().get("transfer"))


def test_form_scope_and_bytes_checked_before_transfer(installation, tmp_path, monkeypatch):
    site = _site(installation)
    monkeypatch.setattr("datalens_dev_mcp.api.signed_storage.http.client.HTTPSConnection",
                        lambda *a, **kw: pytest.fail("unexpected transfer"))
    plan = _upload(site, tmp_path)
    path = Path(plan["change"]["source_file"])
    path.write_bytes(b"new")
    assert not _start(site, plan, allow_upload=True)["ok"] and not site.calls
    path.write_bytes(_ROWS)
    site.routes["getPresignedUrl"]["url"] = "https://storage.yandexcloud.net.invalid/"
    assert not _start(site, plan, allow_upload=True)["ok"]
    assert [m for m, _ in site.calls] == ["getPresignedUrl"]


def test_private_document_access_is_bound_to_profile_and_service(installation, tmp_path):
    private = tmp_path / "auth"
    private.mkdir()
    permissions(private, 0o700)
    site = _site(installation, secret_dir=str(private))
    path = private / "file-import.json"
    auth = {"scope": "other", "type": "yadocs", "oauth_token": "synthetic-private-value"}
    path.write_text(json.dumps(auth))
    permissions(path, 0o600)
    args = {"action": "yandex_document", "private_path": "/example", "credential_handle": "import"}
    for override in ({"public_link": "https://disk.yandex.ru/d/sheet"}, {"connection_id": "a" * 13}, {}):
        assert not site.invoke("connection_file_preview", **{**args, **override})["ok"]
    assert not site.invoke("connection_file_preview", action="yandex_document", private_path="/example")["ok"]
    assert not site.invoke("connection_file_preview", action="google_sheet", url="https://docs.google.com.invalid/")["ok"]
    assert not site.calls
    auth["scope"] = site.config.scope_id()
    path.write_text(json.dumps(auth))

    def add(body):
        assert body == {"type": "yadocs", "authorized": True, "private_path": "/example",
                        "oauth_token": "synthetic-private-value"}
        return {"file_id": "doc", "title": "source"}

    site.routes["addYandexDocument"] = add
    plan = site.invoke("connection_file_preview", **args)
    result = _start(site, plan, operation_id="import")
    assert result["file_id"] == "doc" and result["next_check"] == "status", result
    assert "synthetic-private-value" not in str(plan) + str(result) + str(OperationStore().get("import"))
    assert not site.invoke("connection_file_preview", action="google_sheet",
                           url="https://docs.google.com/spreadsheets/d/x", credential_handle="import")["ok"]


def test_authorized_google_and_refresh_both_sheet_types_do_not_save_connections(installation):
    site = _site(installation)
    url = "https://docs.google.com/spreadsheets/d/sample/edit"
    site.routes["addGoogleSheet"] = {"file_id": "sheet", "title": "a"}
    plan = site.invoke("connection_file_preview", action="google_sheet", url=url, connection_id="a" * 13)
    assert _start(site, plan)["file_id"] == "sheet"
    assert site.calls[-1] == ("addGoogleSheet", {"type": "gsheets", "url": url, "connection_id": "a"*13,
                                                "authorized": True})
    base = {"id": "old", "first_line_is_header": True, "title": "Example"}
    for action, kind, detail in (("refresh_google", "gsheets", {"sheet_id": 0, "spreadsheet_id": "id"}),
                                 ("refresh_yandex", "yadocs", {"sheet_id": "id", "public_link": "https://yadi.sk/d/doc"})):
        source = {**base, **detail}
        site.routes["updateS3BasedConnectionData"] = {"files": [{"file_id": "file", "sources": [{"source_id": "new"}]}]}
        result = _start(site, site.invoke("connection_file_preview", action=action, sources=[source]))
        assert result["files"] == [{"file_id": "file", "source_ids": ["new"]}] and not result["connection_saved"]
        assert site.calls[-1] == ("updateS3BasedConnectionData", {"sources": [source], "type": kind, "authorized": False})
    assert not any(m == "updateConnection" for m, _ in site.calls)
    for edition, version in (("yacloud", "2"), ("enterprise", "3")):
        other = installation(edition, api_version=version)
        assert not other.invoke("connection_file_preview", action="google_sheet", url=url)["ok"] and not other.calls
