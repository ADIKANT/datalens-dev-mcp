"""Exact, bounded membership and dependency reads shared by structural actions and native transfer."""

from __future__ import annotations

import hashlib
import json

from datalens_dev_mcp.api.discovery import verified_enterprise_v3
from datalens_dev_mcp.api.errors import DataLensSafetyError, InputContractError
from datalens_dev_mcp.objects.navigation import collection_page, collections, folder_path, invalid, navigation


def fingerprint(value) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    ).hexdigest()


def _index(rows, key):
    result = {}
    for row in rows:
        identifier = row.get(key)
        if not identifier or identifier in result:
            raise invalid("Inventory returned missing or repeated IDs. Restart the inspection")
        result[identifier] = row
    return result


def _read(runtime, method, payload):
    result = runtime.api.read(method, payload)
    # Connected reads have already been validated against the installation. The
    # bundled SDK contract can differ from that response on a newer deployment.
    if not runtime.api.capabilities:
        runtime.api.operation_registry.validate_response(method, result, request=payload)
    return result


def structure(runtime, kind, identifier):
    if kind == "collection":
        return collections(runtime, "collection", collection_id=identifier, include_permissions=True)["collection"]
    if kind == "workbook":
        data = _read(runtime, "getWorkbook", {"workbookId": identifier, "includePermissionsInfo": True})
        if data["workbookId"] != identifier:
            raise invalid("Workbook identity mismatch")
        return data
    if kind in {"entry", "folder"}:
        result = navigation(runtime, "entries", ids=[identifier], include_permissions=True)
        if not result["complete"] or len(result["items"]) != 1:
            raise DataLensSafetyError("Folder entry is unavailable or hidden")
        row = result["items"][0]
        if row.get("isLocked") or not row.get("key"):
            raise DataLensSafetyError("Folder entry is locked or has no path")
        if kind == "folder" and row["scope"] != "folder":
            raise InputContractError("Delete folder requires an actual folder")
        return row
    raise InputContractError("Unsupported structural object")


def permission(row, required: str, *, api=None) -> None:
    if row.get("hidden", False) is not False:
        raise DataLensSafetyError("Hidden or unresolved inventory member")
    require_right(row.get("permissions"), required, enterprise_view=verified_enterprise_v3(getattr(api, "capabilities", None)))


def require_right(rights: dict | None, required: str, *, enterprise_view=False) -> None:
    if not isinstance(rights, dict) or rights.get(required) is not True:
        raise DataLensSafetyError("An explicit provider permission is required for " + required)
    # In a verified Enterprise v3 view contract the two grants can coexist.
    # Neither limitedView nor a role name supplies missing view or action rights.
    if enterprise_view:
        if rights.get("view") is True and type(rights.get("limitedView")) is bool:
            return
    elif rights.get("limitedView", False) is False:
        return
    raise DataLensSafetyError("A complete view and explicit provider permission are required for " + required)


def collection_members(runtime, collection_id, *, retain_workbooks=frozenset()):
    result, seen = [], set()
    options = {"collection_id": collection_id, "page_size": 200, "include_permissions": True}
    for _ in range(1000):
        page = collection_page(runtime.api, options, retain_workbooks=retain_workbooks)
        for item in page["items"]:
            parent = item["parentId"] if item["entity"] == "collection" else item["collectionId"]
            if parent != collection_id:
                raise invalid("Inventory escaped the requested collection")
            if verified_enterprise_v3(runtime.api.capabilities):
                permission(item, "view", api=runtime.api)
            result.append(item)
        if page["complete"]:
            result.sort(key=membership_key)
            if len(set(map(membership_key, result))) != len(result):
                raise invalid("Collection membership changed across pages")
            return result
        token = page["next_page_token"]
        if token in seen or not page["items"]:
            raise invalid("Incomplete collection inventory or page-token cycle")
        seen.add(token)
        options["page_token"] = token
    raise DataLensSafetyError("Incomplete collection inventory")


def membership_key(row):
    kind = row["entity"]
    return kind, row[kind + "Id"]


def destination(runtime, kind, parent_id, titles, *, exclude=()):
    """Check only the exact parent, including the root and inherited destination access."""
    if not titles or any(not name.strip() for name in titles):
        raise InputContractError("Each target needs a nonempty title")
    folded = {title.strip().casefold() for title in titles}
    if len(folded) != len(titles):
        raise InputContractError("Duplicate destination titles")
    if parent_id is None:
        permissions = collections(runtime, "root_permissions")
        permission(permissions, "create" + kind.title() + "InRoot")
        ancestors = []
    else:
        parent = structure(runtime, "collection", parent_id)
        permission(parent, "create" + kind.title(), api=runtime.api)
        if verified_enterprise_v3(runtime.api.capabilities):
            permission(parent, "browse", api=runtime.api)
        permissions = parent
        ancestors = collections(runtime, "breadcrumbs", collection_id=parent_id)["items"]
    if kind == "collection" and (parent_id in exclude or any(item["collectionId"] in exclude for item in ancestors)):
        raise DataLensSafetyError("Cannot move a collection into its own subtree")
    members = collection_members(runtime, parent_id)
    if any(
        row["title"].strip().casefold() in folded and not (row["entity"] == kind and membership_key(row)[1] in exclude)
        for row in members
    ):
        raise DataLensSafetyError("A destination object with this title already exists")
    return {
        "parent_id": parent_id,
        "permissions": permissions["permissions"],
        "ancestors": [row["collectionId"] for row in ancestors],
        "members": [membership_key(row) for row in members],
    }


def workbook_entries(runtime, workbook_id):
    items = []
    seen = set()
    for page in range(1000):
        raw = _read(
            runtime, "getWorkbookEntries",
            {"workbookId": workbook_id, "page": page, "pageSize": 200, "includePermissionsInfo": True},
        )
        for row in raw["entries"]:
            if (row["workbookId"] != workbook_id or row.get("isLocked")
                    or row.get("hidden", False) is not False):
                raise DataLensSafetyError("Hidden, locked or foreign workbook entry. Re-read the workbook")
            items.append(row)
        token = raw.get("nextPageToken")
        if not token:
            return _index(items, "entryId")
        if token in seen or not raw["entries"]:
            raise invalid("Unstable workbook pagination")
        seen.add(token)
    raise DataLensSafetyError("Incomplete workbook membership")


def directory_members(runtime, path):
    rows = []
    for page in range(1000):
        result = navigation(
            runtime, "directory", path=folder_path(runtime, path), page=page, page_size=200, include_permissions=True
        )
        for row in result["items"]:
            if row["isLocked"] or not row.get("key") or not row["key"].startswith(path):
                raise DataLensSafetyError("Locked or out-of-scope child in the folder")
            rows.append(row)
        if result["complete"]:
            return _index(rows, "entryId")
        if not result["items"]:
            raise invalid("Incomplete folder page")
    raise DataLensSafetyError("Incomplete folder inventory")


def reference_edges(runtime, ids, direction):
    """Use opaque relation cursors. Track both inbound consumers and outbound dependencies."""
    records = {}
    keys = sorted(set(ids))
    for offset in range(0, len(keys), 100):
        body = {"entryIds": keys[offset : offset + 100], "linkDirection": direction, "limit": 200}
        seen = set()
        for _ in range(1000):
            raw = _read(runtime, "getEntriesRelations", body)
            for row in raw["relations"]:
                value = {k: row[k] for k in ("entryId", "scope", "type", "workbookId", "collectionId")}
                if records.setdefault(row["entryId"], value) != value:
                    raise invalid("Conflicting dependencies in relation pages")
            token = raw.get("nextPageToken")
            if not token:
                break
            if token in seen:
                raise invalid("Relation continuation cycle")
            seen.add(token)
            body["pageToken"] = token
        else:
            raise DataLensSafetyError("Incomplete dependency graph")
    return [records[key] for key in sorted(records)]


def external_links(runtime, ids):
    ids = set(ids)
    return {
        kind: [edge for edge in reference_edges(runtime, ids, direction) if edge["entryId"] not in ids]
        for kind, direction in (("consumers", "to"), ("dependencies", "from"))
    }
