"""Scoped metadata views for operators with the installation's audit role."""

from datetime import datetime

from datalens_dev_mcp.api.audit import AUDITED_OBJECTS, AUDITED_PAGES
from datalens_dev_mcp.api.errors import InputContractError
from datalens_dev_mcp.objects.access import _mapped
from datalens_dev_mcp.objects.navigation import invalid

_FIELDS = (
    "entryId",
    "entry_id",
    "name",
    "key",
    "title",
    "scope",
    "type",
    "entity",
    "workbookId",
    "collectionId",
    "collection_id",
    "workbook_id",
    "parentId",
    "createdAt",
    "createdBy",
    "updatedAt",
    "updatedBy",
    "userId",
    "isDeleted",
    "parentFolderId",
    "savedId",
    "publishedId",
    "revId",
    "rev_id",
    "isSaved",
    "isPublished",
    "revision_id",
    "datasetId",
    "connectionId",
    "public",
    "hidden",
    "version",
    "id",
    "status",
    "tenantId",
)


def _meta(row):
    return {k: row[k] for k in _FIELDS if k in row and (row[k] is None or isinstance(row[k], (str, bool, int, float)))}


def _time(value):
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is not None:
            return stamp
    except ValueError:
        pass
    raise InputContractError("Use RFC 3339 timestamps with an explicit time zone")


def _updates(runtime, options):
    start = _time(options["start"])
    if "end" in options and _time(options["end"]) <= start:
        raise InputContractError("Audit end must be later than start")
    body = {
        wire: options[k]
        for k, wire in (("start", "from"), ("end", "to"), ("page_token", "pageToken"), ("page_size", "limit"))
        if k in options
    }
    page = runtime.api.read("getAuditEntriesUpdates", body)
    filters = {
        wire: set(options[key])
        for key, wire in (("entry_ids", "entryId"), ("collection_ids", "collectionId"), ("workbook_ids", "workbookId"))
        if key in options
    }
    items = [_meta(row) for row in page["entries"] if all(row.get(k) in values for k, values in filters.items())]
    token = page.get("nextPageToken")
    return {
        "ok": True,
        "items": items,
        "complete": not token,
        "next_page_token": token or None,
        "scope_filter": "local_per_page" if filters else "provider_interval",
        "audit_mode": False,
    }


def read(runtime, action, **options):
    if action == "updates":
        return _updates(runtime, options)
    if action == "user_permissions":
        ids = options["entry_ids"]
        return _mapped(
            runtime.api.read("getAuditEntryPermissionsForUser", {"userId": options["user_id"], "entryIds": ids}), ids
        )
    if options.pop("audit_mode", None) is not True:
        raise InputContractError("Entity metadata audit requires explicit audit_mode=true")
    if action in AUDITED_OBJECTS:
        method, field = AUDITED_OBJECTS[action]
        target = options["object_id"]
        body = {field: target}
        revision = options.get("revision_id")
        if revision:
            body["rev_id" if action in {"connection", "dataset"} else "revId"] = revision
        result = runtime.api.read(method, body, audit_mode=True)
        row = result.get("entry", result)
        if not isinstance(row, dict):
            raise invalid("Missing metadata response")
        info = _meta(row)
        found = next((info.get(k) for k in (field, "entryId", "entry_id", "id") if info.get(k)), None)
        observed = info.get("revId") or info.get("rev_id") or info.get("revision_id")
        if (found and found != target) or revision and observed and observed != revision:
            raise invalid("Mismatched audit identity")
        return {
            "ok": True,
            "audit_mode": True,
            "metadata": info,
            "identity_verified": found == target,
            "revision_verified": bool(revision and observed == revision),
        }
    method = AUDITED_PAGES[action]
    names = {
        "entry_ids": "entryIds" if action == "relations" else "ids",
        "page_token": "page" if action == "collection_content" else "pageToken",
        "page_size": "limit" if action == "relations" else "pageSize",
        "direction": "linkDirection",
        "entry_id": "entryId",
        "revision_ids": "revIds",
        "workbook_id": "workbookId",
        "collection_id": "collectionId",
        "page": "page",
    }
    body = {names[k]: v for k, v in options.items()}
    value = runtime.api.read(method, body, audit_mode=True)
    items = [
        _meta(row) for row in value[{"relations": "relations", "collection_content": "items"}.get(action, "entries")]
    ]
    if (
        action == "entries"
        and any(row.get("entryId") not in options["entry_ids"] for row in items)
        or action == "workbook_entries"
        and any(row.get("workbookId") != options["workbook_id"] for row in items)
        or action == "collection_content"
        and any(
            row.get("parentId" if row.get("entity") == "collection" else "collectionId") != options["collection_id"]
            for row in items
        )
        or action == "revisions"
        and options.get("revision_ids")
        and any(row.get("revId") not in options["revision_ids"] for row in items)
    ):
        raise invalid("Unexpected metadata outside the requested audit scope")
    token = value.get("nextPageToken")
    if token and token == options.get("page_token"):
        raise invalid("Audit page token repeated")
    numeric = (
        options.get("page", 0) + 1 if (action == "workbook_entries" and token) or value.get("hasNextPage") else None
    )
    return {
        "ok": True,
        "items": items,
        "audit_mode": True,
        "complete": not token and numeric is None,
        "next_page_token": token or None,
        "next_page": numeric,
    }
