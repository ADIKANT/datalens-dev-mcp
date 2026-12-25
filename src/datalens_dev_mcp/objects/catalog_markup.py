"""Independent verification for Data Catalog metadata, including AI suggestions."""
from datalens_dev_mcp.api.errors import DataLensApiError, DataLensSafetyError, InputContractError, UncertainWriteError
from datalens_dev_mcp.api.private import check_portable
from datalens_dev_mcp.objects.data_catalog import camel, current_assets, fetch, markup
from datalens_dev_mcp.objects.inventory import fingerprint
from datalens_dev_mcp.objects.platform_access import authorized, require
from datalens_dev_mcp.objects.preview import check_scope, preview_result
from datalens_dev_mcp.operation_store import OperationStore

_RULES = ("documentationRules", "domainRules", "termsRules", "tagsRules")
_KINDS = ("classification", "tag", "domain", "glossary", "term")
_METHODS = {
    **{verb + "_" + k: verb + "DataCatalog" + k.title() for k in _KINDS for verb in ("create", "update")},
    "update_rules": "updateDataCatalogMarkupRules", "update_assets": "batchUpdateDataCatalogAssets",
}


def _links(links, edits):
    actual = {row["id"]: row["isAiSuggestion"] for row in links}
    affected = [i for ids in edits.values() for i in ids]
    if len(actual) != len(links) or len(set(affected)) != len(affected):
        raise InputContractError("Each link must have one identity and one decision")
    for action, ids in edits.items():
        for identifier in ids:
            if actual.get(identifier) is not {"add": None, "remove": False, "approve": True, "reject": True}[action]:
                raise DataLensSafetyError("The reviewed link or suggestion no longer matches this action")
            if action in ("add", "approve"):
                actual[identifier] = False
            else:
                del actual[identifier]
    return sorted(actual.items())


def _projection(row):
    return {"description": row["description"], "suggested": row["documentationIsAiGenerated"],
            "domain": _links([row["domain"]] if row["domain"] else [], {}),
            **{k: _links(row[k], {}) for k in ("tags", "terms")}}


def _asset_edit(row, edit):
    expected = _projection(row)
    for name in ("description", "domain"):
        key, decision = ("new_description" if name == "description" else "new_domain_id"), name + "_decision"
        if key in edit and decision in edit:
            raise InputContractError("A direct change and a suggestion decision cannot target the same property")
        if name == "description":
            if key in edit:
                expected.update(description=edit[key], suggested=False)
            if decision in edit:
                if not expected["suggested"]:
                    raise DataLensSafetyError("No description suggestion to review")
                expected.update(suggested=False, description=row["description"] if edit[decision] == "APPROVE" else "")
        else:
            if key in edit:
                expected["domain"] = [(edit[key], False)] if edit[key] else []
            if decision in edit:
                if not expected["domain"] or not expected["domain"][0][1]:
                    raise DataLensSafetyError("No domain suggestion to review")
                expected["domain"] = [(row["domain"]["id"], False)] if edit[decision] == "APPROVE" else []
    for key in ("tags", "terms"):
        if key in edit:
            expected[key] = _links(row[key], edit[key])
    return expected


def _asset_state(rows, changes, *, project):
    state = {}
    for edit in changes:
        urn = edit["urn"]
        row = rows[urn]
        columns = {col["columnName"]: col for col in row["columns"]}
        expected = {}
        for update in edit.get("columns", []):
            key = update["column_name"]
            if key in expected or key not in columns or len(columns) != len(row["columns"]):
                raise InputContractError("Select each existing column once and without ambiguity")
            expected[key] = _asset_edit(columns[key], update) if project else _projection(columns[key])
        if urn in state:
            raise InputContractError("Combine edits of the same asset into one change")
        state[urn] = [_asset_edit(row, edit) if project else _projection(row), expected]
    return state


def _asset_payload(change):
    fields = {camel(k): v for k, v in change.items() if k != "columns"}
    if "columns" in change:
        fields["columns"] = [_asset_payload(col) for col in change["columns"]]
    return fields


def _markup_state(row):
    return {**{k: row[k] for k in ("name", "description", "rules", "mutualExclusion", "classificationId",
                                  "parentDomainId", "parentTermId", "glossaryId") if k in row},
            **{k: sorted(row[k]) for k in ("synonyms", "connectedTermIds") if k in row},
            **({"tagIds": _links(row["tags"], {})} if "tags" in row else {})}


def _markup_edit(row, fields, create):
    before = _markup_state(row)
    expected = dict(before)
    modified = {}
    for key, value in fields.items():
        wire = camel(key)
        if key.startswith(("add_", "remove_")):
            modified[wire] = value
            base = key.split("_", 1)[1]
            edits = {verb: fields[verb + "_" + base] for verb in ("add", "remove") if verb + "_" + base in fields}
            if base == "tag_ids":
                expected["tagIds"] = _links(row["tags"], edits)
            else:
                existing = before[camel(base)]
                refs = [{"id": i, "isAiSuggestion": False} for i in existing]
                expected[camel(base)] = [i for i, _ in _links(refs, edits)]
        elif create:
            modified[wire] = value
            expected[wire] = (sorted((i, False) for i in value) if wire == "tagIds"
                              else sorted(value) if isinstance(value, list) else value)
        else:
            modified["new" + wire[0].upper() + wire[1:]] = {"value": value}
            expected[wire] = value
    return modified, before, expected


def _target(runtime, session, kind, identifier):
    matches = markup(runtime, session, kind, identifier=identifier)
    if len(matches) != 1:
        raise DataLensSafetyError("Resolve one fresh, visible record by ID in the same catalog")
    return matches[0]


def _rules(runtime, session):
    data = fetch(runtime, "rules", session_id=session)
    return {k: data[k] for k in _RULES}


def _review(runtime, change):
    check_portable(change)
    action, session = change["action"], change["session_id"]
    method = _METHODS[action]
    registry = require(runtime, method)
    verb, kind = action.split("_", 1)
    fields = {k: v for k, v in change.items() if k not in ("session_id", "action", "target_id")}
    if not fields or "name" in fields and not fields["name"].strip():
        raise InputContractError("Supply a concrete metadata edit and a nonblank name when naming a resource")
    request = {"sessionId": session}
    if kind == "rules":
        before = _rules(runtime, session)
        expected = {**before, **{camel(k): v for k, v in fields.items()}}
        request.update({camel("new_" + k): {"value": v} for k, v in fields.items()})
        keys = ["markup"]
    elif kind == "assets":
        changes = fields["changes"]
        keys = [e["urn"] for e in changes]
        rows = current_assets(runtime, session, keys)
        before = _asset_state(rows, changes, project=False)
        expected = _asset_state(rows, changes, project=True)
        request["changes"] = [_asset_payload(e) for e in changes]
    else:
        create = verb == "create"
        if create:
            if markup(runtime, session, kind, name=fields["name"]):
                raise DataLensSafetyError("An item with this name is already visible. Review the existing record")
            row = {}
        else:
            request[kind + "Id"] = change["target_id"]
            row = _target(runtime, session, kind, change["target_id"])
        modifications, before, expected = _markup_edit(row, fields, create)
        request.update(modifications)
        keys = [fields["name"] if create else change["target_id"]]
    if before == expected:
        raise InputContractError("The proposed edit would not change the reviewed metadata")
    registry.validate(method, request)
    plan = preview_result(runtime, change, evidence=[before, registry.get(method)["schema_digest"]],
                          required_authority=["allow_metadata_change"], target_count=len(keys),
                          untrusted_content=True, atomic_revision_guard=False)
    return plan, method, request, kind, keys, expected


def preview(runtime, **change):
    return _review(runtime, change)[0]


def apply(runtime, change, provider_scope, preview_digest, operation_id=None, **grants):
    scope = check_scope(runtime, provider_scope)
    store = OperationStore()
    if prior := store.prior_domain_result(scope, operation_id, "data_catalog", change):
        return prior
    plan, method, request, kind, keys, expected = _review(runtime, change)
    authorized(plan, preview_digest, grants)
    targets = tuple("data_catalog:" + fingerprint([kind, k]) for k in keys)
    with store.domain_claim(scope, operation_id, "data_catalog", change, targets=targets) as (record, prior):
        if prior:
            return prior
        reply = runtime.api.write(method, request)
        session = request["sessionId"]
        identifier = reply.get(kind + "Id")
        if reply["sessionId"] != session or kind in _KINDS and (
                not identifier or identifier != change.get("target_id", identifier)):
            raise UncertainWriteError("The catalog session or affected record changed", method=method)
        state = {"target_count": len(keys)}
        if identifier:
            state["target_id"] = identifier
        store.finish_domain(record, state, status="accepted")
        try:
            if kind == "assets":
                rows = current_assets(runtime, session, keys)
                actual = _asset_state(rows, change["changes"], project=False)
            elif kind == "rules":
                actual = _rules(runtime, session)
            else:
                actual = _markup_state(_target(runtime, session, kind, identifier))
            verified = all(actual.get(key) == value for key, value in expected.items())
        except (DataLensApiError, DataLensSafetyError, InputContractError):
            verified = False
        if not verified:
            return store.finish_domain(record, state, status="uncertain", effect_outcome="unknown",
                                       next_action="Inspect each affected record by ID. Do not repeat the batch.")
        return store.finish_domain(record, state, verified=True)
