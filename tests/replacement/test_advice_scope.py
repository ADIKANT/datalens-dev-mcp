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
        {"item_id": "date", "param_name": "period", "element": "input", "title": "Period", "width_percent": 99},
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
    assert len(notices) == 1 and "100%" in notices[0]["message"]
    members[1]["row"] = 2
    assert not any(w["code"] == "selector_row_overflow" for w in validate_drafts([draft])["warnings"])


@pytest.mark.parametrize(
    "hint",
    [
        "По горизонтали доход. По вертикали число заказов.",
        "На вертикальной оси срок, на горизонтальной оси стоимость.",
        "По горизонтали число операций. По оси У сумма.",
        "X — расходы, Y — объем выпуска.",
    ],
)
@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_parallel_axis_wording_is_advisory_in_diff_and_save(installation, monkeypatch, hint, edition):
    site, doc, _ = _document(installation, monkeypatch, edition, "dashboard")
    target = {"object_type": "dashboard", "object_id": "dashboard"}
    edit = _edit("dashboard", {"hint": hint})
    diff = site.invoke("object_diff", **target, **edit)
    assert diff["ok"], diff
    saved = site.invoke(
        "object_update", changes=[{**target, **edit, "expected_revision": doc["savedId"]}], operation_id="axis-note"
    )
    assert saved["ok"], saved
    path = "dashboard/data/tabs/0/items/1/data/tabs/1/hint"
    for result, prefix in ((diff, ""), (saved, "changes/0/")):
        assert [r["path"] for r in result["warnings"] if r["code"] == "widget_hint_axes_only"] == [prefix + path]
    assert doc["data"]["tabs"][0]["items"][1]["data"]["tabs"][1]["hint"] == hint


@pytest.mark.parametrize(
    "hint",
    [
        "Ось Х общая для всех линий. На оси X видны только завершенные недели.",
        "По горизонтали срок. По вертикали цена. Сравните предложения с одинаковым сроком.",
        "Ось X показывает цену. Ось Y показывает срок. Справа внизу дорогие и быстрые заказы.",
        "Ось X показывает расходы. Ось Y показывает выручку. Чем выше точка, тем больше доход.",
    ],
)
def test_axis_mentions_alone_do_not_imply_poor_copy(hint):
    item = {"kind": "chart_group", "charts": [{"title": "Срок", "hint": hint}]}
    assert not advice({"dashboard": {"tabs": [{"items": [item]}]}})


def test_repeated_title_is_scoped_to_new_or_changed_copy():
    item = _widget("example")
    first, second = item["data"]["tabs"]
    first.update(hint="Result per day", enableHint=True)
    second.update(title="Продажи за месяц", hint="  ПРОДАЖИ за\nмесяц. ", enableHint=True)
    obj = {"data": {"slideGroups": [{"id": "one", "items": [item]}]}}
    path = "report/data/slideGroups/0/items/0/data/tabs/1/hint"
    assert [(row["code"], row["path"]) for row in advice(obj)] == [("widget_hint_repeats_title", path)]
    before = deepcopy(obj)
    second["params"] = {"region": ["A"]}
    assert not advice(obj, current=before)
    second["chartId"] = "changed"
    assert [r["code"] for r in advice(obj, current=before)] == ["widget_hint_repeats_title"]
    second.update(hint="Выручка за месяц за вычетом возвратов.")
    assert not advice(obj, current=before)
    assert before["data"]["slideGroups"][0]["items"][0]["data"]["tabs"][1]["params"] == {}


def test_changed_parameters_leave_existing_copy_alone():
    item = _widget("original")
    first, second = item["data"]["tabs"]
    first.update(title="Запасы на конец")
    second.update(hint="Ось X и ось Y", enableHint=True)
    obj = {"data": {"tabs": [{"id": "page", "items": [item]}]}}
    before = deepcopy(obj)
    for tab in (first, second):
        tab["params"] = {"channel": ["A"]}
    assert not advice(obj, current=before)


def test_status_separator_advice_checks_visible_copy_and_preserves_source_data():
    items = [
        {"kind": "title", "title": "Апрель \u00b7 май"},
        {"kind": "text", "text": "[Период](https://example.org) &middot; Вручную"},
        {"kind": "chart_group", "charts": [{"title": "Итог", "hint": "План &#183; факт"}]},
    ]
    draft = {"dashboard": {"tabs": [{"items": items}]}}
    assert [w["path"] for w in advice(draft) if w["code"] == "widget_copy_separator"] == [
        "dashboard/tabs/0/items/0/title",
        "dashboard/tabs/0/items/1/text",
        "dashboard/tabs/0/items/2/charts/0/hint",
    ]
    saved = {"data": {"tabs": [{"id": "tab", "items": [
        {"id": "note", "type": "text", "data": {"text": "Срез \u00b7 вручную"}},
        {"id": "heading", "type": "title", "data": {"text": "Расход, кВт\u00b7ч"}},
    ]}]}}
    proposed = deepcopy(saved)
    proposed["data"]["tabs"][0]["items"].reverse()
    assert not advice(proposed, current=saved)
    proposed["data"]["tabs"][0]["items"][0]["data"]["text"] = "Май &#xB7; прогноз"
    assert [(w["code"], w["path"]) for w in advice(proposed, current=saved)] == [
        ("widget_copy_separator", "dashboard/data/tabs/0/items/0/data/text")
    ]


def test_separator_advice_on_composed_editor_labels_excludes_fixed_values_and_comments():
    from datalens_dev_mcp.editor.analysis import source_advice

    code = """const imported = ['A \u00b7 B', 'кВт\u00b7ч'];
// Input \u00b7 value
const label = name + ' \u00b7 ' + amount;
const tooltip = `${day} &middot; ${label}`;
const unit = amount + ' кВт\u00b7ч';
const heading = parts.join(' \u00b7 ');
const source = data.find(' \u00b7 ');"""
    assert [(w["code"], w["path"]) for w in source_advice(code, "tabs/prepare.js")] == [
        ("widget_copy_separator", "tabs/prepare.js/3"),
        ("widget_copy_separator", "tabs/prepare.js/4"),
        ("widget_copy_separator", "tabs/prepare.js/6"),
    ]
    assert not source_advice(code, "tabs/sources.js")


def test_hint_edit_preserves_existing_title_separator():
    item = _widget("original")
    first = item["data"]["tabs"][0]
    first.update(title="A \u00b7 B", hint="Per day", enableHint=True)
    obj = {"data": {"tabs": [{"id": "page", "items": [item]}]}}
    before = deepcopy(obj)
    first.update(hint="Average for the period")
    assert not advice(obj, current=before)
    first.update(hint="Today &middot; yesterday")
    assert [w["path"] for w in advice(obj, current=before)] == [
        "dashboard/data/tabs/0/items/0/data/tabs/0/hint"
    ]
