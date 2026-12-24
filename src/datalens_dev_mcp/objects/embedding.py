"""Scope embed configuration and protected link generation to the verified workbook."""

import time
from contextlib import nullcontext
from urllib.parse import quote

import jwt

from datalens_dev_mcp.api import vault
from datalens_dev_mcp.api.discovery import unavailable
from datalens_dev_mcp.api.errors import DataLensApiError, DataLensSafetyError, InputContractError, UncertainWriteError
from datalens_dev_mcp.api.evidence import private_result
from datalens_dev_mcp.objects.access import effective
from datalens_dev_mcp.objects.inventory import reference_edges, require_right, workbook_entries
from datalens_dev_mcp.objects.navigation import invalid
from datalens_dev_mcp.objects.preview import check_preview, check_scope, preview_result
from datalens_dev_mcp.objects.read import ObjectReadService
from datalens_dev_mcp.operation_store import OperationStore

_METHOD = {
    "create": "createEmbed",
    "update": "updateEmbed",
    "delete": "deleteEmbed",
    "create_secret": "createEmbeddingSecret",
    "delete_secret": "deleteEmbeddingSecret",
}
_FIELDS = {
    "secret_id": "embeddingSecretId",
    "title": "title",
    "public_params_mode": "publicParamsMode",
    "dependency_ids": "depsIds",
    "private_params": "privateParams",
    "unsigned_params": "unsignedParams",
}
_SECRET_FIELDS = ("embeddingSecretId", "workbookId", "title", "createdAt", "updatedAt", "createdBy", "updatedBy")


def _secret(row):
    return {k: row[k] for k in _SECRET_FIELDS if k in row}


def read(runtime, action, **options):
    if action == "list":
        target = options["entry_id"]
        rows = runtime.api.read("listEmbeds", {"entryId": target})
        if any(r["entryId"] != target for r in rows) or len({r["embedId"] for r in rows}) != len(rows):
            raise invalid("Embeddings do not match the selected entry")
        allowed = (
            *_FIELDS.values(),
            "embedId",
            "entryId",
            "settings",
            "createdAt",
            "updatedAt",
            "createdBy",
            "updatedBy",
        )
        return {"ok": True, "items": [{k: r[k] for k in allowed} for r in rows], "complete": True}
    if action == "secrets":
        book = options["workbook_id"]
        rows = runtime.api.read("listEmbeddingSecrets", {"workbookId": book})
        if any(r["workbookId"] != book for r in rows) or len({r["embeddingSecretId"] for r in rows}) != len(rows):
            raise invalid("Embedding keys do not match the workbook")
        return {"ok": True, "items": [_secret(row) for row in rows], "complete": True}
    key = options["secret_id"]
    meta = runtime.api.read("getEmbeddingSecret", {"embeddingSecretId": key})
    if meta["embeddingSecretId"] != key:
        raise invalid("Unexpected embedding key identity")
    return {"ok": True, "secret": _secret(meta)}


def _key(runtime, secret, book):
    key = read(runtime, "secret", secret_id=secret)["secret"]
    if key["workbookId"] != book:
        raise DataLensSafetyError("The selected key belongs to a different workbook")
    return key


def _target(runtime, workbook_id, entry_id, *, embed=True):
    if embed:
        require_right(effective(runtime, "workbook", workbook_id), "embed")
    row = workbook_entries(runtime, workbook_id).get(entry_id)
    if not row or row["scope"] not in {"dash", "widget"} or row.get("mirrored") or not row.get("publishedId"):
        raise DataLensSafetyError("Verify a published chart or dashboard in the exact workbook")
    return row


def _embed(runtime, entry_id, embed_id):
    rows = read(runtime, "list", entry_id=entry_id)["items"]
    current = next((v for v in rows if v["embedId"] == embed_id), None)
    if not current:
        raise DataLensSafetyError("Embedding is unavailable on the selected entry")
    return current


def _review_key(runtime, change):
    book = change["workbook_id"]
    creating = change["action"] == "create_secret"
    if creating:
        vault.directory(runtime)
    require_right(effective(runtime, "workbook", book), "embed")
    secrets = read(runtime, "secrets", workbook_id=book)["items"]
    if creating:
        if any(row["title"] == change["title"] for row in secrets):
            raise DataLensSafetyError("An embedding key with this title already exists")
        return preview_result(runtime, change, evidence=secrets, one_time_secret=True, storage_ready=True), {
            "workbookId": book,
            "title": change["title"],
        }
    key = change["secret_id"]
    current = _key(runtime, key, book)
    if current not in secrets:
        raise DataLensSafetyError("Embedding key not present in the selected workbook inventory")
    entries = workbook_entries(runtime, book)
    consumers = {}
    for k, row in entries.items():
        if row["scope"] in {"dash", "widget"}:
            links = read(runtime, "list", entry_id=k)["items"]
            if any(v["embeddingSecretId"] == key for v in links):
                raise DataLensSafetyError("This key still signs active embedding configurations")
            consumers[k] = sorted(v["embedId"] for v in links)
    return preview_result(
        runtime,
        change,
        evidence=[current, consumers],
        confirmed_delete=key,
        affected_embeds=[],
        local_key_retained=True,
    ), {"embeddingSecretId": key}


def _review_config(runtime, change):
    action = change["action"]
    book, entry = change["workbook_id"], change["entry_id"]
    target = _target(runtime, book, entry)
    current = {}
    if action != "create":
        current = _embed(runtime, entry, change["embed_id"])
    elif any(row["title"] == change["title"] for row in read(runtime, "list", entry_id=entry)["items"]):
        raise DataLensSafetyError("An embedding with this title already exists for this entry")
    if action == "delete":
        return preview_result(
            runtime,
            change,
            evidence=[current, target["publishedId"]],
            confirmed_delete=change["embed_id"],
            current=current,
        ), {"embedId": change["embed_id"]}
    body = {wire: change[key] if key in change else current[wire] for key, wire in _FIELDS.items()}
    settings = dict(current.get("settings", {}))
    if "enable_export" in change:
        settings["enableExport"] = change["enable_export"]
    body["settings"] = settings
    if set(body["privateParams"]) & set(body["unsignedParams"]):
        raise InputContractError("Do not expose protected parameters as unsigned parameters")
    key = _key(runtime, body["embeddingSecretId"], book)
    deps = reference_edges(runtime, [entry], "from")
    if not set(body["depsIds"]) <= {k["entryId"] for k in deps}:
        raise DataLensSafetyError("Review each selected dependency against the entry's real relations")
    if action == "create":
        body["entryId"] = entry
    else:
        body["embedId"] = change["embed_id"]
        if all(current[k] == value for k, value in body.items()):
            raise InputContractError("No effective change to this embedding")
    return preview_result(
        runtime,
        change,
        evidence=[current, body, deps, key, target["publishedId"]],
        current=current,
        proposed=body,
        dependencies=deps,
        allows_export=settings.get("enableExport"),
        protected_parameters=body["privateParams"],
    ), body


def _review(runtime, change):
    method = _METHOD[change["action"]]
    if runtime.api.capabilities:
        runtime.api.capabilities.require(method)
    reviewer = _review_key if change["action"].endswith("_secret") else _review_config
    plan, body = reviewer(runtime, change)
    runtime.api.operation_registry.validate(method, body)
    return plan, method, body


def preview(runtime, **change):
    return _review(runtime, change)[0]


def _verify(runtime, change, state, body):
    action = change["action"]
    if action == "create_secret":
        row = _key(runtime, state["secret_id"], change["workbook_id"])
        return row["title"] == body["title"] and state["key_saved"]
    if action == "delete_secret":
        return not any(
            r["embeddingSecretId"] == body["embeddingSecretId"]
            for r in read(runtime, "secrets", workbook_id=change["workbook_id"])["items"]
        )
    if action == "delete":
        return not any(
            r["embedId"] == body["embedId"] for r in read(runtime, "list", entry_id=change["entry_id"])["items"]
        )
    row = _embed(runtime, change["entry_id"], state["embed_id"])
    return all(row[k] == v for k, v in body.items())


def apply(runtime, change, provider_scope, preview_digest, operation_id=None, confirmed_delete=None):
    scope = check_scope(runtime, provider_scope)
    review, method, body = _review(runtime, change)
    check_preview(review, preview_digest)
    if review.get("confirmed_delete") != confirmed_delete:
        raise DataLensSafetyError("Repeat the exact reviewed deletion ID")
    store = OperationStore()
    book = change["workbook_id"]
    action = change["action"]
    creating_key = action == "create_secret"
    with store.domain_claim(scope, operation_id, "embedding", change, targets=("embeds:" + book,)) as (record, prior):
        if prior:
            return prior
        with vault.reserve(runtime) if creating_key else nullcontext() as save_key:
            answer = runtime.api.write(method, body)
            if creating_key:
                key = answer["embeddingSecretId"]
                state = {"key_saved": False, "secret_id": key}
                try:
                    handle = save_key(key, book, answer.pop("privateKey"))
                except (OSError, ValueError, TypeError, KeyError):
                    return store.finish_domain(
                        record,
                        state,
                        status="inconclusive",
                        next_action="One-time key delivery failed after creation. Check private storage and the exact key. Never recreate automatically",
                    )
                state.update(key_handle=handle, key_saved=True)
            elif action == "delete_secret":
                state = {"secret_id": answer["embeddingSecretId"]}
            else:
                state = {"embed_id": answer["embedId"]}
            if any(answer.get(k) != body[k] for k in ("entryId", "embedId", "embeddingSecretId") if k in body):
                raise UncertainWriteError("Unexpected embedding identity in provider acknowledgment", method=method)
            store.finish_domain(record, state, status="accepted")
        try:
            ok = _verify(runtime, change, state, body)
        except (DataLensApiError, DataLensSafetyError, KeyError, ValueError, TypeError):
            ok = False
        if not ok:
            return store.finish_domain(
                record,
                state,
                status="inconclusive",
                next_action="Recheck the authorized workbook and key or embedding ID. No replay",
            )
        return store.finish_domain(record, state, verified=True)


def url(runtime, action, entry_id, workbook_id, embed_id=None, key_handle=None, params=None, ttl_seconds=360):
    cloud = runtime.config.installation == "yacloud"
    base = "https://datalens.ru" if cloud else runtime.config.base_url
    if action == "signed":
        secret, key = vault.load_key(runtime, key_handle, workbook_id)
    elif (action == "public") != cloud:
        raise unavailable("not_available_in_installation", "Choose a link mode for the selected edition")
    row = _target(runtime, workbook_id, entry_id, embed=action == "signed")
    if entry_id in {".", ".."} or any(c in entry_id for c in "/?#\\"):
        raise InputContractError("Embedding requires an exact provider entry ID")
    if action == "corporate":
        return {
            "ok": True,
            "url": base + "/preview/" + quote(entry_id, safe="") + "?_embedded=1",
            "requires_session": True,
            "shared_cookie_domain_required": True,
            "browser_verified": False,
        }
    dash = row["scope"] == "dash"
    if action == "public":
        reader = ObjectReadService(api=runtime.api, sdk=runtime.sdk)
        obj = reader.object_get("dashboard" if dash else "chart", entry_id, branch="published")["object"]
        public = obj.get("entry", obj).get("public")
        if public is not True:
            raise DataLensSafetyError("Public access is not positively verified. No access settings were changed")
        return {"ok": True, "url": base + "/" + quote(entry_id, safe="") + "?_embedded=1", "browser_verified": False}
    current = _embed(runtime, entry_id, embed_id)
    if current["embeddingSecretId"] != secret:
        raise DataLensSafetyError("The local key is not selected for this embedding")
    _key(runtime, secret, workbook_id)
    if set(params or {}) != set(current["privateParams"]):
        raise InputContractError("Supply exactly the protected parameters configured by the embedding")
    now = int(time.time())
    claims = {
        "embedId": embed_id,
        "iat": now,
        "exp": now + ttl_seconds,
        "dlEmbedService": ("YC" if cloud else "ENTERPRISE") + "_DATALENS_EMBEDDING_SERVICE_MARK",
    }
    if params:
        claims["params"] = params
    try:
        token = jwt.encode(claims, key, algorithm="PS256")
    except (ValueError, TypeError, jwt.PyJWTError):
        raise DataLensSafetyError("Cannot sign with the selected local embedding key") from None
    if len(token.encode()) > 30 * 1024:
        raise InputContractError("Embedding JWT exceeds 30 KB. Reduce protected parameter values")
    link = base + "/embeds/" + ("dash" if dash else "chart") + "#dl_embed_token=" + token
    return {
        "ok": True,
        **private_result(link.encode(), "txt", runtime.config.scope_id()),
        "temporary": True,
        "expires_at": claims["exp"],
        "browser_verified": False,
    }
