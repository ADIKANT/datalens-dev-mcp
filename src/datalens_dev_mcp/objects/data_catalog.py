"""Cloud Data Catalog discovery. A session narrows results and never grants write access."""
from datalens_dev_mcp.api.errors import DataLensSafetyError, InputContractError
from datalens_dev_mcp.api.private import check_portable
from datalens_dev_mcp.objects.navigation import invalid
from datalens_dev_mcp.objects.platform_access import page, require

_METHODS = {
    "search": "searchDataCatalog",
    "assets": "batchGetDataCatalogAssets",
    "lineage": "getDataCatalogLineage",
    "rules": "getDataCatalogMarkupRules",
}


def camel(name):
    first, *suffix = name.split("_")
    return first + "".join(k.title() for k in suffix)


def _filter(value):
    return {camel(k): {"value": v} if k == "has_ai_suggestions" else v for k, v in value.items()}


def _fields(value):
    # Keep opaque source metadata and calculation rules out of discovery, even for FULL.
    if isinstance(value, list):
        return [_fields(row) for row in value]
    if not isinstance(value, dict):
        return value
    if value.get("serviceAccessDenied"):
        return {"urn": value.get("urn"), "serviceAccessDenied": True}
    return {k: _fields(v) for k, v in value.items() if k not in ("data", "calculationRule", "sourceDescription")}


def fetch(runtime, action, **args):
    method = _METHODS[action]
    require(runtime, method)
    payload = {camel(k): v for k, v in args.items()}
    for key in ("filter", "exclude"):
        if key in payload:
            payload[key] = _filter(payload[key])
    if "anyOf" in payload:
        payload["anyOf"] = list(map(_filter, payload["anyOf"]))
    if action == "search":
        payload.setdefault("pageSize", 100)
    for key in ("pageSize", "maxDepth"):
        if key in payload:
            payload[key] = str(payload[key])
    result = runtime.api.read(method, payload)
    if not result["sessionId"] or result["sessionId"] != payload.get("sessionId", result["sessionId"]):
        raise invalid("The Data Catalog session changed")
    if action == "search":
        page(result, "results", payload)
    return result


def read(runtime, action, **args):
    if args.get("page_token") and not args.get("session_id"):
        raise InputContractError("Continue a catalog search with its session_id and page_token")
    result = dict(fetch(runtime, action, **args))
    response = {"ok": True, "session_id": result.pop("sessionId"), "untrusted_content": True}
    if action == "rules":
        response["rules"] = {k: result[k] for k in ("documentationRules", "domainRules", "termsRules", "tagsRules")}
    else:
        if action == "search":
            response["next_page_token"] = result.pop("nextPageToken") or None
            response["page_exhausted"] = not response["next_page_token"]
        if action == "assets":
            urns = [a["urn"] for a in result["assets"]]
            if len(set(urns)) != len(urns) or set(urns) - set(args["asset_urns"]):
                raise invalid("Duplicate or unexpected asset URN")
            response["missing_urns"] = sorted(set(args["asset_urns"]) - set(urns))
        response.update({k: _fields(result[k]) for k in (
            "tags", "classifications", "terms", "glossaries", "domains", "assets", "edges", "results"
        ) if k in result})
    check_portable(response)
    return response


def current_assets(runtime, session, urns):
    rows = fetch(runtime, "assets", session_id=session, asset_urns=urns, view="FULL", include_seen=True)["assets"]
    result = {a["urn"]: a for a in rows}
    if (len(rows) != len(urns) or set(result) != set(urns) or len(result) != len(urns)
            or any(a["serviceAccessDenied"] or a["view"] != "FULL" or a.get("cached") for a in rows)):
        raise DataLensSafetyError("Every asset needs a fresh, accessible, full record for metadata changes")
    return result


def markup(runtime, session, kind, *, name=None, identifier=None):
    """Resolve a resource by exact ID even when a type spans several search pages."""
    args = {"session_id": session, "filter": {"types": [kind.upper()]}, "view": "FULL", "include_seen": True}
    if name is not None:
        args["query"] = name
    seen = set()
    matches = []
    for _ in range(50):
        result = fetch(runtime, "search", **args)
        for item in result["results"]:
            if item.get("item") != kind:
                raise invalid("Unexpected catalog resource type for a focused search")
            value = item[kind]
            if (value["id"] == identifier if identifier is not None else value["name"] == name):
                if not value["id"] or value.get("cached"):
                    raise DataLensSafetyError("Review a fresh catalog record with an explicit ID")
                matches.append(value)
        token = result["nextPageToken"]
        if not token:
            return matches
        if token in seen:
            raise invalid("Catalog search did not advance")
        seen.add(token)
        args["page_token"] = token
    raise DataLensSafetyError("Catalog search is incomplete. Narrow the review before making changes")
