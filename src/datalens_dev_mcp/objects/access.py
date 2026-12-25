"""Read effective grants and prepare/apply a single subject's exact direct-role change."""

from __future__ import annotations

from datalens_dev_mcp.api.discovery import unavailable, verified_enterprise_v3
from datalens_dev_mcp.api.errors import DataLensApiError, DataLensSafetyError, InputContractError
from datalens_dev_mcp.api.roles import BINDINGS, ROLE_IMPACT, ROLES, SUBJECT_TYPES
from datalens_dev_mcp.objects.inventory import require_right
from datalens_dev_mcp.objects.navigation import collections, invalid
from datalens_dev_mcp.objects.preview import check_preview, check_scope, preview_result, progress
from datalens_dev_mcp.operation_store import OperationStore

_GROUPS = {"workbooks": "workbookIds", "entries": "entryIds", "collections": "collectionIds"}


def _mapped(rows, ids):
    if set(rows) - set(ids):
        raise invalid("Permission response contains unexpected targets")
    incomplete = [
        identifier
        for identifier in ids
        if "error" in rows.get(identifier, {})
        or not (rows.get(identifier, {}).get("permissions") or rows.get(identifier, {}).get("fullPermissions"))
    ]
    return {"ok": True, "items": rows, "unverified_ids": incomplete, "complete": not incomplete}


def _bulk(runtime, options):
    inputs = {"workbook_ids": "workbookIds", "entry_ids": "entryIds", "collection_ids": "collectionIds"}
    body = {inputs[k]: v for k, v in options.items()}
    if not body:
        raise InputContractError("Specify one or more exact IDs")
    result = runtime.api.read("getPermissionsBulk", body)
    groups = {name: _mapped(result[name], body.get(key, [])) for name, key in _GROUPS.items()}
    return {"ok": True, **groups, "complete": all(g["complete"] for g in groups.values())}


def effective(runtime, kind: str, target: str) -> dict:
    group = {"workbook": "workbooks", "collection": "collections", "entry": "entries", "shared_entry": "entries"}[kind]
    page = _bulk(runtime, {"entry_ids" if group == "entries" else kind + "_ids": [target]})[group]
    if not page["complete"]:
        raise DataLensSafetyError("The target or its effective access is hidden")
    grants = page["items"][target]
    return grants.get("fullPermissions") or grants.get("permissions") or {}


def _page(options):
    return {
        wire: options[key] for key, wire in (("page_token", "pageToken"), ("page_size", "pageSize")) if key in options
    }


def _folder_subject(user):
    claim = user.get("subject") or {}
    return claim.get("cloud_user_id") or claim.get("name") or user.get("name")


def access(runtime, action, **options):
    if action == "bulk":
        return _bulk(runtime, options)
    if action == "entries":
        ids = options["entry_ids"]
        return _mapped(runtime.api.read("getEntriesPermissions", {"entryIds": ids}), ids)
    if action == "root":
        return collections(runtime, "root_permissions")
    if action == "folder_entry":
        info = runtime.api.read("getPermissions", {"entryId": options["entry_id"]})
        return {
            "ok": True,
            "editable": info["editable"],
            "permissions": {
                role: [{"subject_id": _folder_subject(row), "subject_type": row["kind"]} for row in rows]
                for role, rows in info["permissions"].items()
            },
            "pending_counts": {role: len(v) for role, v in info["pendingPermissions"].items()},
        }
    if action == "members":
        body = {
            **_page(options),
            **{
                ("tabId" if k == "tab_id" else k): options[k]
                for k in ("tab_id", "language", "filter", "search")
                if k in options
            },
        }
        raw = runtime.api.read("batchListMembers", body)
        rows = [
            {k: row[k] for k in ("sub", "subType", "name", "preferredUsername", "email") if k in row}
            for row in raw["members"]
        ]
    else:
        field, read, _ = BINDINGS[action]
        body = {field: options["object_id"], "getInheritedBindings": options.get("inherited", True), **_page(options)}
        raw = runtime.api.read(read, body)
        rows = []
        for row in raw["subjectsWithBindings"]:
            claim = row["subjectClaims"]
            rows.append(
                {
                    "subject_id": claim["sub"],
                    "subject_type": SUBJECT_TYPES.get(claim["subType"], claim["subType"]),
                    "direct": row["accessBindings"],
                    "inherited": row["inheritedAccessBindings"],
                }
            )
    token = raw.get("nextPageToken")
    return {"ok": True, "items": rows, "next_page_token": token or None, "complete": not token}


def _state(runtime, kind, target):
    """Keep inherited origins and pending edits separate. Do not touch unrelated grants."""
    direct, inherited, pending = set(), set(), {}
    if kind == "folder_entry":
        info = access(runtime, kind, entry_id=target)
        if not info["editable"]:
            raise DataLensSafetyError("This folder ACL is read-only")
        for role, users in info["permissions"].items():
            for user in users:
                if not user["subject_id"]:
                    raise DataLensSafetyError("A folder participant has no stable identifier")
                direct.add((user["subject_type"], user["subject_id"], role))
        pending = info["pending_counts"]
        return direct, inherited, pending
    rights = effective(runtime, kind, target)
    full_view = verified_enterprise_v3(runtime.api.capabilities)
    require_right(rights, "listAccessBindings", enterprise_view=full_view)
    require_right(rights, "updateAccessBindings", enterprise_view=full_view)
    seen = set()
    options = {"object_id": target, "inherited": True, "page_size": 100}
    for _ in range(1000):
        result = access(runtime, kind, **options)
        for row in result["items"]:
            who = (row["subject_type"], row["subject_id"])
            for grant in row["direct"]:
                key = (*who, grant["roleId"])
                if key in direct or not who[1]:
                    raise invalid("Duplicate or ambiguous direct role across access pages")
                direct.add(key)
            for grant in row["inherited"]:
                origin = grant["inheritedFrom"]
                inherited.add((*who, grant["roleId"], origin["id"], origin["type"]))
        token = result["next_page_token"]
        if not token:
            return direct, inherited, pending
        if token in seen:
            raise invalid("Access page-token cycle")
        seen.add(token)
        options["page_token"] = token
    raise DataLensSafetyError("Access inventory incomplete")


def _diff(change):
    remove, add = change.get("remove_role"), change.get("add_role")
    sid = change["subject_id"]
    if change["action"] == "folder_entry":
        if remove and add:
            diff = {"modified": {remove: [{"subject": sid, "new": {"grantType": add, "subject": sid}}]}}
        elif add:
            diff = {"added": {add: [{"subject": sid}]}}
        else:
            diff = {"removed": {remove: [{"subject": sid}]}}
        return "modifyPermissions", {
            "entryId": change["object_id"],
            "checkType": "straight",
            "nested": False,
            "body": {"diff": diff},
        }
    field, _, method = BINDINGS[change["action"]]
    who = {"id": sid, "type": change["subject_type"]}
    return method, {
        field: change["object_id"],
        "deltas": [
            {"action": action, "accessBinding": {"subject": who, "roleId": role}}
            for action, role in (("REMOVE", remove), ("ADD", add))
            if role
        ],
    }


def _review(runtime, change):
    kind, target = change["action"], change["object_id"]
    sid, subject_type = change["subject_id"], change["subject_type"]
    remove, add = change.get("remove_role"), change.get("add_role")
    if remove == add or any(role not in ROLES[kind] for role in (remove, add) if role):
        raise InputContractError("Specify a concrete change in the selected object's role family")
    method, body = _diff(change)
    registry = runtime.api.operation_registry
    if runtime.api.capabilities:
        runtime.api.capabilities.require(method)
        registry = runtime.api.capabilities.registry
    if method not in registry.catalog()["operations"]:
        raise unavailable("not_available_in_installation", "No role change contract in this edition", method)
    registry.validate(method, body)
    direct, inherited, pending = _state(runtime, kind, target)
    # Federation is a request-side distinction. Binding results identify both as USER_ACCOUNT.
    who = ("userAccount" if subject_type == "federatedUser" else subject_type, sid)
    if any(k[1] == sid and k[0] != who[0] for k in direct | inherited):
        raise DataLensSafetyError("Subject type does not match the selected principal")
    current = {r[2] for r in direct if r[:2] == who}
    prior = {r[2] for r in inherited if r[:2] == who}
    if remove and remove not in current:
        raise DataLensSafetyError("Only an exact direct grant can be removed from this object")
    if add and add in current:
        raise DataLensSafetyError("The direct grant is already present")
    expected = direct.copy()
    if remove:
        expected.discard((*who, remove))
    if add:
        expected.add((*who, add))
    affected = sorted(r[2] for r in expected if r[:2] == who)
    risky = bool(remove and (remove == "acl_adm" or remove.endswith(".admin")))
    impact = [] if not add else [ROLE_IMPACT[add.split(".")[-1]]]
    plan = preview_result(
        runtime,
        change,
        evidence=[sorted(direct), sorted(inherited), pending, body],
        direct_roles=sorted(current),
        inherited_roles=sorted(prior),
        requested_roles=affected,
        additional_capabilities=impact,
        admin_loss_risk=risky,
        may_reduce_current_access=bool(remove),
        dependent_access_may_change=True,
        pending_counts=pending,
        permission_verified=True,
        grant_scope="direct_only",
        delta=body,
    )
    return plan, method, body, (expected, inherited, pending)


def preview(runtime, **change):
    return _review(runtime, change)[0]


def apply(runtime, change, provider_scope, preview_digest, operation_id=None, allow_admin_loss=False):
    scope = check_scope(runtime, provider_scope)
    plan, method, body, expected = _review(runtime, change)
    check_preview(plan, preview_digest)
    if plan["admin_loss_risk"] and not allow_admin_loss:
        raise DataLensSafetyError("Review possible loss of administrator access before removing this role")
    target = change["object_id"]
    store = OperationStore()
    with store.domain_claim(
        scope, operation_id, "modify_access", {"change": change, "preview": preview_digest}, targets=(target,)
    ) as (record, previous):
        if previous:
            return previous
        answer = runtime.api.write(method, body)
        state = {"object_id": target, "preview_digest": preview_digest}
        if method != "modifyPermissions":
            state["operation"] = progress(answer)
        store.finish_domain(
            record, state, status="accepted", next_action="Review direct and inherited roles before any further change"
        )
        try:
            verified = not answer.get("nextPageToken") and _state(runtime, change["action"], target) == expected
        except (DataLensApiError, DataLensSafetyError, ValueError, TypeError, KeyError):
            verified = False
        if answer.get("done") is False:
            return store.finish_domain(
                record, state, status="running", next_action="Read roles again with dl_access. Do not repeat the change"
            )
        if not verified:
            return store.finish_domain(
                record,
                state,
                status="inconclusive",
                next_action="Check the ACL and remaining access with an authorized administrator",
            )
        return store.finish_domain(record, state, verified=True)
