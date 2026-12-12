import pytest

from datalens_dev_mcp.api.errors import DataLensApiError


def license_type(site):
    return "creator" if site.config.installation == "enterprise" and site.config.api_version == "2" else "viewer"


def licenses(site, active=2, limit=9):
    limits = {
        "current": {
            "type": "regular",
            "value": limit,
            "activeLicensesCount": active,
            "startedAt": "2026-01-01T00:00:00Z",
        },
        "next": None,
    }
    stored = {}

    def read(p):
        return {"licenses": [row for k, row in stored.items() if "userIds" not in p or k in p["userIds"]]}

    def change(p):
        limits["next"] = {**limits["current"], "value": p["value"], "startedAt": "2027-01-01T00:00:00Z"}
        return limits

    def assign(p):
        result = []
        for k in p["userIds"]:
            row = {
                **site.sample("assignLicenses")[0],
                "userId": k,
                "licenseId": "grant-" + k,
                "licenseType": license_type(site),
                "isActive": True,
            }
            stored[k] = {**row, "lastLoginAt": None}
            result.append(row)
        return result

    site.routes.update(getLicenses=read, getLicensesLimit=limits, assignLicenses=assign, setLicenseLimit=change)
    return limits, stored


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize("installation", ["3", "2"], indirect=True, ids=["v3", "v2"])
def test_filter_inventory_validates_limits_sort_and_cursor(installation, edition):
    site = installation(edition)
    _, stored = licenses(site)
    site.routes["assignLicenses"]({"userIds": ["first"]})
    if license_type(site) == "viewer":
        stored["first"].update(isQuarantined=True, quarantineEndsAt="2027-01-01T00:00:00Z")
    assert not site.invoke("admin_inventory", limit=2.2)["ok"]
    assert not site.invoke("admin_inventory", limit=201)["ok"]
    assert not site.calls
    result = site.invoke(
        "admin_inventory",
        limit=10,
        page_token="more",
        sort_by="updatedAt",
        order="desc",
        status="active",
        user_ids=["first"],
    )
    assert result["licenses"]["licenses"][0]["licenseType"] == license_type(site)
    if license_type(site) == "viewer":
        assert result["licenses"]["licenses"][0]["isQuarantined"]
    assert (
        "getLicenses",
        {
            "limit": 10,
            "pageToken": "more",
            "sortBy": "updatedAt",
            "order": "desc",
            "status": "active",
            "userIds": ["first"],
        },
    ) in site.calls
    assert not site.invoke("admin_assign_licenses", user_ids=["first"])["ok"]
    assert all(m != "assignLicenses" for m, _ in site.calls)


@pytest.mark.parametrize("edition", ["enterprise", "yacloud"])
@pytest.mark.parametrize("installation", ["3", "2"], indirect=True, ids=["v3", "v2"])
def test_current_and_next_limit_review_and_readback(installation, edition):
    site = installation(edition)
    limits, _ = licenses(site, active=2, limit=3)
    preview = site.invoke("admin_license_preview", action="assign", user_ids=["first", "next"])
    assert preview["exceeds_current_limit"] and not preview["can_assign"]
    assert not site.invoke("admin_assign_licenses", user_ids=["first", "next"])["ok"]
    limits["current"]["value"] = 5
    args = {"action": "set_limit", "value": 10}
    plan = site.invoke("admin_license_preview", **args)
    assert plan["financial_effect"] and plan["limits"] == limits
    required = {"change": args, "provider_scope": plan["provider_scope"], "preview_digest": plan["preview_digest"]}
    assert not site.invoke("admin_set_license_limit", **{**required, "change": {**args, "value": 11}})["ok"]
    changed = site.invoke("admin_set_license_limit", **required)
    assert changed["readback_verified"] and changed["limits"]["next"]["value"] == 10, changed
    assigned = site.invoke("admin_assign_licenses", user_ids=["first", "next"], operation_id="test-license")
    assert assigned["ok"] and assigned["readback_verified"], assigned
    assert [r["licenseType"] for r in assigned["result"]] == [license_type(site)] * 2
    assert [p for m, p in site.calls if m == "assignLicenses"] == [{"userIds": ["first", "next"]}]


def test_partial_unknown_or_rejected_grants_are_never_replayed(installation):
    site = installation()
    licenses(site)
    normal = site.routes["assignLicenses"]
    site.routes["assignLicenses"] = lambda p: normal({"userIds": [p["userIds"][0]]})
    part = site.invoke("admin_assign_licenses", user_ids=["one", "two"], operation_id="partial")
    assert part["status"] == "partial_success" and part["unverified_user_ids"] == ["two"], part
    site.routes["assignLicenses"] = TimeoutError("lost")
    failure = site.invoke("admin_assign_licenses", user_ids=["three"], operation_id="unknown")
    assert failure["status"] == "write_outcome_unknown", failure
    assert not site.invoke("admin_assign_licenses", user_ids=["three"], operation_id="different")["ok"]
    site.routes["getLicensesLimit"] = DataLensApiError("denied", http_status=403, response_received=True)
    assert site.invoke("admin_assign_licenses", user_ids=["four"])["code"] == "permission_denied"
    assert [m for m, _ in site.calls].count("assignLicenses") == 2
