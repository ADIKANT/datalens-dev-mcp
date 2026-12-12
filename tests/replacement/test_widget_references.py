"""Insight bindings use generated widget tab IDs, never IDs from a different page."""

import json
from copy import deepcopy

import pytest
from test_advice_scope import _document
from test_legacy_authoring import legacy_site, provider
from test_public_provider_writes import _stub

from datalens_dev_mcp.api.schemas import OperationRegistry
from datalens_dev_mcp.api.sdk_adapter import prepare_dashboard_wire
from datalens_dev_mcp.authoring.validation import validate_drafts

BOTH = ["yacloud", "enterprise"]


def dashboard():
    return {
        "name": "Page",
        "object_type": "dashboard",
        "client_ref": "view",
        "dashboard": {
            "tabs": [
                {
                    "title": "First",
                    "tab_id": "page",
                    "items": [
                        {
                            "kind": "neuro_widget",
                            "item_id": "analysis",
                            "title": "Comparison",
                            "at": [0, 7, 36, 5],
                            "prompt": "Compare the two totals",
                            "show_title": True,
                            "show_actions": False,
                            "background": {"light": "#eeeeee", "dark": "#101010"},
                            "sources": [{"item_id": "measures", "chart_id": "volume"}, {"item_id": "score"}],
                        },
                        {
                            "kind": "chart_group",
                            "item_id": "measures",
                            "at": [0, 0, 18, 7],
                            "charts": [
                                {"chart_id": "volume", "title": "Total", "order": 2, "hint": "Total volume"},
                                {
                                    "chart_id": "direction",
                                    "title": "Trend",
                                    "order": 1,
                                    "main": True,
                                    "hint": "Trend by day",
                                },
                            ],
                        },
                        {
                            "kind": "chart",
                            "item_id": "score",
                            "chart_id": "ratio",
                            "title": "Score",
                            "hint": "Percentage",
                            "at": [18, 0, 18, 7],
                        },
                    ],
                },
                {
                    "title": "Second",
                    "tab_id": "other",
                    "items": [
                        {
                            "kind": "chart",
                            "item_id": "elsewhere",
                            "chart_id": "external",
                            "title": "Unavailable",
                            "hint": "Another page",
                            "at": [0, 0, 18, 7],
                        }
                    ],
                },
            ]
        },
    }


@pytest.mark.parametrize("edition", BOTH)
@pytest.mark.parametrize("version", ["2", "3"])
def test_dashboard_analysis_compiles_only_selected_chart_tabs(installation, monkeypatch, edition, version):
    if version == "2":
        site = legacy_site(installation, edition, "Dashboard")
        provider(site, "Dashboard")
    else:
        site = installation(edition)
        _stub(site, "Dashboard", True, monkeypatch)
    draft = dashboard()
    old = version == "2" and edition == "enterprise"
    if old:
        item = draft["dashboard"]["tabs"][0]["items"][0]
        item["sources"].pop()
        del item["show_actions"]
    before = deepcopy(draft)
    validation = validate_drafts([draft], installation=edition, registry=site.registry)
    assert validation["ok"], validation
    result = site.invoke(
        "object_create", drafts=[draft], destination={"workbook_id": "book"}, operation_id="create-insight"
    )
    assert result["ok"], result
    assert draft == before
    requests = [body for method, body in site.calls if method == "createDashboard"]
    assert len(requests) == 1
    tab = requests[0]["entry"]["data"]["tabs"][0]
    items = {row["id"]: row for row in tab["items"]}
    assert items["analysis"]["type"] == "neuro_widget"
    analysis = items["analysis"]["data"]
    volume = items["measures"]["data"]["tabs"][1]
    assert volume["chartId"] == "volume"
    assert "sources" not in analysis and analysis["hideTitle"] is False
    assert analysis["backgroundSettings"]["color"]["dark"] == "#101010"
    if old:
        assert analysis["widgetTabId"] == volume["id"] and "widgetTabIds" not in analysis
        assert "hideActions" not in analysis
    else:
        assert analysis["widgetTabIds"] == [volume["id"], items["score"]["data"]["tabs"][0]["id"]]
        assert "widgetTabId" not in analysis and analysis["hideActions"] is True
    assert any(w["code"] == "insight_data_use" for w in result["warnings"])
    assert all("Compare the two totals" not in str(w) for w in result.get("warnings", []))


@pytest.mark.parametrize(
    "sources",
    [
        [],
        [{"item_id": "elsewhere"}],
        [{"item_id": "analysis"}],
        [{"item_id": "measures"}],
        [{"item_id": "score"}, {"item_id": "score"}],
        [{"item_id": "measures", "chart_id": "ratio"}],
        [{"item_id": "score", "connection_id": "unexpected"}],
        [{"item_id": "score"}] * 6,
    ],
)
def test_unresolved_or_ambiguous_source_never_reaches_the_provider(installation, sources):
    site = installation("yacloud")
    draft = dashboard()
    draft["dashboard"]["tabs"][0]["items"][0]["sources"] = sources
    result = site.invoke("object_create", drafts=[draft], destination={"workbook_id": "book"}, operation_id="blocked")
    assert not result["ok"] and not site.calls
    assert "sources" in str(result)


def test_missing_array_and_unsupported_action_checked_before_dispatch():
    draft = dashboard()
    registry = OperationRegistry.load("enterprise", "2")
    item = draft["dashboard"]["tabs"][0]["items"][0]
    item.pop("show_actions")
    with pytest.raises(ValueError, match="one chart"):
        prepare_dashboard_wire(draft, {"workbook_id": "book"}, installation="enterprise", registry=registry)
    item["sources"].pop()
    item["show_actions"] = True
    with pytest.raises(ValueError, match="show_actions"):
        prepare_dashboard_wire(draft, {"workbook_id": "book"}, installation="enterprise", registry=registry)
    reg = deepcopy(OperationRegistry.load("enterprise"))
    branches = reg.schemas["DashTabItemV2"]["oneOf"]
    branches[:] = [b for b in branches if "neuro_widget" not in json.dumps(b)]
    with pytest.raises(ValueError, match="native_feature_unavailable"):
        prepare_dashboard_wire(draft, {"workbook_id": "book"}, installation="enterprise", registry=reg)


def _analysis(**reference):
    return {
        "id": "analysis",
        "type": "neuro_widget",
        "namespace": "default",
        "data": {"hideTitle": False, "prompt": "Summarize", **reference},
    }


@pytest.mark.parametrize("edition", BOTH)
@pytest.mark.parametrize("has_array", [True, False])
def test_migrate_legacy_input_only_on_new_dashboard_item(installation, monkeypatch, edition, has_array):
    site, doc, _ = _document(installation, monkeypatch, edition, "dashboard")
    target = {"object_type": "dashboard", "object_id": "dashboard"}
    item = _analysis(widgetTabId="left0")
    if has_array:
        item["data"]["widgetTabIds"] = ["left1", "right0"]
    tab = {
        "id": "page",
        "items": {"add": [item]},
        "layout": {"add": [{"i": "analysis", "w": 24, "x": 0, "y": 8, "h": 3}]},
    }
    change = {"dashboard_patch": {"tabs": [tab]}}
    diff = site.invoke("object_diff", **target, **change, include_proposed=True)
    assert diff["ok"], diff
    after = diff["proposed"].get("entry", diff["proposed"])["data"]["tabs"][0]["items"][-1]["data"]
    assert after.get("widgetTabIds") == (["left1", "right0"] if has_array else ["left0"])
    assert "widgetTabId" not in after and item["data"]["widgetTabId"] == "left0"
    saved = site.invoke(
        "object_update", changes=[{**target, **change, "expected_revision": doc["savedId"]}], operation_id="add-widget"
    )
    assert saved["ok"], saved
    new = doc["data"]["tabs"][0]["items"][-1]["data"]
    assert new == after
    assert next(body for method, body in site.calls if method == "updateDashboard")["entry"]["data"] == doc["data"]


@pytest.mark.parametrize("edition", BOTH)
@pytest.mark.parametrize("kind", ["dashboard", "report"])
def test_missing_local_chart_reference_blocks_diff_and_save(installation, monkeypatch, edition, kind):
    site, doc, group = _document(installation, monkeypatch, edition, kind)
    reference = {"widgetTabIds": ["right1"]} if kind == "dashboard" else {"widgetTabId": "right1"}
    group["items"].append(_analysis(**reference))
    group["layout"].append({"i": "analysis", "x": 0, "y": 8, "w": 24, "h": 3})
    if kind == "dashboard":
        change = {
            "dashboard_patch": {
                "tabs": [{"id": "page", "items": {"update": [{"id": "right", "charts": {"remove": ["right1"]}}]}}]
            }
        }
    else:
        change = {
            "report_patch": {
                "edits": [{"item_id": "analysis", "group_id": "slide", "data": {"widgetTabId": "missing-tab"}}]
            }
        }
    target = {"object_id": kind, "object_type": kind}
    diff = site.invoke("object_diff", **target, **change)
    saved = site.invoke(
        "object_update", changes=[{**target, **change, "expected_revision": doc["savedId"]}], operation_id="missing"
    )
    assert not diff["ok"] and not saved["ok"]
    assert all(method.startswith("get") for method, _ in site.calls)
    assert "widgetTabId" in str(diff)


@pytest.mark.parametrize("edition", BOTH)
def test_import_uses_the_same_checked_references_without_mutating_input(installation, monkeypatch, edition):
    site = installation(edition)
    original = deepcopy(_stub(site, "Dashboard", True, monkeypatch))
    group = original["entry"]["data"]["tabs"][0]
    from test_advice_scope import _widget

    group["items"] = [_widget("trend"), _analysis(widgetTabId="trend1")]
    group["layout"] = [{"i": item["id"], "x": i * 12, "y": 0, "w": 12, "h": 6} for i, item in enumerate(group["items"])]
    draft = {"name": "Page", "client_ref": "new", "object_type": "dashboard", "snapshot": original}
    broken = deepcopy(draft)
    broken["snapshot"]["entry"]["data"]["tabs"][0]["items"][1]["data"]["widgetTabId"] = "absent"
    bad = validate_drafts([broken], installation=edition, registry=site.registry)
    assert not bad["ok"] and "widgetTabId" in str(bad)
    result = site.invoke("object_create", drafts=[broken], destination={"workbook_id": "book"}, operation_id="bad")
    assert not result["ok"] and not site.calls
    good = validate_drafts([draft], installation=edition, registry=site.registry)
    assert good["ok"], good
    saved = site.invoke("object_create", drafts=[draft], destination={"workbook_id": "book"}, operation_id="copy")
    assert saved["ok"], saved
    assert group["items"][1] == _analysis(widgetTabId="trend1")
    assert site.calls[0][1]["entry"]["data"]["tabs"][0]["items"][1] == _analysis(widgetTabIds=["trend1"])


@pytest.mark.parametrize("kind", ["dashboard", "report"])
def test_existing_insight_effect_is_scoped_to_its_actual_inputs(installation, monkeypatch, kind):
    site, _, group = _document(installation, monkeypatch, "enterprise", kind)
    reference = {"widgetTabIds": ["right1"]} if kind == "dashboard" else {"widgetTabId": "right1"}
    group["items"].append(_analysis(**reference))
    group["layout"].append({"i": "analysis", "x": 0, "y": 8, "w": 24, "h": 3})
    target = {"object_type": kind, "object_id": kind}
    from test_advice_scope import _edit

    def warnings(**fields):
        diff = site.invoke("object_diff", **target, **_edit(kind, fields))
        assert diff["ok"], diff
        return [row for row in diff["warnings"] if row["code"] == "insight_data_use"]

    assert warnings(title="New chart title") == []
    (diagnostic,) = warnings(chartId="new-analysis-source")
    assert "items/2" in diagnostic["path"]
    assert "Summarize" not in str(diagnostic)
    assert all(method.startswith("get") for method, _ in site.calls)


def test_insight_validation_resolves_batch_references_and_repeated_chart_occurrences():
    from datalens_dev_mcp.dashboard.composition import bind_object_references, object_references

    draft = dashboard()
    item, group, _ = draft["dashboard"]["tabs"][0]["items"]
    item["sources"][0]["chart_id"] = {"$object_ref": "one"}
    for chart in group["charts"]:
        chart["chart_id"] = {"$object_ref": "one"}
    assert set(object_references(draft)) == {"one"}
    with pytest.raises(ValueError, match="sources"):
        prepare_dashboard_wire(
            bind_object_references(draft, {"one": "same"}), {"workbook_id": "book"}, installation="yacloud"
        )
    item["sources"][0]["tab_title"] = "Total"
    bound = bind_object_references(draft, {"one": "same"})
    body = json.loads(prepare_dashboard_wire(bound, {"workbook_id": "book"}, installation="yacloud"))
    items = {x["id"]: x["data"] for x in body["entry"]["data"]["tabs"][0]["items"]}
    assert items["analysis"]["widgetTabIds"][0] == items["measures"]["tabs"][1]["id"]
    assert "tab_title" not in str(body)


@pytest.mark.parametrize("edition", BOTH)
def test_remove_view_keeps_connections_to_unaffected_charts(installation, monkeypatch, edition):
    site, doc, group = _document(installation, monkeypatch, edition, "dashboard")
    target = {"object_type": "dashboard", "object_id": "dashboard"}
    stale = {"from": "left0", "to": "right1"}
    kept = {"from": "left1", "to": "right0", "kind": "ignore"}
    group["connections"] = [{**stale, "kind": "ignore"}, deepcopy(kept)]
    page = {
        "id": "page",
        "items": {"update": [{"id": "right", "charts": {"remove": ["right1"]}}]},
    }
    change = {"dashboard_patch": {"tabs": [page]}}
    checked = site.invoke("object_diff", **target, **change)
    assert not checked["ok"] and "connections" in str(checked)
    bad = site.invoke(
        "object_update", changes=[{**target, **change, "expected_revision": doc["savedId"]}], operation_id="unresolved"
    )
    assert not bad["ok"] and all(m.startswith("get") for m, _ in site.calls)
    page["connections"] = {"remove": [stale]}
    good = site.invoke(
        "object_update", changes=[{**target, **change, "expected_revision": doc["savedId"]}], operation_id="addressed"
    )
    assert good["ok"], good
    assert doc["data"]["tabs"][0]["connections"] == [kept]


@pytest.mark.parametrize("edition", BOTH)
def test_invalid_insight_snapshot_in_batch_prevents_earlier_draft_write(installation, monkeypatch, edition):
    site = installation(edition)
    state = deepcopy(_stub(site, "Dashboard", True, monkeypatch))
    page = state["entry"]["data"]["tabs"][0]
    page["items"].append(_analysis(widgetTabId="not-present"))
    page["layout"].append({"i": "analysis", "x": 0, "y": 5, "w": 24, "h": 5})
    broken = {"name": "Copy", "client_ref": "copy", "object_type": "dashboard", "snapshot": state}
    result = site.invoke(
        "object_create", drafts=[dashboard(), broken], destination={"workbook_id": "book"}, operation_id="batch"
    )
    assert not result["ok"] and not site.calls


@pytest.mark.parametrize("edition", BOTH)
def test_static_compilation_respects_the_installed_insight_limit(edition):
    registry = deepcopy(OperationRegistry.load(edition))
    item = next(row for row in registry.schemas["DashTabItemV2"]["oneOf"] if "neuro_widget" in json.dumps(row))
    item["properties"]["data"]["properties"]["widgetTabIds"]["maxItems"] = 1
    draft = dashboard()
    rejected = validate_drafts([draft], installation=edition, registry=registry)
    assert not rejected["ok"] and "createDashboard" in str(rejected)
    draft["dashboard"]["tabs"][0]["items"][0]["sources"].pop()
    assert validate_drafts([draft], installation=edition, registry=registry)["ok"]


@pytest.mark.parametrize("key", ["id", "entry_id", "dashboardId", "dashboard_id"])
def test_snapshot_identity_aliases_remain_compatible_with_the_pinned_sdk(key):
    from test_sdk_v3_transport import dashboard_state

    from datalens_dev_mcp.api.sdk_adapter import prepare_dashboard_import

    original = dashboard_state()
    entry = original["entry"]
    entry[key] = entry.pop("entryId")
    imported = prepare_dashboard_import(original, OperationRegistry.load("yacloud"))
    assert imported == original and "entryId" not in original["entry"]
