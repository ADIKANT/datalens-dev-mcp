"""Explicit bindings between an existing common source and one workbook or dataset."""

from datalens_dev_mcp.api.discovery import verified_enterprise_v3
from datalens_dev_mcp.api.errors import DataLensApiError, DataLensSafetyError, InputContractError, UncertainWriteError
from datalens_dev_mcp.objects.access import effective
from datalens_dev_mcp.objects.inventory import reference_edges, require_right
from datalens_dev_mcp.objects.navigation import invalid
from datalens_dev_mcp.objects.preview import check_preview, check_scope, preview_result
from datalens_dev_mcp.operation_store import OperationStore

_METHODS = {
    "create": "createSharedEntryBinding",
    "update": "updateSharedEntryBinding",
    "delete": "deleteSharedEntryBinding",
}


def _pair(change):
    if change["source_id"] == change["target_id"]:
        raise InputContractError("Binding requires distinct source and target objects")
    return {"sourceId": change["source_id"], "targetId": change["target_id"]}


def _same_pair(row, pair):
    return all(row[key] == val for key, val in pair.items())


def read(runtime, action, **options):
    if action == "delegation":
        pair = _pair(options)
        body = {**pair, **({"bindedWorkbookId": options["workbook_id"]} if "workbook_id" in options else {})}
        raw = runtime.api.read("getSharedEntryDelegation", body)
        if not _same_pair(raw, pair):
            raise invalid("The delegation describes a different source or target")
        return {"ok": True, "delegation": raw["isDelegated"], **pair}
    fields = {
        "entry_id": "entryId",
        "entry_as": "entryAs",
        "page": "page",
        "page_size": "pageSize",
        "mode": "mode",
        "filter_string": "filterString",
        "include_permissions": "includePermissionsInfo",
    }
    body = {fields[k]: v for k, v in options.items()}
    raw = runtime.api.read("getSharedEntryBindings", body)
    token = raw.get("nextPageToken")
    return {
        "ok": True,
        "items": raw["items"],
        "next_page_token": token or None,
        "complete": not token,
        "next_page": int(token) if token and token.isascii() and token.isdigit() and len(token) <= 10 else None,
    }


def binding_index(runtime, source, target, target_type):
    """Check complete membership and independent delegation evidence for one pair."""
    kind = "entry" if target_type == "dataset" else "workbook"
    entries = {}
    page = 0
    for _ in range(1000):
        result = read(runtime, "bindings", entry_id=source, entry_as="source", mode="all", page=page, page_size=200)
        for row in result["items"]:
            key = row["entryId"] if row["entity"] == "entry" else row["workbookId"]
            if key in entries or (
                key == target and (row["entity"] != kind or kind == "entry" and row["scope"] != "dataset")
            ):
                raise invalid("Inconsistent or duplicate shared binding identity")
            entries[key] = (row["entity"], row["isDelegated"])
        if result["complete"]:
            break
        following = result["next_page"]
        if following is None or following <= page:
            raise DataLensSafetyError("The binding list is incomplete or has an incompatible continuation")
        page = following
    else:
        raise DataLensSafetyError("Binding list exceeds the inspection budget")
    if target in entries:
        result = read(runtime, "delegation", source_id=source, target_id=target)
        if result["delegation"] != entries[target][1]:
            raise invalid("Delegation changed during inspection")
    return entries


def _view(runtime, change):
    source = change["source_id"]
    entries = binding_index(runtime, source, change["target_id"], change["target_type"])
    return entries, reference_edges(runtime, [source], "to")


def _review(runtime, change):
    action = change["action"]
    method = _METHODS[action]
    body = _pair(change)
    if action != "delete":
        body["delegation"] = change["delegation"]
    if runtime.api.capabilities:
        runtime.api.capabilities.require(method)
    registry = runtime.api.capabilities.registry if runtime.api.capabilities else runtime.api.operation_registry
    registry.validate(method, body)
    source, target = change["source_id"], change["target_id"]
    src = effective(runtime, "shared_entry", source)
    enterprise = verified_enterprise_v3(runtime.api.capabilities)
    require_right(src, "view", enterprise_view=enterprise)
    dst = effective(runtime, "entry" if change["target_type"] == "dataset" else "workbook", target)
    if change["target_type"] == "dataset" and "update" not in dst:
        require_right(dst, "edit")
        if enterprise:
            require_right(dst, "read")
    else:
        require_right(dst, "update", enterprise_view=enterprise)
    entries, consumers = _view(runtime, change)
    exists = target in entries
    if exists != (action != "create"):
        raise DataLensSafetyError("The binding already exists or is missing. Inspect the exact source and target")
    previous = entries[target][1] if exists else None
    if (change.get("delegation") or previous or src.get("createLimitedEntryBinding") is not True
            or src.get("limitedView") is True):
        require_right(src, "createEntryBinding", enterprise_view=enterprise)
    if action == "update" and previous == change["delegation"]:
        raise InputContractError("Delegation is already set as requested")
    dependent = [row["entryId"] for row in consumers if target in (row["entryId"], row["workbookId"])]
    if action == "delete" and dependent:
        raise DataLensSafetyError("The selected binding is used. Reconcile dependent content before removing it")
    expected = entries.copy()
    confirmed = None
    if action == "delete":
        del expected[target]
        confirmed = {"source_id": source, "target_id": target}
    else:
        expected[target] = ("entry" if change["target_type"] == "dataset" else "workbook", change["delegation"])
    preview = preview_result(
        runtime,
        change,
        evidence=[entries, consumers, src, dst],
        current_delegation=previous,
        delegation=change.get("delegation"),
        affects_dependent_access=bool(previous or change.get("delegation")),
        dependent_ids=dependent,
        confirmed_delete=confirmed,
        permission_verified=True,
    )
    return preview, method, body, expected, consumers


def preview(runtime, **change):
    return _review(runtime, change)[0]


def apply(runtime, change, provider_scope, preview_digest, operation_id=None, confirmed_delete=None):
    scope = check_scope(runtime, provider_scope)
    review, method, body, expected, consumers = _review(runtime, change)
    check_preview(review, preview_digest)
    if confirmed_delete != review["confirmed_delete"]:
        raise DataLensSafetyError("Binding removal requires the exact reviewed pair")
    store = OperationStore()
    targets = (change["source_id"], change["target_id"])
    with store.domain_claim(scope, operation_id, "shared_binding", change, targets=targets) as (record, prior):
        if prior:
            return prior
        answer = runtime.api.write(method, body)
        if (
            not _same_pair(answer, _pair(change))
            or "delegation" in body
            and answer["isDelegated"] != body["delegation"]
        ):
            raise UncertainWriteError("Binding response does not describe the reviewed change", method=method)
        result = {**_pair(change), "action": change["action"], "delegation": change.get("delegation")}
        store.finish_domain(record, result, status="accepted")
        try:
            current, after = _view(runtime, change)
            verified = current == expected and after == consumers
        except (DataLensSafetyError, DataLensApiError, ValueError, KeyError, TypeError):
            verified = False
        if not verified:
            return store.finish_domain(
                record,
                result,
                status="inconclusive",
                next_action="Inspect binding, delegation and consumer IDs without replaying the change",
            )
        return store.finish_domain(record, result, verified=True)
