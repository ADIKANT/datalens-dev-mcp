"""Account-level cost exposure and user-specific license checks.

The SDK 3.3.1 converter assumes creator licenses. Preserve viewer and quarantine fields as delivered
by the verified edition-specific provider contract.
"""

from datalens_dev_mcp.api.errors import DataLensApiError, DataLensSafetyError, InputContractError, UncertainWriteError
from datalens_dev_mcp.maintenance import admin_capabilities
from datalens_dev_mcp.objects.navigation import invalid
from datalens_dev_mcp.objects.preview import check_preview, check_scope, preview_result
from datalens_dev_mcp.operation_store import OperationStore


def _read(runtime, query):
    page = runtime.api.read("getLicenses", query)
    if "userIds" in query and any(row["userId"] not in query["userIds"] for row in page["licenses"]):
        raise invalid("License response contains an unexpected user")
    if runtime.config.tenant_id and any(row["tenantId"] != runtime.config.tenant_id for row in page["licenses"]):
        raise invalid("License tenant mismatch")
    return page


def inventory(runtime, **options):
    page = _read(
        runtime,
        {
            {"user_ids": "userIds", "page_token": "pageToken", "sort_by": "sortBy"}.get(k, k): v
            for k, v in options.items()
        },
    )
    return {
        **admin_capabilities(),
        "licenses": page,
        "limits": runtime.api.read("getLicensesLimit", {}),
        "next_page_token": page.get("nextPageToken"),
        "complete": not page.get("nextPageToken"),
    }


def _selected(runtime, user_ids):
    body = {"userIds": user_ids, "limit": 200}
    seen = set()
    grants = {}
    for _ in range(100):
        page = _read(runtime, body)
        for row in page["licenses"]:
            if row["licenseId"] in grants:
                raise invalid("Repeated license ID across pages")
            grants[row["licenseId"]] = row
        follow = page.get("nextPageToken")
        if not follow:
            return grants
        if follow in seen:
            raise invalid("License page-token cycle")
        seen.add(follow)
        body["pageToken"] = follow
    raise DataLensSafetyError("Incomplete license inventory. Narrow the authorized list")


def preview(runtime, action, **options):
    method = "assignLicenses" if action == "assign" else "setLicenseLimit"
    if runtime.api.capabilities:
        runtime.api.capabilities.require(method)
    change = {"action": action, **options}
    limits = runtime.api.read("getLicensesLimit", {})
    active = (limits.get("current") or {}).get("activeLicensesCount")
    exposure = {
        "limits": limits,
        "financial_effect": True,
        "active_licenses": active,
        "permission_verified": False,
        "cost_estimate": None,
        "billing_review": "Check the active tenant's plan, scheduled changes and seat pricing",
    }
    if action == "set_limit":
        value = options["value"]
        exposure.update(below_active_count=active is not None and value < active)
        return preview_result(runtime, change, evidence=limits, **exposure)
    grants = _selected(runtime, options["user_ids"])
    held = {row["userId"] for row in grants.values() if row["isActive"]}
    quarantined = {row["userId"] for row in grants.values() if row.get("isQuarantined")}
    new = sorted(set(options["user_ids"]) - held - quarantined)
    after = active + len(new) if active is not None else None

    def exceeds(key):
        limit = limits.get(key)
        return after > limit["value"] if after is not None and limit else None

    exposure.update(
        quarantined=sorted(quarantined),
        already_active=sorted(held),
        additional_users=new,
        projected_active=after,
        exceeds_current_limit=exceeds("current"),
        exceeds_scheduled_limit=exceeds("next"),
        can_assign=not quarantined and not held and exceeds("current") is not True,
    )
    # Login timestamps are immaterial to admission. A changed seat, expiry or quarantine is material.
    evidence = {
        k: {
            field: row.get(field)
            for field in ("userId", "licenseType", "isActive", "expiresAt", "isQuarantined", "quarantineEndsAt")
        }
        for k, row in grants.items()
    }
    return preview_result(runtime, change, evidence=[limits, evidence], **exposure)


def set_limit(runtime, change, provider_scope, preview_digest, operation_id=None):
    scope = check_scope(runtime, provider_scope)
    check_preview(preview(runtime, **change), preview_digest)
    store = OperationStore()
    with store.domain_claim(scope, operation_id, "license_limit", change, targets=("license_limit",)) as (
        record,
        prior,
    ):
        if prior:
            return prior
        value = change["value"]
        response = runtime.api.write("setLicenseLimit", {"value": value})
        summary = {"limits": response, "requested_value": value}
        store.finish_domain(record, summary, status="accepted")
        try:
            observed = runtime.api.read("getLicensesLimit", {})
        except DataLensApiError:
            observed = {}
        if (
            not observed
            or observed != response
            or not any(limit and limit["value"] == value for limit in observed.values())
        ):
            return store.finish_domain(
                record,
                summary,
                status="inconclusive",
                next_action="Recheck both limits before another financial action",
            )
        return store.finish_domain(record, summary, verified=True)


def assign(runtime, *, user_ids=None, assignments=None, operation_id=None, provider_scope=None, preview_digest=None):
    if (assignments is None) == (user_ids is None):
        raise InputContractError("Choose user_ids or unambiguous legacy assignments")
    if assignments is not None:
        user_ids = []
        for index, item in enumerate(assignments):
            if len(item) != 1 or next(iter(item)) not in {"userId", "user_id", "subjectId"}:
                raise InputContractError(
                    f"assignments/{index}: expected one user identifier without role or license overrides"
                )
            user_ids.append(next(iter(item.values())))
    if (
        not user_ids
        or len(user_ids) > 1000
        or not all(isinstance(i, str) and i.strip() == i and i for i in user_ids)
        or len(set(user_ids)) != len(user_ids)
    ):
        raise InputContractError("user_ids requires 1..1000 distinct nonempty identifiers")
    scope = runtime.config.scope_id() if provider_scope is None else check_scope(runtime, provider_scope)
    store = OperationStore()
    plan = preview(runtime, "assign", user_ids=user_ids)
    if preview_digest is not None:
        check_preview(plan, preview_digest)
    if not plan["can_assign"]:
        raise DataLensSafetyError(
            "Check existing grants, quarantine and remaining license capacity with dl_admin_license_preview"
        )
    with store.domain_claim(
        scope,
        operation_id,
        "license_assignment",
        {"users": sorted(user_ids)},
        targets=("license_limit", *["license:" + u for u in user_ids]),
    ) as (record, prior):
        if prior:
            return prior
        rows = runtime.api.write("assignLicenses", {"userIds": user_ids})
        assigned = {row["userId"] for row in rows}
        if (
            not assigned <= set(user_ids)
            or len(assigned) != len(rows)
            or len({r["licenseId"] for r in rows}) != len(rows)
            or runtime.config.tenant_id
            and any(row["tenantId"] != runtime.config.tenant_id for row in rows)
        ):
            raise UncertainWriteError(
                "License grant response does not match requested identities", method="assignLicenses"
            )
        summary = {"operation": "assign", "revoke_supported": False, "license_ids": [r["licenseId"] for r in rows]}
        store.finish_domain(record, summary, status="accepted")
        try:
            after = _selected(runtime, user_ids)
        except (DataLensApiError, DataLensSafetyError):
            after = {}
        verified = {
            row["userId"]
            for row in rows
            if row["isActive"]
            and not row.get("isQuarantined")
            and all(
                after.get(row["licenseId"], {}).get(k) == row.get(k)
                for k in ("userId", "licenseType", "isActive", "isQuarantined", "tenantId")
            )
        }
        missing = sorted(set(user_ids) - verified)
        if missing:
            summary["unverified_user_ids"] = missing
            status = "partial_success" if verified else "inconclusive"
            result = store.finish_domain(
                record,
                summary,
                status=status,
                next_action="Read the exact users and their license state. Do not repeat the assignment",
            )
        else:
            result = store.finish_domain(record, summary, verified=True)
        return {**result, "result": rows}
