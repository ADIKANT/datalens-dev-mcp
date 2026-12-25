"""Data access on HTML pages. Dataset links are a set, never host ACL evidence."""
from __future__ import annotations

from datalens_dev_mcp.api.errors import InputContractError, WritePreconditionError
from datalens_dev_mcp.api.schemas import request_fields


def supports(registry, method, field):
    if registry is None or method not in registry.catalog()["operations"]:
        return False
    return field in request_fields(registry.get(method)["request_schema"], registry.schemas)


def _unique(ids):
    return (isinstance(ids, list) and len(ids) <= 5
            and all(isinstance(i, str) and i and not any(c.isspace() or not c.isprintable() for c in i) for i in ids)
            and len(set(ids)) == len(ids))


def linked_ids(page):
    links = page.get("links")
    if isinstance(links, dict):
        ids = list(links.values())
        if _unique(ids):
            return sorted(ids)
    return None


def require_links(registry, method, ids):
    if not _unique(ids):
        raise InputContractError("allowedEntryIds requires at most five distinct nonempty dataset IDs")
    if not supports(registry, method, "allowedEntryIds") or not supports(registry, "getHtmlPage", "includeLinks"):
        raise InputContractError("This installation cannot set and verify HTML page dataset links")


def create_with_links(api, registry, draft, destination, name, content):
    """SDK 3.4 has no link setter. Use only the declared Public API content variant."""
    ids = draft["allowed_entry_ids"]
    require_links(registry, "createHtmlPage", ids)
    body = {"content": content, "allowedEntryIds": ids}
    if "description" in draft:
        body["annotation"] = {"description": draft["description"]}
    desired = dict(body, allowedEntryIds=sorted(ids))
    if destination.get("workbook_id"):
        body.update(workbookId=destination["workbook_id"], name=name)
    elif destination.get("path"):
        body["key"] = destination["path"].rstrip("/") + "/" + name
    else:
        raise InputContractError("HTML creation requires a workbook or folder")
    registry.validate("createHtmlPage", body)
    result = api.write("createHtmlPage", body)
    entry = result.get("entry") or {}
    return {"object_id": entry.get("entryId"), "object": entry, "backend": "public_api_adapter",
            "provider_warnings": result.get("warnings", []), "expected_readback": desired}


def edit_page(registry, current, patch):
    if set(patch) - {"annotation", "description", "content", "allowedEntryIds"} or (
        "annotation" in patch and (not isinstance(patch["annotation"], dict)
                                   or set(patch["annotation"]) != {"description"} or "description" in patch)):
        raise InputContractError("Edit only HTML content, description and explicit dataset allowedEntryIds")
    patch = dict(patch)
    if "description" in patch:
        patch["annotation"] = {"description": patch.pop("description")}
    if "allowedEntryIds" in patch:
        require_links(registry, "updateHtmlPage", patch["allowedEntryIds"])
        if linked_ids(current) is None:
            raise WritePreconditionError("Read the existing saved page links before changing allowedEntryIds")
        patch["allowedEntryIds"] = sorted(patch["allowedEntryIds"])
    return patch
