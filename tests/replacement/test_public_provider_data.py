"""Proof from the closed stdio contracts through the synthetic provider boundary."""

import base64

import pytest
from test_enterprise_installation import spec


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize("variant", range(3))
def test_chart_data_distinguishes_api_shapes_and_results(installation, edition, variant):
    site = installation(edition)
    reply = site.sample("getChartData", variant=variant)
    table = {"schema": [{"name": "count", "type": "integer"}], "rows": [[0], [1], [None]]}
    if variant == 2:
        table["schema"][0].pop("type")
    reply["results"] = [table]
    if variant == 2 and edition == "yacloud":
        reply["results"].append({"rawData": {"data": {"revision": "snapshot"}}})
    site.routes["getChartData"] = reply
    opts = {"params": {"region": ["north"]}, "chart_id": "chart"}
    expected = {"params": opts["params"], "chartId": "chart"}
    if edition == "yacloud":
        opts["branch"] = "saved"
        expected["branch"] = "saved"
    else:
        assert site.invoke("chart_data", **opts)["code"] == "unverified"
        site.runtime.capabilities.apply(spec(edition, "getChartData"))
        assert not site.invoke("chart_data", **opts, branch="saved")["ok"]
        assert not site.calls
    result = site.invoke("chart_data", **opts)
    assert result["ok"] and result["results"] == reply["results"] and not result["visual_verified"], result
    assert site.calls == [("getChartData", expected)]


@pytest.mark.parametrize("kind,route", [("chart", "getChartScreenshot"), ("dashboard", "getDashScreenshot")])
def test_inline_screenshot_is_not_browser_acceptance(installation, kind, route, tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    site = installation()
    data = base64.b64encode(b"\x89PNG\r\n\x1a\nexample").decode()
    site.routes[route] = {"data": data}
    result = site.invoke("screenshot", object_type=kind, object_id="sample123abcd", inline_base64=True)
    assert result["ok"] and not result["visual_verified"], result
    assert site.calls[-1][0] == route
    assert site.calls[-1][1]["base64"] and not site.calls[-1][1]["s3"]


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_entry_state_and_scoped_history(installation, edition):
    site = installation(edition)
    data = {"params": {"department": ["example"]}}
    site.routes.update(
        createEntryState={"hash": "sample"},
        getEntryState={"hash": "sample", "entryId": "board00000001", "data": data, "createdAt": "2026-01-01T00:00:00Z"},
        getRevisions={"entries": [dict(site.sample("getRevisions")["entries"][0], revId="ref")]},
        getEntriesRelations={"relations": []},
    )
    if edition == "enterprise":
        site.runtime.capabilities.apply(
            spec(edition, "getEntryState", "createEntryState", "getRevisions", "getEntriesRelations")
        )
    created = site.invoke("entry_state_create", entry_id="board00000001", data=data)
    assert created["readback_verified"] and created["interactive_verified"] is False, created
    actual = site.invoke("entry_state_get", entry_id="board00000001", state_hash="sample")
    assert actual["ok"], actual
    assert site.invoke("object_revisions", entry_id="board00000001", rev_ids=["ref"])["ok"]
    assert site.calls[-1][1]["revIds"] == ["ref"]
    assert site.invoke("object_relations", object_id="board00000001", direction="to")["ok"]
    assert site.calls[-1][1]["entryIds"] == ["board00000001"]


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_selector_link_read_is_scoped_to_its_snapshot_and_never_reapplies(installation, request, edition):
    site = installation() if edition == "yacloud" else request.getfixturevalue("enterprise_26_10")
    entry = "board00000001"
    expected = []
    for key, region in [("before", "North"), ("early", "North"), ("current", "South"), ("before", "North")]:
        data = {"params": {"area": [region]}, "tab": "Overview"}
        site.routes["getEntryState"] = {
            "entryId": entry, "hash": key, "data": data, "createdAt": "2026-01-01T00:00:00Z"
        }
        result = site.invoke("entry_state_get", entry_id=entry, state_hash=key)
        expected.append(("getEntryState", {"entryId": entry, "hash": key}))
        assert result["ok"] and result["state_hash"] == key and result["data"] == data
        assert result["visual_verified"] is False and result["interactive_verified"] is False

    # A response for the right dashboard but a different snapshot cannot verify this link.
    mismatch = site.invoke("entry_state_get", entry_id=entry, state_hash="current")
    assert not mismatch["ok"] and mismatch["code"] == "invalid_response" and "data" not in mismatch
    assert site.calls == [*expected, ("getEntryState", {"entryId": entry, "hash": "current"})]
