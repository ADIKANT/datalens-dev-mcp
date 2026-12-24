"""Preview and apply narrowly scoped collection, workbook and folder changes."""

from __future__ import annotations

from datalens_dev_mcp.api.discovery import unavailable
from datalens_dev_mcp.api.errors import DataLensApiError, DataLensSafetyError, InputContractError, UncertainWriteError
from datalens_dev_mcp.objects.inventory import (
    collection_members,
    destination,
    directory_members,
    external_links,
    fingerprint,
    membership_key,
    permission,
    structure,
    workbook_entries,
)
from datalens_dev_mcp.objects.navigation import collections, folder_path, navigation
from datalens_dev_mcp.operation_store import OperationStore

# Singular operations use the SDK when it returns the full document. Batch operations
# and APIs where the SDK discards the deletion set retain their typed response here.
_METHODS = {
    "create_collection": "createCollection",
    "update_collection": "updateCollection",
    "move_collection": "moveCollection",
    "move_collections": "moveCollections",
    "delete_collection": "deleteCollection",
    "delete_collections": "deleteCollections",
    "create_workbook": "createWorkbook",
    "update_workbook": "updateWorkbook",
    "move_workbook": "moveWorkbook",
    "move_workbooks": "moveWorkbooks",
    "delete_workbook": "deleteWorkbook",
    "delete_workbooks": "deleteWorkbooks",
    "create_folder": "createFolder",
    "move_entry": "moveFolderEntry",
    "delete_folder": "deleteFolder",
}
_SDK = {
    "create_collection",
    "move_collection",
    "update_collection",
    "create_workbook",
    "move_workbook",
    "delete_workbook",
    "update_workbook",
}
_FIELDS = {
    "collection_id": "collectionId",
    "collection_ids": "collectionIds",
    "parent_id": "parentId",
    "workbook_id": "workbookId",
    "workbook_ids": "workbookIds",
    "folder_id": "folderId",
    "entry_id": "entryId",
    "name": "name",
    "key": "key",
    "destination": "destination",
    "title": "title",
    "description": "description",
}


def _tree(runtime, roots, *, descend=True):
    """Expand only children of authorized roots. Never traverse into external consumers."""
    observed, queue = {}, list(roots)
    while queue:
        kind, identifier = queue.pop()
        if (kind, identifier) in observed:
            raise DataLensSafetyError("Overlapping selected subtrees or cyclic containment")
        if len(observed) >= 10000:
            raise DataLensSafetyError("Membership exceeds the bounded structural review. Narrow the change")
        row = structure(runtime, kind, identifier)
        observed[kind, identifier] = row
        if not descend:
            continue
        if kind == "collection":
            permission(row, "browse", api=runtime.api)
            for child in collection_members(runtime, identifier):
                child_kind, key = membership_key(child)
                if child_kind == "entry":
                    observed["entry", key] = child
                else:
                    queue.append((child_kind, key))
        elif kind == "workbook":
            permission(row, "view", api=runtime.api)
            if row.get("status", "active") != "active":
                raise DataLensSafetyError("Workbook is not active")
            for key, member in workbook_entries(runtime, identifier).items():
                observed["entry", key] = member
        elif row["scope"] == "folder":
            path = row["key"].rstrip("/") + "/"
            for key, child in directory_members(runtime, path).items():
                if child["scope"] == "folder":
                    queue.append(("folder", key))
                else:
                    observed["entry", key] = child
    return observed


def _folder_destination(runtime, change, current):
    if change["action"] == "create_folder":
        key = folder_path(runtime, change["key"]).rstrip("/")
        parent, sep, name = key.rpartition("/")
        parent += sep
    else:
        parent = folder_path(runtime, change["destination"]).rstrip("/") + "/"
        name = change.get("name") or current["key"].rstrip("/").split("/")[-1]
        if current["scope"] == "folder" and parent.startswith(current["key"].rstrip("/") + "/"):
            raise InputContractError("Cannot move a folder under itself")
        if current.get("workbookId") or current.get("collectionId"):
            raise InputContractError("Only folder entries can use this move operation")
    if "/" in name or not name.strip() or name in {".", ".."}:
        raise InputContractError("Destination requires a single, nonempty item name")
    entries = directory_members(runtime, parent)
    if any(row["name"].casefold() == name.casefold() for row in entries.values()):
        raise DataLensSafetyError("Destination folder already contains this name")
    return {"key": parent + name, "members": sorted(entries)}


def _identity(key):
    return {"object_type": key[0], "object_id": key[1]}


def _roots(change):
    action, target = change["action"].split("_")
    if action == "create":
        return []
    if target.endswith("s"):
        return [(target[:-1], key) for key in change[target[:-1] + "_ids"]]
    return [(target, change[target + "_id"])]


def _snapshot(observed):
    return {kind + ":" + key: row for (kind, key), row in observed.items()}


def _inspect(runtime, change):
    action = change["action"]
    if action not in _METHODS:
        raise InputContractError("Unsupported structural change")
    body = {_FIELDS[k]: v for k, v in change.items() if k in _FIELDS}
    method = _METHODS[action]
    if runtime.api.capabilities:
        runtime.api.capabilities.require(method)
    runtime.api.operation_registry.validate(method, body)
    verb, kind = action.split("_")
    kind = kind.removesuffix("s")
    if verb == "update" and not {"title", "description"}.intersection(body):
        raise InputContractError("Supply the new title or description")
    roots = _roots(change)
    observed = _tree(runtime, roots, descend=verb in {"move", "delete"})
    for root in roots:
        row = observed[root]
        right = ("admin" if verb == "delete" else "edit") if kind in {"folder", "entry"} else verb
        permission(row, right, api=runtime.api if kind in {"workbook", "collection"} else None)
    if len(observed) > 10000:
        raise DataLensSafetyError("Narrow the structural change to review all affected objects")
    keep = [(item["object_type"], item["object_id"]) for item in change.get("preserve", [])]
    if {key for _, key in keep} & {key for _, key in observed}:
        raise DataLensSafetyError("A preserved object is inside the affected tree")
    preserved = _tree(runtime, keep)
    if preserved.keys() & observed.keys():
        raise DataLensSafetyError("The requested preserve and change subtrees overlap")
    dest = {}
    if verb in {"create", "move"}:
        if kind in {"collection", "workbook"}:
            parent = body["parentId" if kind == "collection" else "collectionId"]
            titles = [body["title"]] if "title" in body else [observed[k]["title"] for k in roots]
            dest = destination(runtime, kind, parent, titles, exclude=[key for _, key in roots])
        else:
            dest = _folder_destination(runtime, change, observed[roots[0]] if roots else None)
    elif verb == "update" and "title" in body:
        current = observed[roots[0]]
        parent = current["parentId" if kind == "collection" else "collectionId"]
        if any(
            row["title"].casefold() == body["title"].casefold() and membership_key(row) != roots[0]
            for row in collection_members(runtime, parent)
        ):
            raise DataLensSafetyError("A sibling with this name already exists")
    ids = [key for label, key in observed if label in {"entry", "folder"}]
    links = external_links(runtime, ids)
    if verb == "delete" and links["consumers"]:
        raise DataLensSafetyError(
            "External consumers prevent deletion: " + ", ".join(edge["entryId"] for edge in links["consumers"][:20])
        )
    scope = runtime.config.scope_id()
    digest = fingerprint([scope, change, _snapshot(observed), _snapshot(preserved), dest, links])
    affected = [_identity(k) for k in sorted(observed)]
    result = {
        "ok": True,
        "complete": True,
        "change": change,
        "provider_scope": scope,
        "preview_digest": digest,
        "affected": affected,
        "confirmed_delete": affected if verb == "delete" else [],
        "preserved": [_identity(k) for k in sorted(preserved)],
        "external_links": links,
        "source_permissions": [observed[root].get("permissions") for root in roots],
        "destination": {key: val for key, val in dest.items() if key != "members"},
        "inherited_access_may_change": verb == "move",
        "checks": ["membership", "dependencies", "target_permissions", "destination", "preservation"],
    }
    return result, body, observed, preserved


def preview(runtime, **change):
    return _inspect(runtime, change)[0]


def _readback(runtime, plan, observed, preserved, roots, body):
    change = plan["change"]
    verb, kind = change["action"].split("_")
    if preserved:
        selected = [(k["object_type"], k["object_id"]) for k in change["preserve"]]
        if _tree(runtime, selected) != preserved:
            return False
    if verb == "delete":
        # A missing point lookup (including 404) is not evidence of deletion.
        # Require both an accepted deletion and absence from fresh complete parent inventories.
        for root in roots:
            row = observed[root]
            if root[0] == "folder":
                parent, sep, _ = row["key"].rstrip("/").rpartition("/")
                if root[1] in directory_members(runtime, parent + sep):
                    return False
            else:
                parent = row["parentId" if root[0] == "collection" else "collectionId"]
                if any(membership_key(member) == root for member in collection_members(runtime, parent)):
                    return False
        for label, action, field in (
            ("workbook", "workbooks", "workbook_ids"),
            ("collection", "collections", "collection_ids"),
        ):
            ids = [identifier for entity, identifier in observed if entity == label]
            for start in range(0, len(ids), 1000):
                if collections(runtime, action, **{field: ids[start : start + 1000]})["items"]:
                    return False
        ids = [identifier for entity, identifier in observed if entity in {"entry", "folder"}]
        for start in range(0, len(ids), 200):
            page = navigation(runtime, "entries", ids=ids[start : start + 200], page_size=200)
            if page["items"] or not page["complete"]:
                return False
        return True
    current = _tree(runtime, roots, descend=verb == "move")
    for key in roots:
        row = current[key]
        if kind in {"entry", "folder"}:
            if row["key"].rstrip("/") != plan["destination"]["key"]:
                return False
        elif any(row.get(k) != body[k] for k in ("parentId", "collectionId", "title", "description") if k in body):
            return False
        if row.get("status", "active") != "active":
            return False
    if verb == "move":
        if current.keys() != observed.keys():
            return False
        for key, value in current.items():
            if key not in roots and any(
                value.get(k) != observed[key].get(k)
                for k in ("scope", "type", "title", "revId", "savedId", "publishedId")
            ):
                return False
        return (
            external_links(runtime, [key for label, key in observed if label in {"entry", "folder"}])
            == plan["external_links"]
        )
    return True


def _accepted_roots(change, answer, roots, observed):
    action = change["action"]
    verb, kind = action.split("_")
    kind = kind.removesuffix("s")
    field = "entryId" if kind in {"folder", "entry"} else kind + "Id"
    values = answer if isinstance(answer, list) else answer.get(kind + "s", [answer])
    if verb == "delete" and kind == "folder":
        return roots
    ids = [entry.get(field) for entry in values]
    if not ids or None in ids or len(set(ids)) != len(ids):
        raise UncertainWriteError("Container response lacks unique identities")
    if verb == "create":
        return [(kind, ids[0])]
    requested = {key for _, key in roots}
    if not requested <= set(ids) or not set(ids) <= {key for _, key in observed}:
        raise UncertainWriteError("Provider returned an unexpected set of changed identities")
    return roots


def apply(runtime, change: dict, preview_digest: str, provider_scope: str, confirmed_delete=None, operation_id=None):
    scope = runtime.config.scope_id()
    if scope != provider_scope:
        raise unavailable("scope_mismatch", "Regenerate the preview for the active installation and account")
    action = change["action"]
    store = OperationStore()
    intent = {"change": change, "preview_digest": preview_digest, "confirmed_delete": confirmed_delete or []}
    with store.cleanup_lock(scope):
        plan, body, observed, preserved = _inspect(runtime, change)
        if preview_digest != plan["preview_digest"]:
            raise DataLensSafetyError("Preview changed. Reconcile the exact targets, references and destination")
        if (confirmed_delete or []) != plan["confirmed_delete"]:
            raise DataLensSafetyError("confirmed_delete must exactly match the complete fresh deletion scope")
        roots = _roots(change)
        with store.domain_claim(scope, operation_id, action, intent, targets=tuple(key for _, key in observed)) as (
            record,
            previous,
        ):
            if previous:
                return previous
            if action in _SDK:
                result = runtime.sdk.change_container(action, body, observed[roots[0]] if roots else None)
            else:
                result = runtime.api.write(_METHODS[action], body)
            roots = _accepted_roots(change, result, roots, observed)
            progress = {"targets": [_identity(root) for root in roots], "preview_digest": preview_digest}
            background = result.get("operation") if isinstance(result, dict) else None
            if background:
                progress["operation"] = {"id": background.get("id"), "done": background.get("done")}
            store.finish_domain(
                record,
                progress,
                status="accepted",
                next_action="Verify the affected identities and preserved content. Do not repeat.",
            )
            try:
                verified = _readback(runtime, plan, observed, preserved, roots, body)
            except (DataLensApiError, ValueError, TypeError, KeyError, DataLensSafetyError):
                verified = False
            if background and background.get("done") is not True:
                return store.finish_domain(
                    record,
                    progress,
                    status="running",
                    next_action="Inspect the target until active. No generic operation poll applies.",
                )
            if not verified:
                return store.finish_domain(
                    record,
                    progress,
                    status="inconclusive",
                    next_action="Change accepted. Inspect source and destination before continuing.",
                )
            return store.finish_domain(record, progress, verified=True)
