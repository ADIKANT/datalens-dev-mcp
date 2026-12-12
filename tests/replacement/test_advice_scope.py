"""Per-chart advice belongs to the resolved tab, including report slides."""

from copy import deepcopy

import pytest
from test_public_provider_writes import _stub
from test_report_lifecycle import report_site

from datalens_dev_mcp.authoring.advice import advice
from datalens_dev_mcp.authoring.validation import validate_drafts


def _widget(name):
    return {
        "id": name,
        "namespace": "default",
        "type": "widget",
        "data": {
            "hideTitle": False,
            "tabs": [
                {
                    "id": name + str(i),
                    "chartId": "chart-" + name + str(i),
                    "isDefault": i == 0,
                    "title": "Measures",
                    "params": {},
                }
                for i in range(2)
            ],
        },
    }


def _document(installation, monkeypatch, edition, kind):
    if kind == "report":
        site, doc = report_site(installation, edition)
        group = doc["data"]["slideGroups"][0]
    else:
        site = installation(edition)
        doc = _stub(site, "Dashboard", False, monkeypatch)["entry"]
        group = doc["data"]["tabs"][0]
        group["id"] = "page"
    group["items"] = [_widget("left"), _widget("right")]
    group["layout"] = [{"i": item["id"], "x": i * 12, "y": 0, "w": 12, "h": 8} for i, item in enumerate(group["items"])]
    group["items"][1]["data"]["tabs"][1].update(hint="Count per day", enableHint=True)
    return site, doc, group


def _edit(kind, fields):
    if kind == "report":
        return {
            "report_patch": {"edits": [{"group_id": "slide", "item_id": "right", "tab_id": "right1", "data": fields}]}
        }
    widgets = {"update": [{"id": "right", "charts": {"update": [{"id": "right1", "patch": fields}]}}]}
    return {"dashboard_patch": {"tabs": [{"id": "page", "items": widgets}]}}


def _warnings(body):
    return [row["path"] for row in body.get("warnings", []) if row["code"] == "widget_hint_missing"]


@pytest.mark.parametrize("kind", ["dashboard", "report"])
@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_hint_diagnostics_follow_addressed_tab_through_diff_and_save(installation, monkeypatch, edition, kind):
    site, doc, group = _document(installation, monkeypatch, edition, kind)
    target = {"object_type": kind, "object_id": kind}
    untouched = deepcopy(group["items"][0])
    edit = _edit(kind, {"enableHint": False})
    diff = site.invoke("object_diff", **target, **edit)
    assert diff["ok"], diff
    saved = site.invoke(
        "object_update", changes=[{**target, **edit, "expected_revision": doc["savedId"]}], operation_id="change-hint"
    )
    assert saved["ok"], saved
    key = "slideGroups" if kind == "report" else "tabs"
    assert doc["data"][key][0]["items"][0] == untouched
    path = f"{kind}/data/{key}/0/items/1/data/tabs/1/hint"
    assert _warnings(diff) == [path]
    assert _warnings(saved) == ["changes/0/" + path]
    same = site.invoke("object_diff", **target, **edit)
    assert same["ok"] and same["changed_field_count"] == 0 and not _warnings(same)
    fixed = site.invoke("object_diff", **target, **_edit(kind, {"enableHint": True}))
    assert fixed["ok"] and not _warnings(fixed)


@pytest.mark.parametrize("kind", ["dashboard", "report"])
def test_native_advice_selects_by_id_when_reordered(kind):
    section = "tabs" if kind == "dashboard" else "slideGroups"
    left, right = _widget("left"), _widget("right")
    current = {"data": {section: [{"id": "group", "items": [left, right]}]}}
    proposed = deepcopy(current)
    edited = proposed["data"][section][0]["items"]
    edited.reverse()
    edited[1]["data"]["tabs"].reverse()
    assert _warnings({"warnings": advice(proposed, current=current)}) == []
    edited[1]["data"]["tabs"][0].update(title="Adjusted", description="A different field")
    assert _warnings({"warnings": advice(proposed, current=current)}) == [
        f"{kind}/data/{section}/0/items/1/data/tabs/0/hint"
    ]


def test_report_creation_uses_same_hint_policy(installation, monkeypatch):
    site, doc, _ = _document(installation, monkeypatch, "yacloud", "report")
    draft = {"client_ref": "slides", "object_type": "report", "name": "Slides", "report": {"data": doc["data"]}}
    checked = validate_drafts([draft])
    assert checked["ok"], checked
    saved = site.invoke("object_create", drafts=[draft], destination={"workbook_id": "book"}, operation_id="slides")
    assert saved["ok"], saved
    paths = [f"drafts/0/report/data/slideGroups/0/items/{i}/data/tabs/{j}/hint" for i, j in [(0, 0), (0, 1), (1, 0)]]
    assert _warnings(checked) == _warnings(saved) == paths


def test_automatic_selector_width_counts_toward_row_budget():
    members = [
        {"item_id": "date", "param_name": "period", "element": "input", "title": "Period", "width_percent": 94},
        {"item_id": "name", "param_name": "group", "element": "input", "title": "Group"},
    ]
    draft = {
        "object_type": "dashboard",
        "client_ref": "controls",
        "name": "Panel",
        "dashboard": {
            "tabs": [
                {
                    "title": "Page",
                    "items": [{"item_id": "filters", "kind": "selector_group", "at": [0, 0, 36], "members": members}],
                }
            ]
        },
    }
    checked = validate_drafts([draft])
    assert checked["ok"], checked
    notices = [w for w in checked["warnings"] if w["code"] == "selector_row_overflow"]
    assert len(notices) == 1 and "95%" in notices[0]["message"]
    members[1]["row"] = 2
    assert not any(w["code"] == "selector_row_overflow" for w in validate_drafts([draft])["warnings"])
