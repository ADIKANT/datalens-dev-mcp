"""Confirm an acknowledged structural deletion from inventories. Never dispatch a mutation here."""
from __future__ import annotations

from datalens_dev_mcp.api.errors import DataLensApiError, DataLensSafetyError
from datalens_dev_mcp.objects.inventory import collection_members, directory_members, fingerprint, membership_key
from datalens_dev_mcp.objects.navigation import collections, navigation
from datalens_dev_mcp.operation_store import OperationStore

RECHECKABLE = frozenset({"delete_workbook", "delete_workbooks", "delete_collection", "delete_collections"})
_GROUPS = {
    "revision": {"revId", "savedId", "publishedId"},
    "location": {"workbookId", "collectionId", "parentId", "key", "displayKey"},
    "permissions": {"permissions", "fullPermissions", "isLocked", "hidden"},
}
_ERRORS = (DataLensApiError, DataLensSafetyError, ValueError, KeyError, TypeError)


def _preservation(rows):
    """Use the full membership and every property except the viewer's top-level favorite flag."""
    groups = {name: [] for name in (*_GROUPS, "metadata")}
    fields = {key: name for name, keys in _GROUPS.items() for key in keys}
    for (kind, key), row in sorted(rows.items()):
        for prop, value in sorted(row.items()):
            if prop != "isFavorite":
                groups[fields.get(prop, "metadata")].append((kind, key, prop, value))
    return {"membership": fingerprint(sorted(rows)), **{key: fingerprint(items) for key, items in groups.items()}}


def prepare(plan, observed, preserved, roots):
    """Only IDs, exact parent scope and digests survive. No titles, raw metadata or entry contents."""
    parents = {}
    for kind, identifier in roots:
        row = observed[kind, identifier]
        if kind == "folder":
            # Used inline only. Folder paths are not retained for later reconciliation.
            parent, sep, _ = row["key"].rstrip("/").rpartition("/")
            parents[identifier] = parent + sep
        else:
            parents[identifier] = row["parentId" if kind == "collection" else "collectionId"]
    return {
        "version": 1, "parents": parents,
        "ids": {label: sorted(key for kind, key in observed if kind == label) for label in
                ("collection", "workbook", "entry", "folder")},
        "preserve": plan["change"].get("preserve", []),
        "preserved_count": len(preserved), "digests": _preservation(preserved),
    }


def _digest(record, progress, check):
    return fingerprint([record["operation_id"], record["provider_scope"], record["effect"], record["request_digest"],
                        record["write_targets"], progress["targets"], progress["preview_digest"], check])


def retain(record, progress, check):
    record["container_check"] = {"evidence": check, "digest": _digest(record, progress, check)}


def _reason(runtime, targets, check):
    from datalens_dev_mcp.objects.containers import _tree

    stage = "parent_inventory"
    try:
        keep = [(item["object_type"], item["object_id"]) for item in check["preserve"]]
        retain = {key for kind, key in keep if kind == "workbook"}
        headers = {}
        # Check each complete parent once, in addition to independent ID lookups.
        parents = {}
        for row in targets:
            kind, key = row["object_type"], row["object_id"]
            parent = check["parents"][key]
            if kind == "folder":
                if key in directory_members(runtime, parent):
                    return "parent_membership_visible"
            else:
                parents.setdefault(parent, set()).add((kind, key))
        for parent, roots in parents.items():
            for item in collection_members(runtime, parent, retain_workbooks=retain):
                kind, key = membership_key(item)
                if (kind, key) in roots:
                    return "parent_membership_visible"
                if kind != "workbook" or key not in retain:
                    continue
                if key in headers:
                    return "parent_membership_conflict"
                # Only reuse an independently fresh header if it also satisfies
                # getWorkbook. All entry pages and every preserved digest are still checked.
                header = {k: value for k, value in item.items() if k != "entity"}
                caps = runtime.api.capabilities
                if caps:
                    caps.require("getWorkbook")
                registry = caps.registry if caps else runtime.api.operation_registry
                if "permissions" in header:
                    registry.validate_response("getWorkbook", header, request={
                        "workbookId": key, "includePermissionsInfo": True,
                    })
                    headers[key] = header
        stage = "preserve"
        current = _preservation(_tree(runtime, keep, workbook_headers=headers))
        for key, value in current.items():
            if check["digests"][key] != value:
                return f"preserve_{key}_changed"
        for stage in ("workbooks", "collections"):
            ids = check["ids"][stage[:-1]]
            for start in range(0, len(ids), 1000):
                batch = ids[start:start + 1000]
                page = collections(runtime, stage, **{stage[:-1] + "_ids": batch})
                if page["items"]:
                    return stage + "_visible"
                # For get*ByIds, complete means every ID resolved. Here each must be unresolved.
                if page.get("unresolved") != batch:
                    return stage + "_incomplete"
        stage = "entries"
        ids = check["ids"]["entry"] + check["ids"]["folder"]
        for start in range(0, len(ids), 200):
            batch = ids[start:start + 200]
            page = navigation(runtime, "entries", ids=batch, page_size=200)
            if page["items"]:
                return "entries_visible"
            if not page["complete"] or page.get("not_on_page") != batch:
                return "entries_incomplete"
    except _ERRORS as error:
        if isinstance(error, DataLensApiError):
            if error.remote_code in {"operation_budget_exhausted", "read_budget_exhausted"}:
                return stage + "_budget_exhausted"
            if error.remote_code == "operation_cancelled":
                return stage + "_cancelled"
            if error.http_status == 429:
                return stage + "_rate_limited"
        return stage + "_unavailable"
    return "absence_verified"


def verify(runtime, store, record, progress, check):
    previous = progress.get("readback", {})
    code = _reason(runtime, progress["targets"], check)
    verified = code == "absence_verified"
    progress["readback"] = {"code": code, "attempt": previous.get("attempt", 0) + 1,
                            "preserved_count": check["preserved_count"]}
    if previous:
        progress["readback"]["previous_code"] = previous["code"]
    if verified:
        record.pop("container_check", None)
        return store.finish_domain(record, progress, verified=True)
    action = ("Use dl_operation_reconcile with this operation_id for fresh read-only checks. Do not delete again."
              if record["effect"] in RECHECKABLE else "Inspect the original folder and preserved scope. Do not repeat.")
    return store.finish_domain(record, progress, status="inconclusive", next_action=action)


def reconcile(runtime, operation_id):
    store = OperationStore()
    scope = runtime.config.scope_id()
    with store.cleanup_lock(scope), store.mutation_lease(operation_id) as owned:
        if not owned:
            raise DataLensSafetyError("Deletion is still active. Read dl_operation_get before rechecking.")
        record = store.scoped(operation_id, scope)
        progress = record.get("progress", {})
        if (record.get("effect") not in RECHECKABLE or record.get("semantic_contract") != "domain_v1"
                or record.get("status") not in {"accepted", "inconclusive"} or record.get("effect_outcome") != "applied"
                or record.get("readback_verified") is not False):
            return store.domain_result(record, reused=True)
        retained = record.get("container_check") or {}
        check = retained.get("evidence") or {}
        try:
            complete = (check.get("version") == 1 and progress["targets"]
                        and not ("operation" in progress and progress["operation"].get("done") is not True)
                        and _digest(record, progress, check) == retained["digest"])
        except (KeyError, ValueError, TypeError):
            complete = False
        if not complete:
            return {**store.domain_result(record, reused=True), "ok": False,
                    "readback": {"code": "deletion_evidence_incomplete"},
                    "next_action": "Inspect original parents, descendants and preserve scope independently. Do not replay."}
        return verify(runtime, store, record, progress, check)
