"""Audit capability is explicit and response metadata cannot carry connection secrets."""

import json

import pytest

from datalens_dev_mcp.api.errors import DataLensApiError


@pytest.mark.parametrize("edition,total", [("yacloud", 16), ("enterprise", 14)])
def test_reviewed_header_allowlist_and_no_leak_into_ordinary_reads(installation, edition, total):
    site = installation(edition)
    allowed = {
        row["method"]
        for row in site.registry.list()
        if any(h.get("name") == "x-dl-audit-mode" for h in row["parameters"])
    }
    assert len(allowed) == total
    originals = []
    original = site.call

    def capture(method, payload, headers):
        originals.append((method, headers.get("x-dl-audit-mode")))
        return original(method, payload, headers)

    site.call = capture
    from datalens_dev_mcp.api.audit import AUDIT_METHODS

    assert allowed <= AUDIT_METHODS
    for method in sorted(allowed):
        site.routes[method] = site.sample(method)
        if method == "getQLChart":
            site.routes[method] = {"entry": {"entryId": "test", "scope": "widget", "type": "ql"}}
        body = site.sample(method, response=False)
        if method == "getDataset":
            site.routes[method]["id"] = body["datasetId"]
        site.runtime.api.read(method, body, audit_mode=True)
    assert all(value == "true" for _, value in originals)
    assert {method for method, _ in originals} == allowed
    with pytest.raises((DataLensApiError, ValueError)):
        site.runtime.api.read("getLicenses", {}, audit_mode=True)
    site.runtime.api.read("getEntries", {"ids": ["x"]})
    assert originals[-1] == ("getEntries", None)
    assert len(originals) == total + 1


def test_audit_requires_explicit_scope_and_avoids_credential_slots(installation):
    site = installation()
    sample = site.sample("getConnection")
    sample["token"] = "synthetic-credential"
    site.routes["getConnection"] = sample
    assert not site.invoke("audit", action="connection", object_id="example")["ok"]
    assert not site.invoke("audit", action="connection", object_id="example", audit_mode=False)["ok"]
    assert not site.invoke("audit", action="connection", object_id="example", headers={"x-dl-audit-mode": "true"})["ok"]
    assert not site.calls
    result = site.invoke("audit", action="connection", object_id="example", audit_mode=True)
    assert result["ok"] and result["audit_mode"] and "synthetic-credential" not in json.dumps(result), result
    site.routes["getConnection"] = DataLensApiError("denied", http_status=403, response_received=True)
    assert (
        site.invoke("audit", action="connection", object_id="example", audit_mode=True)["code"] == "permission_denied"
    )


@pytest.mark.parametrize("installation", ["3", "2"], indirect=True, ids=["v3", "v2"])
def test_updates_are_scoped_per_page_and_user_audit_is_enterprise_only(installation):
    site = installation()
    row = site.sample("getAuditEntriesUpdates")["entries"][0]
    site.routes["getAuditEntriesUpdates"] = {
        "entries": [dict(row, entryId="one"), dict(row, entryId="two")],
        "nextPageToken": "more",
    }
    opts = {
        "action": "updates",
        "start": "2026-01-01T00:00:00Z",
        "end": "2026-02-01T00:00:00+03:00",
        "entry_ids": ["one"],
    }
    assert not site.invoke("audit", **{**opts, "start": "2026-02-01T00:00:00Z"})["ok"]
    assert not site.invoke("audit", **{**opts, "start": "bad"})["ok"]
    assert not site.calls
    page = site.invoke("audit", **opts)
    assert [x["entryId"] for x in page["items"]] == ["one"] and page["next_page_token"] == "more"
    assert "entryIds" not in site.calls[0][1]
    args = {"action": "user_permissions", "entry_ids": ["sample"], "user_id": "u"}
    assert not site.invoke("audit", **args)["ok"]
    alternate = installation("enterprise")
    alternate.routes["getAuditEntryPermissionsForUser"] = {"sample": {"error": "NOT_FOUND"}}
    reply = alternate.invoke("audit", **args)
    assert reply["ok"] and not reply["complete"]
    assert not alternate.invoke("audit", action="revisions", audit_mode=True, entry_id="e")["ok"]
    assert len(alternate.calls) == 1
