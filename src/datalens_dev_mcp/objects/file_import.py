"""Explicit Cloud file transfer and processing. No connection save is implied or dispatched."""
from pathlib import Path
from urllib.parse import urlsplit

from datalens_dev_mcp.api import signed_storage
from datalens_dev_mcp.api.errors import DataLensApiError, DataLensSafetyError, InputContractError, UncertainWriteError
from datalens_dev_mcp.api.evidence import contracts_for
from datalens_dev_mcp.api.private import check_portable, private_json, secure_delivery_url, upload_contents
from datalens_dev_mcp.api.vault import directory
from datalens_dev_mcp.objects.connection_files import inspect_schema
from datalens_dev_mcp.objects.inventory import fingerprint
from datalens_dev_mcp.objects.platform_access import authorized
from datalens_dev_mcp.objects.preview import check_scope, preview_result
from datalens_dev_mcp.operation_store import OperationStore

_METHODS = {
    "google_sheet": "addGoogleSheet", "yandex_document": "addYandexDocument",
    "refresh_google": "updateS3BasedConnectionData", "refresh_yandex": "updateS3BasedConnectionData",
    "upload": "downloadPresignedUrl", "settings": "applySourceSettings",
}
_DRIVE_HOSTS = {"disk.yandex.ru", "disk.yandex.com", "disk.360.yandex.ru", "yadi.sk", "docs.yandex.ru"}


def _link(value, hosts):
    if not secure_delivery_url(value) or urlsplit(value).hostname not in hosts or urlsplit(value).port not in (443, None):
        raise InputContractError("Use an HTTPS sharing link from the selected spreadsheet service")


def _sheet(runtime, change):
    action = change["action"]
    google = action in {"google_sheet", "refresh_google"}
    kind = "gsheets" if google else "yadocs"
    existing, alias = change.get("connection_id"), change.get("credential_handle")
    if existing and alias:
        raise InputContractError("Choose a connection ID or a private credential handle")
    payload = {"type": kind, "authorized": bool(existing or alias)}
    if existing:
        payload["connection_id"] = existing
    if alias:
        key = "refresh_token" if google else "oauth_token"
        auth = private_json(directory(runtime) / ("file-" + alias + ".json"), limit=65536)
        if (set(auth) != {"scope", "type", key} or auth["scope"] != runtime.config.scope_id()
                or auth["type"] != kind or not isinstance(auth[key], str) or not auth[key].strip()):
            raise DataLensSafetyError("Use credentials bound to this service and provider scope")
        payload[key] = auth[key]
    if action == "google_sheet":
        _link(change["url"], {"docs.google.com"})
        payload["url"] = change["url"]
    if not google:
        for doc in change.get("sources", [change]):
            if ("private_path" in doc) == ("public_link" in doc):
                raise InputContractError("Select exactly one public link or private path per Yandex document")
            if "private_path" in doc and not payload["authorized"]:
                raise DataLensSafetyError("A private document requires a connection ID or credential handle")
            if "public_link" in doc:
                _link(doc["public_link"], _DRIVE_HOSTS)
            if action == "yandex_document":
                payload.update({k: doc[k] for k in ("private_path", "public_link") if k in doc})
    if "sources" in change:
        if len({i["id"] for i in change["sources"]}) != len(change["sources"]):
            raise InputContractError("Refresh each source ID only once")
        payload["sources"] = change["sources"]
    return payload


def _review(runtime, change):
    action = change["action"]
    method = _METHODS[action]
    registry = contracts_for(runtime, method)
    poll = "getFileSourceStatus" if action == "settings" else "getFileStatus"
    contracts_for(runtime, poll)
    check_portable(change)
    required = ["allow_import"]
    state = [registry.get(method)["schema_digest"]]
    content = None
    if action == "settings":
        file_id, source_id = change["file_id"], change["source_id"]
        current = inspect_schema(runtime, file_id, source_id)
        state.append(current)
        request = {"fileId": file_id, "sourceId": source_id, "data_settings": change["data_settings"]}
        if "title" in change:
            request["title"] = change["title"]
        if current["title"] == change.get("title", current["title"]) and all(
                current["data_settings"].get(k) == v for k, v in change["data_settings"].items()):
            raise InputContractError("No source setting would change")
        for k in ("delimiter", "encoding"):
            if k in change["data_settings"] and change["data_settings"][k] not in current["options"]["data_settings"][k]:
                raise InputContractError("Choose an available delimiter or encoding for this source")
    elif action == "upload":
        contracts_for(runtime, "getPresignedUrl")
        filename = Path(change["source_file"]).name
        if Path(filename).suffix.lower() not in (".csv", ".xlsx"):
            raise InputContractError("Choose a private CSV or XLSX input")
        content = upload_contents(runtime, change)
        if not content:
            raise InputContractError("Choose a nonempty source file")
        required.append("allow_upload")
        request = {"filename": filename}
        registry.validate("getPresignedUrl", {})
    else:
        request = _sheet(runtime, change)
    if action != "upload":
        registry.validate(method, request)
    state.append(fingerprint(request))
    plan = preview_result(runtime, change, evidence=state, required_authority=required,
                          upload_bytes=len(content or b""), saves_connection=False,
                          next_check="source_status" if action == "settings" else "status")
    return plan, method, request, content


def preview(runtime, **change):
    return _review(runtime, change)[0]


def _accepted(change, reply):
    progress = {"connection_saved": False}
    if change["action"] == "settings":
        progress.update(file_id=change["file_id"], source_id=change["source_id"], next_check="source_status")
    elif "files" in reply:
        files = [{"file_id": f["file_id"], "source_ids": [s["source_id"] for s in f["sources"]]} for f in reply["files"]]
        pairs = [(f["file_id"], source) for f in files for source in f["source_ids"]]
        if (len(pairs) != len(change["sources"]) or len(set(pairs)) != len(pairs)
                or any(not f["file_id"] or not f["source_ids"] or not all(f["source_ids"]) for f in files)):
            raise UncertainWriteError("Verify each refreshed source before using this import")
        progress.update(files=files, next_check="status")
    elif reply.get("file_id"):
        progress.update(file_id=reply["file_id"], next_check="status")
    else:
        raise UncertainWriteError("The import response lacks a file ID. Inspect processing before continuing")
    return progress


def apply(runtime, change, provider_scope, preview_digest, operation_id=None, **grants):
    scope = check_scope(runtime, provider_scope)
    store = OperationStore()
    if prior := store.prior_domain_result(scope, operation_id, "connection_file", change):
        return prior
    plan, method, request, content = _review(runtime, change)
    authorized(plan, preview_digest, grants)
    target = (change["file_id"], change["source_id"]) if change["action"] == "settings" else change
    with store.domain_claim(scope, operation_id, "connection_file", change,
                            targets=("file:" + fingerprint(target),)) as (record, prior):
        if prior:
            return prior
        if content is not None:
            form = runtime.api.write("getPresignedUrl", {})
            request["key"] = form["fields"].get("key", "")
            runtime.capabilities.registry.validate(method, request)
            signed_storage.post_file(runtime, form, request["filename"], content)
            store.finish_domain(record, {"uploaded": True, "connection_saved": False}, status="uncertain",
                                effect_outcome="unknown", next_action="Upload accepted. Check processing before retrying.")
        try:
            reply = runtime.api.write(method, request)
            progress = _accepted(change, reply)
        except (DataLensApiError, DataLensSafetyError, InputContractError) as exc:
            if content is None:
                raise
            raise UncertainWriteError("The file was uploaded. Processing is unverified. Do not upload it again.",
                                      method=method, response_received=getattr(exc, "response_received", False)) from None
        return store.finish_domain(record, progress, status="accepted",
                                   next_action="Poll the indicated status until ready, then inspect the source schema. "
                                               "Connection persistence requires its own supported contract and review.")
