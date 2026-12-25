"""Read-only catalog navigation. Page tokens and numeric offsets have different wire contracts."""

from __future__ import annotations

from typing import Any

from datalens_dev_mcp.api.discovery import unavailable
from datalens_dev_mcp.api.errors import DataLensApiError, InputContractError


def invalid(message: str) -> DataLensApiError:
    return DataLensApiError(
        message, remote_code="invalid_response", stage="response_validation", response_received=True
    )


def folder_path(runtime, path: str) -> str:
    if "foldersEnabled" not in runtime.tenant_features:
        caps = runtime.api.capabilities
        if caps:
            caps.refresh()
        registry = caps.registry if caps else runtime.api.operation_registry
        if "getTenantDetails" in registry.catalog()["operations"] and (
            not caps or caps.state("getTenantDetails") == "available"
        ):
            tenant_details(runtime)
    if runtime.tenant_features.get("foldersEnabled") is False:
        raise unavailable("feature_disabled", "This installation has disabled folder navigation")
    if (
        not isinstance(path, str)
        or any(ord(ch) < 32 for ch in path)
        or any(part in {".", ".."} for part in path.split("/"))
        or "\\" in path
    ):
        raise InputContractError("Expected a native DataLens folder path")
    return path


def inventory_filters(options: dict, *, entries=False) -> dict:
    """Build one provider filter without leaking MCP-only controls."""
    fields = {"only_my": "onlyMy", "include_permissions": "includePermissionsInfo"}
    if entries:
        fields.update(
            created_by="createdBy",
            scope="scope",
            scopes="scopes",
            ids="ids",
            type="type",
            exclude_locked="excludeLocked",
            include_links="includeLinks",
            ignore_shared="ignoreSharedEntries",
            ignore_workbooks="ignoreWorkbookEntries",
        )
    else:
        fields.update(collection_id="collectionId", filter_string="filterString", mode="mode")
    request = {key: options[field] for field, key in fields.items() if field in options}
    if "order_direction" in options and "order_field" not in options:
        raise InputContractError("order_direction requires order_field")
    if entries and "name" in options:
        request["filters"] = {"name": options["name"]}
    if "order_field" in options:
        direction = options.get("order_direction", "asc")
        if entries:
            request["orderBy"] = {"direction": direction, "field": options["order_field"]}
        else:
            request.update(orderField=options["order_field"], orderDirection=direction)
    return request


def _metadata(row: dict) -> dict:
    # Do not widen an inventory read into connection details, chart code or signed URLs.
    return {k: v for k, v in row.items() if k not in {"data", "meta", "unversionedData", "lockToken"}}


def _page(raw, field, options, *, page=None) -> dict:
    items = raw[field]
    if len(items) > options.get("page_size", 100):
        raise invalid("Provider returned more inventory items than requested")
    result = {"ok": True, "items": [_metadata(x) for x in items]}
    if page is not None:
        result.update(
            complete=not raw["hasNextPage"],
            next_page=page + 1 if raw["hasNextPage"] else None,
            breadcrumbs=raw["breadCrumbs"],
        )
    else:
        token = raw.get("nextPageToken") or None
        if token and token == options.get("page_token"):
            raise invalid("Inventory repeated the requested page token")
        result.update(complete=token is None, next_page_token=token)
    return result


def _paging(options, token="pageToken"):
    return {
        "pageSize": options.get("page_size", 100),
        **({token: options["page_token"]} if "page_token" in options else {}),
    }


def _by_ids(rows: list[dict], field: str, requested: list[str]) -> dict:
    seen = {}
    for row in rows:
        key = row[field]
        if key not in requested or key in seen:
            raise invalid("Unexpected or duplicate identity in provider batch")
        seen[key] = _metadata(row)
    return {
        "ok": True,
        "items": [seen[x] for x in requested if x in seen],
        "unresolved": [x for x in requested if x not in seen],
        "complete": len(seen) == len(requested),
    }


def _scope_filters(api, method, request):
    from datalens_dev_mcp.api.schemas import resolve

    caps = api.capabilities
    if caps:
        caps.require(method)
    registry = caps.registry if caps else api.operation_registry
    props = resolve(registry.get(method)["request_schema"], registry.schemas).get("properties", {})
    if "scopes" in request and "scopes" not in props and "scope" in props:
        if len(request["scopes"]) != 1 or "scope" in request:
            raise unavailable("unsupported_version", f"{method} accepts only one scope", method)
        request["scope"] = request.pop("scopes")[0]
    if (
        isinstance(request.get("type"), list)
        and resolve(props.get("type", {}), registry.schemas).get("type") == "string"
    ):
        if len(request["type"]) != 1:
            raise unavailable("unsupported_version", f"{method} accepts only one type", method)
        request["type"] = request["type"][0]
    return request


def navigation(runtime: Any, action: str, **options) -> dict:
    api = runtime.api
    if action == "entries":
        request = {**inventory_filters(options, entries=True), **_paging(options)}
        raw = api.read("getEntries", _scope_filters(api, "getEntries", request))
        if "ids" in request and not {item["entryId"] for item in raw["entries"]} <= set(request["ids"]):
            raise invalid("getEntries returned an unrequested entry ID")
        result = _page(raw, "entries", options)
        if "ids" in request:
            found = {item["entryId"] for item in result["items"]}
            result["not_on_page"] = [key for key in request["ids"] if key not in found]
        return result
    if action == "directory":
        path = folder_path(runtime, options.get("path", ""))
        page = options.get("page", 0)
        request = {**inventory_filters(options, entries=True), "page": page, **_paging(options)}
        if path:
            request["path"] = path
        return _page(
            api.read("listDirectory", _scope_filters(api, "listDirectory", request)), "entries", options, page=page
        )
    if action == "suggest":
        rows = api.read("dlsSuggest", {"searchText": options["search_text"]})
        return {
            "ok": True,
            "items": [{k: row[k] for k in ("name", "title", "type", "cloud_user_id") if k in row} for row in rows],
            "complete": None,
        }
    if action == "favorites":
        request = _paging(options)
        if "entity_types" in options:
            request["entityTypes"] = options["entity_types"]
        return _page(api.read("listFavorites", request), "entities", options)
    if action == "favorite_status":
        entities = [{"entityId": x["entity_id"], "entityType": x["entity_type"]} for x in options["entities"]]
        rows = api.read("checkFavorites", {"entities": entities})
        expected = {(x["entityId"], x["entityType"]) for x in entities}
        received = {(x["entityId"], x["entityType"]) for x in rows}
        if not received <= expected or len(rows) != len(received):
            raise invalid("Unexpected favorite identities")
        return {"ok": True, "items": rows, "complete": received == expected}
    raise InputContractError("Unknown navigation action")


def collection_page(api: Any, options: dict, *, retain_workbooks=frozenset()) -> dict:
    request = {**inventory_filters(options), **_paging(options, token="page")}
    raw = api.read("getCollectionContent", request)
    page = _page(raw, "items", options)
    # Only an internal preservation check needs the exact workbook metadata.
    # Public collection reads always keep the filtered projection.
    if retain_workbooks:
        for index, row in enumerate(raw["items"]):
            if row.get("entity") == "workbook" and row.get("workbookId") in retain_workbooks:
                page["items"][index] = row
    return page


def collections(runtime: Any, action: str, **options) -> dict:
    api = runtime.api
    if action == "root_permissions":
        return {"ok": True, "permissions": api.read("getRootCollectionPermissions", {})}
    if action == "collection":
        row = api.read("getCollection", inventory_filters(options))
        if row["collectionId"] != options["collection_id"]:
            raise invalid("Collection ID mismatch")
        return {"ok": True, "collection": _metadata(row)}
    if action == "breadcrumbs":
        rows = api.read("getCollectionBreadcrumbs", inventory_filters(options))
        return {"ok": True, "items": [_metadata(x) for x in rows], "complete": True}
    if action == "collections":
        ids = options["collection_ids"]
        return _by_ids(api.read("getCollectionsByIds", {"collectionIds": ids}), "collectionId", ids)
    if action == "workbooks":
        ids = options["workbook_ids"]
        return _by_ids(api.read("getWorkbooksByIds", {"workbookIds": ids}), "workbookId", ids)
    if action == "content":
        return collection_page(api, options)
    raise InputContractError("Unknown collection action")


def tenant_details(runtime):
    row = runtime.api.read("getTenantDetails", {})
    expected_org = runtime.config.org_id
    if (expected_org and row.get("orgId") and row["orgId"] != expected_org) or (
        runtime.config.tenant_id and row["tenantId"] != runtime.config.tenant_id
    ):
        raise unavailable("scope_mismatch", "Tenant response belongs to a different installation scope")
    # Retain only documented flags, never a provider response or user profile.
    runtime.tenant_features = {key: row[key] for key in ("dlpEnabled", "foldersEnabled")}
    runtime.tenant_features["settings"] = {
        k: v for k, v in row["settings"].items() if v is None or isinstance(v, (int, float, bool, str))
    }
    return {"ok": True, "tenant_id": row["tenantId"], "organization_id": row.get("orgId"), **runtime.tenant_features}
