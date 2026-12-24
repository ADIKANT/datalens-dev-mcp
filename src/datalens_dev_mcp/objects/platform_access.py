"""Common profile, access and pagination checks for DataLens Platform resources."""

from __future__ import annotations

from datalens_dev_mcp.api.discovery import unavailable
from datalens_dev_mcp.api.errors import DataLensSafetyError, InputContractError
from datalens_dev_mcp.api.private import check_portable
from datalens_dev_mcp.objects.inventory import fingerprint
from datalens_dev_mcp.objects.navigation import invalid, tenant_details
from datalens_dev_mcp.objects.preview import check_preview


def require(runtime, method: str, *, mutate: bool = False):
    caps = runtime.api.capabilities
    if caps:
        caps.require(method)
    registry = caps.registry if caps else runtime.api.operation_registry
    if method not in registry.catalog()["operations"] or not registry.get(method)["implemented"]:
        raise unavailable("not_available_in_installation", "No matching Platform contract on this installation", method)
    if mutate:
        if caps:
            caps.require("getLakehouseOperation")
        elif "getLakehouseOperation" not in registry.catalog()["operations"]:
            raise unavailable("not_available_in_installation", "No operation status contract for this resource")
    if (
        (mutate or "dlpEnabled" not in runtime.tenant_features)
        and "getTenantDetails" in registry.catalog()["operations"]
        and (
            not caps
            or caps.state("getTenantDetails") == "available"
            or runtime.config.installation == "yacloud"
            and caps.state("getTenantDetails") == "unverified"
        )
    ):
        runtime.tenant_features["tenant_id"] = tenant_details(runtime)["tenant_id"]
    if runtime.tenant_features.get("dlpEnabled") is False:
        raise unavailable("feature_disabled", "The selected tenant has disabled DataLens Platform", method)
    return registry


def check_tenant(runtime, row):
    tenant = runtime.config.tenant_id or runtime.tenant_features.get("tenant_id")
    if (tenant and row.get("tenantId") and tenant != row["tenantId"]) or (
        runtime.config.org_id and row.get("organizationId") and runtime.config.org_id != row["organizationId"]
    ):
        raise unavailable("scope_mismatch", "The resource belongs to another tenant or organization")


def permission(row, role):
    """An extensible boolean map is evidence only for the named access it actually contains."""
    rights = row.get("permissions") or {}
    if rights.get(role) is False:
        raise DataLensSafetyError("Missing resource permission for " + role)
    return rights.get(role) is True


def authorized(review, digest, grants):
    check_preview(review, digest)
    if grants.get("confirmed_delete") != review.get("confirmed_delete"):
        raise DataLensSafetyError("Use the exact target from the current deletion review")
    for key in review["required_authority"]:
        if grants.get(key) is not True:
            raise DataLensSafetyError("The reviewed effect requires explicit authority for " + key)


def page_options(data, *, strings=False):
    params = {
        wire: data[k]
        for k, wire in (
            ("filters", "filter"),
            ("page_token", "pageToken"),
            ("include_permissions", "includePermissions"),
            ("collection_id", "collectionId"),
            ("environment_id", "cloudEnvironmentId"),
            ("sort_by", "sortBy"),
            ("reverse_order", "reverseOrder"),
        )
        if k in data
    }
    count = data.get("page_size", 100)
    params["pageSize"] = str(count) if strings else count
    return params


def page(data, key, args):
    token = data.get("nextPageToken") or None
    if token and token == args.get("pageToken"):
        raise invalid("A Platform page repeated its own token")
    if len(data[key]) > int(args.get("pageSize", 100)):
        raise invalid("A Platform response exceeded the requested page size")
    return {"ok": True, "items": data[key], "complete": not token, "next_page_token": token}


def inventory(fetch, key, args=None, *, identifier="id"):
    """Stop on incomplete evidence rather than drawing a conclusion from the first page."""
    args = {"pageSize": 100, **(args or {})}
    seen = set()
    items = {}
    for _ in range(50):
        result = page(fetch(args), key, args)
        for row in result["items"]:
            ref = row.get(identifier)
            if not ref or ref in items:
                raise invalid("Duplicate or missing resource identifier in the inventory")
            items[ref] = row
        if result["complete"]:
            return items
        token = result["next_page_token"]
        if token in seen:
            raise invalid("The resource inventory did not progress")
        seen.add(token)
        args = {**args, "pageToken": token}
    raise DataLensSafetyError("Inventory exceeded the review page budget. Resource effects remain unverified")


def unique_name(items, name, *, exclude=None):
    if not name.strip() or name != name.strip() or any(c in name for c in "\r\n\x00"):
        raise InputContractError("Expected a resource name without boundary spaces or control characters")
    if any(r.get("id") != exclude and r.get("name", "").casefold() == name.casefold() for r in items.values()):
        raise DataLensSafetyError("A resource with this name already exists in the selected scope")


def projected(fields):
    """Persist only field names and expected digests. Do not keep raw resource configurations."""
    check_portable(fields)
    return {k: fingerprint(v) for k, v in fields.items()}


def matches(actual, expected):
    return all(k in actual and fingerprint(actual[k]) == digest for k, digest in expected.items())
