"""Dashboard raw deltas must address the same document for preview and save."""

import json
from copy import deepcopy

import pytest
from test_dashboard_controls_v3 import example
from test_l06_object_lifecycle import FakeBackend, FakeReader, rb, service
from test_public_provider_writes import _assert_success, _stub

from datalens_dev_mcp import server
from datalens_dev_mcp.api.sdk_adapter import prepare_dashboard_wire

TARGET = {"object_type": "dashboard", "object_id": "dashboard"}


def rejected(patch, expected_path, operation_id):
    args = {**TARGET, "patch": patch}
    original = deepcopy(args)
    diff = server.call_tool("dl_object_diff", {**args, "include_proposed": True})
    saved = server.call_tool("dl_object_update", {
        "changes": [{**args, "expected_revision": "saved"}], "operation_id": operation_id,
    })
    assert diff["isError"] and saved["isError"]
    preview = diff["structuredContent"]
    assert "proposed" not in preview and "changes" not in preview
    result = saved["structuredContent"]["results"][0]
    for failure in (preview, result):
        assert failure["code"] == "input_error"
        assert failure["dispatch_state"] == "not_dispatched" and failure["effect_outcome"] == "not_applied"
        assert expected_path in failure["error"] and "dashboard_patch" in failure["error"]
    assert preview["error"] == result["error"]
    assert args == original and "private-value" not in str((diff, saved))


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize("first", ["patch", "dashboard_patch"])
def test_raw_button_reset_matches_addressed_preview_and_saves_once(installation, request, monkeypatch, edition, first):
    site = installation() if edition == "yacloud" else request.getfixturevalue("enterprise_26_10")
    state = _stub(site, "Dashboard", False, monkeypatch)
    draft = example({"element": "select", "options": ["North", "South"], "default_value": "North"})
    tab = draft["dashboard"]["tabs"][0]
    tab["tab_id"] = "page"
    tab["items"][0]["apply_button"] = True
    body = prepare_dashboard_wire(draft, {"workbook_id": "book"}, installation=edition, registry=site.registry)
    state["entry"]["data"] = json.loads(body)["entry"]["data"]
    site.registry.validate("getDashboard", state, response=True)
    before = deepcopy(state)
    tabs = deepcopy(state["entry"]["data"]["tabs"])
    tabs[0]["items"][0]["data"]["buttonReset"] = False
    flat = {"data": {"tabs": tabs}}
    rejected(flat, "patch.entry.data", "wrong-level")
    rejected({**flat, "entry": flat}, "patch.entry.data", "both-levels")
    assert state == before and all(method == "getDashboard" for method, _ in site.calls)

    raw = {**TARGET, "patch": {"entry": flat}}
    addressed = {**TARGET, "dashboard_patch": {"tabs": [{"id": "page", "items": {
        "update": [{"id": "controls", "patch": {"data": {"buttonReset": False}}}],
    }}]}}
    result = site.invoke("object_diff", **raw, include_proposed=True)
    native = site.invoke("object_diff", **addressed, include_proposed=True)
    assert result["ok"] and native["ok"]
    assert result["proposed"] == native["proposed"] and result["proposed"]["entry"]["data"]["tabs"] == tabs
    assert [row["path"] for row in result["changes"]] == ["/entry/data/tabs"]
    assert [row["path"] for row in native["changes"]] == ["/entry/data/tabs/0/items/0/data/buttonReset"]
    assert result["warnings"] == native["warnings"]
    assert [w["path"] for w in result["warnings"] if w["code"] == "selector_apply_unverified"] == [
        "dashboard/data/tabs/0/items/0/data/buttonApply"]
    assert state == before
    change, repeat = (raw, addressed) if first == "patch" else (addressed, raw)
    saved = site.invoke("object_update", changes=[{**change, "expected_revision": "saved"}], operation_id="correct")
    _assert_success(site, saved, "updateDashboard")
    assert saved["results"][0]["write_verified"] and not saved["results"][0]["readback_diff"]
    assert state["entry"]["data"] == {**before["entry"]["data"], "tabs": tabs}
    assert state["entry"]["publishedId"] == before["entry"]["publishedId"]
    again = site.invoke("object_update", changes=[{**repeat, "expected_revision": "next"}], operation_id="same")
    assert again["results"][0]["code"] == "no_change"
    assert [method for method, _ in site.calls if method != "getDashboard"] == ["updateDashboard"]


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_addressed_alignment_uses_the_active_contract_and_preserves_neighbors(installation, request, monkeypatch, edition):
    site = installation() if edition == "yacloud" else request.getfixturevalue("enterprise_26_10")
    state = _stub(site, "Dashboard", False, monkeypatch)
    draft = example({"element": "input"})
    tab = draft["dashboard"]["tabs"][0]
    tab["tab_id"] = "page"
    tab["items"].append({"kind": "title", "item_id": "title", "title": "Sales", "at": [0, 4, 36, 2],
                         "size": "l", "show_in_toc": True, "hint": "Units per day."})
    body = prepare_dashboard_wire(draft, {"workbook_id": "book"}, installation=edition, registry=site.registry)
    state["entry"]["data"] = json.loads(body)["entry"]["data"]
    before = deepcopy(state)
    change = {**TARGET, "dashboard_patch": {"tabs": [{"id": "page", "items": {
        "update": [{"id": "title", "patch": {"data": {"horizontalAlignment": "center"}}}],
    }}]}}
    preview = site.invoke("object_diff", **change, include_proposed=True)
    assert state == before
    saved = site.invoke("object_update", changes=[{**change, "expected_revision": "saved"}], operation_id="alignment")
    if edition == "enterprise":
        assert not preview["ok"] and "native_feature_unavailable" in str(preview)
        assert saved["results"][0]["dispatch_state"] == "not_dispatched" and state == before
        assert all(method == "getDashboard" for method, _ in site.calls)
        return
    expected = before["entry"]["data"]
    expected["tabs"][0]["items"][1]["data"]["horizontalAlignment"] = "center"
    assert preview["proposed"]["entry"]["data"] == expected
    _assert_success(site, saved, "updateDashboard")
    assert state["entry"]["data"] == expected and saved["results"][0]["write_verified"]
    assert state["entry"]["publishedId"] == before["entry"]["publishedId"]


def test_root_snapshot_rejects_an_extra_entry_and_keeps_root_edits(tmp_path, monkeypatch):
    initial = {"entryId": "dashboard", "name": "Old", "annotation": {"description": "First"},
               "data": {"tabs": [{"id": "one", "title": "Old"}], "settings": {"untouched": True}}}
    delta = {"data": {"tabs": [{"id": "one", "title": "New"}]}}
    expected = deepcopy(initial)
    expected["data"]["tabs"][0]["title"] = "New"
    key = ("dashboard", "dashboard", "saved")
    before = rb("dashboard", "dashboard", "saved", initial)
    reader = FakeReader({key: [before]})
    backend = FakeBackend([{"object_id": "dashboard"}])
    writer = service(tmp_path, reader, backend)
    monkeypatch.setattr(server, "default_mutation_service", lambda: writer)
    rejected({"entry": delta}, "patch.data", "extra-entry")
    rejected({**delta, "entry": delta}, "patch.data", "mixed-root")
    rejected({"entry": {"annotation": {"description": "private-value"}}}, "patch.annotation", "wrapped-note")
    rejected(delta["data"], "patch.data.tabs", "missing-data")
    rejected({"object": delta}, "patch.data", "result-envelope")
    assert backend.calls == []
    raw = server.dl_object_diff(**TARGET, patch=delta, include_proposed=True)
    addressed = {"tabs": [{"id": "one", "patch": {"title": "New"}}]}
    native = server.dl_object_diff(**TARGET, dashboard_patch=addressed, include_proposed=True)
    assert raw["proposed"] == native["proposed"] == expected
    assert [v["path"] for v in raw["changes"]] == ["/data/tabs"]
    reader.replies[key] = [before, rb("dashboard", "dashboard", "next", expected)]
    saved = server.dl_object_update(changes=[{**TARGET, "patch": delta, "expected_revision": "saved"}])
    assert saved["status"] == "completed" and len(backend.calls) == 1
    assert backend.calls[0][1]["snapshot"] == expected
    assert initial["data"]["tabs"][0]["title"] == "Old"


def test_wrapped_content_cannot_be_split_across_levels_or_hide_behind_a_rename(tmp_path, monkeypatch):
    initial = {"name": "Old", "entry": {"entryId": "dashboard", "data": {"tabs": [{"id": "one"}]}}}
    reader = FakeReader({("dashboard", "dashboard", "saved"): [rb("dashboard", "dashboard", "saved", initial)]})
    backend = FakeBackend([{"object_id": "dashboard"}])
    writer = service(tmp_path, reader, backend)
    monkeypatch.setattr(server, "default_mutation_service", lambda: writer)
    note = {"description": "private-value"}
    rejected({"name": "New", "annotation": note}, "patch.entry.annotation", "wrong-note")
    rejected({"meta": {}, "entry": {"annotation": note}}, "patch.entry.meta", "mixed-meta")
    rejected({"entry": {"entry": {"data": {}}}}, "patch.entry.data", "double-entry")
    rejected({"entry": {"data": []}}, "patch.entry.data", "invalid-content")
    rejected({"entry": None}, "patch.entry", "null-entry")
    rejected({"entry": {"settings": {"private-value": 0}}}, "patch.entry.data.settings", "missing-container")
    assert not backend.calls
    change = {"name": "New", "entry": {"annotation": note}}
    diff = server.dl_object_diff(**TARGET, patch=change, include_proposed=True)
    assert diff["proposed"] == {"name": "New", "entry": {**initial["entry"], "annotation": note}}


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_v2_flat_read_can_edit_content_but_still_requires_addressed_tabs(installation, edition):
    from test_legacy_authoring import legacy_site, provider

    site = legacy_site(installation, edition, "Dashboard")
    state = provider(site, "Dashboard")
    target = {**TARGET, "object_id": "target"}
    original_tabs = deepcopy(state["data"]["tabs"])
    patch = {"data": {"description": "Reviewed"}}
    wrong = {"entry": patch}
    preview = site.invoke("object_diff", **target, patch=wrong)
    assert preview["code"] == "input_error" and "patch.data" in preview["error"]
    denied = site.invoke("object_update", changes=[{**target, "expected_revision": "saved", "patch": wrong}])
    assert denied["results"][0]["error"] == preview["error"]
    tabs = [{**original_tabs[0], "title": "Changed"}]
    unsafe = site.invoke("object_diff", **target, patch={"data": {"tabs": tabs}})
    assert not unsafe["ok"] and "dashboard_patch" in unsafe["error"]
    diff = site.invoke("object_diff", **target, patch=patch)
    assert diff["ok"] and [c["path"] for c in diff["changes"]] == ["/data/description"]
    assert all(m == "getDashboard" for m, _ in site.calls)
    saved = site.invoke("object_update", changes=[{**target, "expected_revision": "saved", "patch": patch}])
    _assert_success(site, saved, "updateDashboard")
    assert state["data"]["description"] == "Reviewed" and state["data"]["tabs"] == original_tabs


def test_batch_rejects_only_the_misplaced_change_and_keeps_nested_business_keys(tmp_path):
    first = {"data": {"tabs": [{"id": "one"}], "settings": {"globalParams": {}}}}
    params = {label: ["value"] for label in ("object", "entry", "tabs", "data", "settings")}
    updated = deepcopy(first)
    updated["data"]["settings"]["globalParams"] = params
    second = {"entry": {"data": {"tabs": [{"id": "two"}]}}}
    before = rb("dashboard", "two", "saved", second)
    reader = FakeReader({
        ("dashboard", "one", "saved"): [rb("dashboard", "one", "saved", first),
                                        rb("dashboard", "one", "next", updated)],
        ("dashboard", "two", "saved"): [before],
    })
    backend = FakeBackend([{"object_id": "one"}, {"object_id": "two"}])
    writer = service(tmp_path, reader, backend)
    valid = {**TARGET, "object_id": "one", "expected_revision": "saved",
             "patch": {"data": {"settings": {"globalParams": params}}}}
    wrong = {**TARGET, "object_id": "two", "expected_revision": "saved",
             "patch": {"annotation": {"description": "New"}}}
    for _ in range(2):
        outcome = writer.update_objects([valid, wrong], operation_id="mixed")
        assert outcome["status"] == "partial"
        good, bad = outcome["results"]
        assert good["status"] == "completed"
        assert bad["code"] == "input_error" and bad["effect_outcome"] == "not_applied"
        assert [body["snapshot"] for _, body in backend.calls] == [updated]

    fixed = {**wrong, "patch": {"entry": wrong["patch"]}}
    after = {"entry": {**second["entry"], **wrong["patch"]}}
    reader.replies[("dashboard", "two", "saved")] = [before, rb("dashboard", "two", "next", after)]
    assert writer.update_objects([fixed], operation_id="fixed")["ok"]
    assert [body["object_id"] for _, body in backend.calls] == ["one", "two"]
