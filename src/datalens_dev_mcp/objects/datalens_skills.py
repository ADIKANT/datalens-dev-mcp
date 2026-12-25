"""Review and publish a DataLens Skill without executing its contents."""
from datalens_dev_mcp.api.errors import DataLensApiError, DataLensSafetyError, InputContractError, UncertainWriteError
from datalens_dev_mcp.api.private import check_portable
from datalens_dev_mcp.objects.inventory import fingerprint, permission, require_right, structure
from datalens_dev_mcp.objects.navigation import folder_path
from datalens_dev_mcp.objects.platform_access import authorized, check_tenant
from datalens_dev_mcp.objects.preview import check_scope, preview_result
from datalens_dev_mcp.operation_store import OperationStore

_FIELDS = ("slug", "description", "activation", "body", "references")


def _validate_text(data):
    check_portable(data)
    if not data["body"].strip() or len(data["body"].encode()) > 16384:
        raise InputContractError("Use a nonblank skill body of at most 16 KiB in UTF-8")
    references = data.get("references", {})
    sizes = []
    for name, text in references.items():
        if (not name.lower().endswith(".md") or len(name) <= 3 or "/" in name or "\\" in name
                or any(ord(ch) < 32 for ch in name)):
            raise InputContractError("Use Markdown filenames without directory components")
        sizes.append(len(text.encode()))
    if len(sizes) > 20 or any(n > 32768 for n in sizes) or sum(sizes) > 262144:
        raise InputContractError("Use at most 20 references of up to 32 KiB each and 256 KiB total")


def _current(runtime, identifier, branch):
    row = runtime.api.read("getSkill", {"entryId": identifier, "branch": branch, "includePermissions": True})
    check_tenant(runtime, row)
    if (row["entryId"] != identifier or row["hidden"] or not row["revId"]
            or row["revId"] != row[branch + "Id"]):
        raise DataLensSafetyError("Verify the skill identity, visibility and selected revision")
    return row


def _review(runtime, change):
    update = change["action"] == "update"
    method = "updateSkill" if update else "createSkill"
    caps = runtime.capabilities
    caps.require(method)
    caps.require("getSkill")
    supplied = {key: change[key] for key in _FIELDS if key in change}
    required = ["allow_publish"]
    removed = []
    if update:
        current = _current(runtime, change["entry_id"], "saved")
        require_right(current.get("fullPermissions"), "view")
        require_right(current.get("fullPermissions"), "update")
        if change["expected_revision"] != current["revId"]:
            raise DataLensSafetyError("The saved skill revision changed. Review the current data before publishing")
        fields = {**current["data"], **supplied}
        if fields == current["data"]:
            raise InputContractError("Supply a change to the current skill data")
        removed = sorted(current["data"].get("references", {}).keys() - fields.get("references", {}).keys())
        if removed:
            required.append("allow_reference_removal")
        request = {"entryId": current["entryId"], "data": fields}
        evidence = [current["entryId"], current["collectionId"], current["key"], current["revId"],
                    current["publishedId"], current["data"]]
        target = current["entryId"]
        destination = {"collectionId": current["collectionId"], "key": current["key"]}
    else:
        fields = {"activation": "onDemand", **supplied}
        if change["action"] == "create":
            parent = structure(runtime, "collection", change["collection_id"])
            check_tenant(runtime, parent)
            permission(parent, "view")
            permission(parent, "createSkill")
            location = {"collectionId": change["collection_id"], "name": change["name"]}
        else:
            key = folder_path(runtime, change["key"])
            if not key.rsplit("/", 1)[-1].strip():
                raise InputContractError("A full folder key must include the skill name")
            location = {"key": key}
        evidence, target = location, fingerprint(location)
        request = {**location, "data": fields}
        destination = ({"collectionId": None, "key": key} if "key" in location
                       else {"collectionId": location["collectionId"]})
    _validate_text(fields)
    caps.registry.validate(method, request)
    review = preview_result(
        runtime, change, evidence=[evidence, caps.revision], untrusted_content=True, required_authority=required,
        publishes=True, atomic_revision_guard=False, removed_references=removed,
        reference_count=len(fields.get("references", {})), body_bytes=len(fields["body"].encode()),
    )
    return review, method, request, target, destination


def preview(runtime, **change):
    return _review(runtime, change)[0]


def apply(runtime, change, provider_scope, preview_digest, operation_id=None, **grants):
    scope = check_scope(runtime, provider_scope)
    store = OperationStore()
    if prior := store.prior_domain_result(scope, operation_id, "datalens_skill", change):
        return prior
    plan, method, request, target, destination = _review(runtime, change)
    authorized(plan, preview_digest, grants)
    with store.domain_claim(scope, operation_id, "datalens_skill", change, targets=("skill:" + target,)) as (record, prior):
        if prior:
            return prior
        result = runtime.api.write(method, request)
        entry = result["entry"]
        identifier, revision = entry["entryId"], entry["revId"]
        if (not identifier or not revision or identifier != request.get("entryId", identifier)
                or entry["hidden"] or revision == change.get("expected_revision")
                or any(entry[field] != value for field, value in destination.items())):
            raise UncertainWriteError("Verify the returned skill and destination before continuing", method=method)
        state = {"entry_id": identifier, "revision_id": revision, "untrusted_content": True}
        operation = result.get("operation")
        if operation:
            state["binding_operation_id"] = operation["id"]
            state["bindings_pending"] = not operation["done"]
        store.finish_domain(record, state, status="accepted")
        try:
            check_tenant(runtime, entry)
            observed = _current(runtime, identifier, "published")
            actual = observed["data"]
            expected = request["data"]
            verified = (observed["revId"] == observed["savedId"] == revision
                        and observed["collectionId"] == entry["collectionId"] and observed["key"] == entry["key"]
                        and {"references": {}, **actual} == {"references": {}, **expected})
        except (DataLensApiError, DataLensSafetyError):
            verified = False
        state["published_data_verified"] = verified
        if not verified or (operation and "error" in operation):
            return store.finish_domain(record, state, status="uncertain",
                                       next_action="Inspect the same skill revision and access bindings. Do not replay.")
        if state.get("bindings_pending"):
            return store.finish_domain(record, state, status="running",
                                       next_action="Check the access bindings on this skill before relying on shared access.")
        return store.finish_domain(record, state, verified=True)
