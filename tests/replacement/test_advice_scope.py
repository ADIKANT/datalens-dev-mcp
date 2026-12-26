"""Per-chart advice belongs to the resolved tab, including report slides."""

import json
from copy import deepcopy

import pytest
from test_public_provider_writes import _stub
from test_report_lifecycle import report_site

from datalens_dev_mcp.authoring.advice import advice
from datalens_dev_mcp.authoring.validation import validate_drafts


def test_literal_sql_conditional_checks_only_arguments_of_the_same_call():
    from datalens_dev_mcp.editor.analysis import source_advice, sql_literal

    def issues(sql, tab="sources.js"):
        source = "// comparison\nconst query = " + sql_literal(sql) + ";"
        return [item for item in source_advice(source, "tabs/" + tab)
                if item["code"] == "sql_conditional_arity"]

    bad = ("WITH {mode:String} AS m\nSELECT min(if(m='private',\n"
           "  tuple(a,b), m='other', [3,4], if(flag,5,6))) FROM sample")
    found = issues(bad)
    assert len(found) == 1 and found[0]["path"].startswith("tabs/sources.js/")
    assert "multiIf" in found[0]["message"] and "private" not in str(found)
    assert issues("SELECT if(x,a,y,b,c)")
    assert not issues(bad.replace("min(if", "min(multiIf"))
    assert not issues("SELECT if(a, tuple(1,2,3), [4,5]) /* if(a,b,c,d,e) */")
    assert not issues("SELECT 'if(a,b,c,d,e)', if(x,'a,b,c',b)")
    assert not issues("SELECT if(a,b,c,d,e")
    assert not issues("SELECT 'unclosed if(a,b,c,d,e)")
    assert not issues(bad, "prepare.js")
    assert not issues("Show how to select if(a,b,c,d,e)")


def test_static_sql_checks_delimiters_across_fragments_without_assuming_dynamic_sql():
    from datalens_dev_mcp.editor.analysis import source_advice, sql_literal

    def issues(expression):
        return [w for w in source_advice("const query = " + expression + ";", "tabs/sources.js")
                if w["code"].startswith("sql_")]

    valid = ("WITH {k:String} AS key\nSELECT min(if(a,[1,2],if(b,[3],[4]))) AS n,\n"
             "       'not ) SQL' /* ) */ AS label FROM example")
    assert not issues(sql_literal(valid))
    broken = valid.replace(" AS n", ") AS n")
    for literal in (sql_literal(broken), "[" + json.dumps(broken) + "]"):
        warnings = issues(literal)
        assert [w["code"] for w in warnings] == ["sql_delimiter_mismatch"]
        assert "example" not in str(warnings)
    assert issues("'SELECT sum(x))'")
    assert issues("'SELECT sum(x'")
    assert not issues("'SELECT sum(' + expr + ')'")
    assert not issues("['SELECT sum(', expr, ')'].join('')")
    assert not issues("['SELECT sum(', 'y)']")
    assert not issues("'SELECT (x) AS y -- )'")


def test_canvas_width_and_control_advice_ignore_static_legends_icons_and_data():
    from datalens_dev_mcp.editor.analysis import source_advice

    def warnings(js):
        return [(w["code"], w["path"]) for w in source_advice(js, "tabs/prepare.js")
                if w["code"].startswith("editor_")]

    fixed = """const width = Math.max(size.width, categories.length * 80);
const canvas = 'width:100%;height:100%;min-width:' + width + 'px';
Editor.generateHtml('<svg style="' + canvas + '"></svg>');"""
    assert warnings(fixed) == [("editor_svg_fit_review", "tabs/prepare.js/2")]
    assert warnings(fixed.replace(" + width + ", " + (dense ? width : 0) + ")) == []
    assert warnings("Editor.generateHtml('<svg width=\"540\" height=\"250\"></svg>')") == [
        ("editor_svg_fit_review", "tabs/prepare.js/1")]
    for other in (
        '<div style="min-width:298px"><svg width="12"></svg></div>',
        '<table style="min-width:620px"></table><svg width="16"></svg>',
        '<svg width="700" style="width:100%"></svg>',
        '<div data-id="scale">Scale</div>',
    ):
        assert not warnings("Editor.generateHtml('" + other + "')")
    assert not warnings("// " + fixed.splitlines()[2])
    control = """const button = 'display:inline-flex;position:relative;z-index:1;' +
  'cursor:pointer;';
Editor.generateHtml('<span data-id="mode" style="' + button + '">List</span>');"""
    assert warnings(control) == [("editor_interaction_review", "tabs/prepare.js/2")]
    handler = "\nmodule.exports = {tooltip: tip, events: {click: wrapped}};"
    assert warnings(control + handler) == [("editor_hit_target_review", "tabs/prepare.js/2")]
    assert not warnings(control.replace("inline-flex", "table-cell") + handler)
    assert not warnings(control.replace("cursor:pointer;", "cursor:pointer;pointer-events:none;") + handler)
    assert not warnings(control.replace("z-index:1;", "") + handler)
    assert not warnings(control + "\nmodule.exports = {events: {click: wrapped}}")


def test_editor_tab_link_review_only_for_query_only_anchor_destinations():
    from datalens_dev_mcp.editor.analysis import source_advice

    def review(markup, path="tabs/prepare.js"):
        source = "const label = 'Go';\nconst body = " + markup + ";\nEditor.generateHtml(body);"
        return [w for w in source_advice(source, path) if w["code"] == "editor_query_link_review"]

    link = '<a href="?tab=example">Go</a>'
    for value in ("'" + link + "'", json.dumps(link), "`<A HREF = '?tab=${key}'>Go</A>`",
                  """'<a class="' + name + '" href="?tab=' + key + '">Go</a>'"""):
        result = review(value)
        assert len(result) == 1 and result[0]["path"] == "tabs/prepare.js/2"
        assert "example" not in str(result)
    for value in (link.replace("?", "https://example.org/report?"), link.replace("href", "data-href"),
                  '<span href="?tab=example">Go</span>', '<a title="href=?tab=example">Go</a>',
                  '[Go](?tab=example)', 'href="?tab=example"'):
        assert not review(json.dumps(value))
    assert not review("""'<a href="' + base + '?tab=' + key + '">Go</a>'""")
    assert not review(json.dumps(link), "tabs/sources.js")
    assert not source_advice("const sample = " + json.dumps(link), "tabs/prepare.js")


def test_editor_pager_review_distinguishes_button_order_from_screen_position():
    from datalens_dev_mcp.editor.analysis import source_advice

    def review(source):
        return [w for w in source_advice(source, "tabs/prepare.js") if w["code"] == "editor_paging_review"]

    page = """const buttons = '<div data-id="first" style="order:5">First</div>';
const render = () => Editor.generateHtml(
  '<div style="flex:1;overflow:auto">' + rows + '</div>' + buttons);
const events = {click: () => Chart.setState({...state, pageNumber: 1})};"""
    result = review(page)
    assert len(result) == 1 and result[0]["path"] == "tabs/prepare.js/3"
    assert "data-id" in result[0]["message"]
    fixed = page.replace("  '<div", "  buttons + '<div").replace(" + buttons);", ");")
    assert not review(fixed)
    assert not review(page.replace("overflow:auto", "overflow:hidden"))
    assert not review(page.replace("pageNumber", "selected"))
    assert not review(page.replace("Chart.setState", "save"))
    assert not review(page.replace("click:", "tooltip:"))


def test_selector_advice_follows_the_member_and_ignores_unrelated_edits():
    from test_authoring_standards import _item

    filters = {"kind": "selector_group", "item_id": "filters", "at": [0, 0, 36, 2], "members": [
        {"item_id": key, "title": key, "param_name": key, "element": "date", "is_range": True}
        for key in ("Ordered", "Delivered")]}
    filters["members"].append({"item_id": "region", "title": "Region", "param_name": "region", "element": "input"})
    filters["members"][0]["hint"] = "Only orders created during the specified range."
    tab = {"title": "Overview", "items": [filters]}
    draft = {"object_type": "dashboard", "name": "Example", "client_ref": "example", "dashboard": {"tabs": [tab]}}
    result = validate_drafts([draft])
    assert result["ok"], result
    assert [w["path"] for w in result["warnings"] if w["code"] == "selector_hint_missing"] == [
        "drafts/0/dashboard/tabs/0/items/0/members/1/hint"]
    native = {"id": "filters", "type": "group_control", "data": _item(filters)}
    snap = {"data": {"tabs": [{"id": "one", "globalItems": [native], "items": []}]}}
    previous = deepcopy(snap)
    native["data"]["group"].reverse()
    assert not advice(snap, current=previous)
    changed = native["data"]["group"][1]
    changed["title"] = "Delivery window"
    warnings = advice(snap, current=previous)
    assert [(w["code"], w["path"]) for w in warnings] == [
        ("selector_hint_missing", "dashboard/data/tabs/0/globalItems/0/data/group/1/source/hint")]
    changed["source"].update(showHint=True, hint="Filter actual deliveries. Leave empty for all delivery dates.")
    assert not advice(snap, current=previous)
    filters["members"].pop(0)
    assert not advice(draft)


def test_duplicate_views_and_repeated_layout_are_reviewed_without_moving_widgets():
    filters = {"kind": "selector_group", "item_id": "filters", "at": [0, 0, 36, 2], "members": [
        {"item_id": "mode", "title": "Metric", "param_name": "metric", "element": "select",
         "options": ["Cost", "Revenue"], "default_value": ["Cost"]}]}
    charts = [{"kind": "chart", "item_id": str(j), "title": title, "chart_id": title,
               "at": [0, 2 + 8 * j, 36, 8], "hint": "Aggregate by region and month"}
              for j, title in enumerate(["Cost", "Trend", "Details"])]
    tab = {"title": "First", "items": [filters, *charts]}
    other = deepcopy(tab)
    other["title"] = "Second"
    draft = {"dashboard": {"tabs": [tab, other]}}
    saved = deepcopy(draft)
    codes = {w["code"] for w in advice(draft)}
    assert {"selector_hint_missing", "selector_title_conflict", "repeated_tab_layout"} <= codes
    assert saved == draft
    # A separate overview card with that name above the selector is unrelated.
    above = dict(charts[0], chart_id="overview", at=[0, 0, 12, 5])
    later = dict(filters, at=[0, 5, 36, 2])
    assert not any(w["code"] == "selector_title_conflict"
                   for w in advice({"dashboard": {"tabs": [{"items": [above, later]}]}}))
    other["items"][-1]["at"] = [0, 18, 18, 8]
    for row in (tab, other):
        row["items"][0]["members"][0]["hint"] = "Choose a metric for the trend."
        row["items"][1]["title"] = "Selected metric"
    assert not advice(draft)
    charts[-1]["chart_id"] = "Trend"
    assert "duplicate_chart_view" in {w["code"] for w in advice(draft)}
    charts[-1]["params"] = {"year": ["2025"]}
    assert not advice(draft)


def test_existing_selector_review_checks_only_the_related_title_after_an_edit():
    def view(title):
        return {"id": "v", "chartId": "orders", "title": title, "hint": "Поступления за вычетом брака."}

    item = {"id": "w", "type": "widget", "data": {"tabs": [view("Доля брака по складам")]}}
    member = {"id": "field", "title": "Сравнить по", "source": {"elementType": "select",
              "acceptableValues": [{"title": "Доля брака"}, {"title": "Число поставок"}],
              "hint": "Меняет показатель на диаграмме по складам.", "showHint": True}}
    tab = {"id": "t", "layout": [{"i": "w", "x": 0, "y": 4, "w": 14, "h": 10},
                                 {"i": "control", "x": 0, "y": 2, "w": 14, "h": 2}],
           "items": [{"id": "control", "type": "group_control", "data": {"group": [member]}}, item]}
    doc = {"data": {"tabs": [tab]}}
    initial = deepcopy(doc)
    notice = [("selector_title_conflict", "dashboard/data/tabs/0/items/1/data/tabs/0/title")]
    assert [(w["code"], w["path"]) for w in advice(doc)] == notice
    assert not advice(doc, current=initial)
    item["data"]["tabs"][0]["title"] = "Сравнение складов"
    assert not advice(doc, current=initial)
    item["data"]["tabs"][0]["title"] = "Доля брака и число поставок"
    assert not advice(doc, current=initial)
    item["data"]["tabs"][0]["title"] = "Доля брака"
    assert [(w["code"], w["path"]) for w in advice(doc, current=initial)] == notice
    tab["connections"] = [{"kind": "ignore", "from": "v", "to": "field"}]
    assert not advice(doc, current=initial)
    tab["connections"] = [{"kind": "ignore", "from": "field", "to": "v"}]
    assert [(w["code"], w["path"]) for w in advice(doc, current=initial)] == notice
    tab["layout"][0]["x"] = 16
    assert not advice(doc)


@pytest.mark.parametrize(("title", "options", "conflict"), [
    ("Качество по участкам", ["Затраты на качество, %", "Брак, кг"], False),
    ("Как изменялось качество", ["Затраты на качество, %", "Число заявок"], False),
    ("Доля затрат в бюджете", ["Затраты на качество, %", "Списания, %"], True),
    ("Доля затрат в расходах", ["Затраты на качество, %", "Расходовано", "Возвраты"], True),
    ("Стоимость заказа", ["Сборка", "Заказано", "Доставлено"], False),
    ("Затраты и списания", ["Затраты на качество", "Списания"], False),
    ("Затраты на качество", ["Затраты на качество, %", "Затраты на доставку, %"], True),
    ("Затраты по дням", ["Затраты на качество, %", "Затраты на доставку, %"], False),
    ("ROI by region", ["ROI, %", "Cost, USD"], True),
    ("Cost by region", ["ROI, %", "Cost, USD"], True),
    ("Time by category", ["Delivery time", "Defects"], False),
    ("Revenue by month", ["Revenue", "Previous month"], True),
])
def test_selector_titles_distinguish_the_metric_from_a_shared_topic(title, options, conflict):
    member = {"title": "Metric", "options": options}
    doc = {"dashboard": {"tabs": [{"items": [
        {"kind": "selector_group", "members": [member], "at": [0, 0, 18, 2]},
        {"kind": "chart", "title": title, "chart_id": "example", "at": [0, 2, 18, 8]},
    ]}]}}
    assert any(x["code"] == "selector_title_conflict" for x in advice(doc)) is conflict


def test_native_grid_review_distinguishes_parameters_and_skips_unrelated_edits():
    def tab(key):
        return {"id": key, "layout": [{"i": str(i), "x": 0, "y": 6 * i, "w": 36, "h": 6} for i in range(3)],
                "items": [{"id": str(i), "type": "widget", "data": {"tabs": [
                    {"id": "v" + str(i), "chartId": "line", "title": "Activity", "params": {"year": [year]},
                     "hint": "Count of unique events per site."}]}} for i, year in enumerate([2024, 2025, 2026])]}
    dashboard = {"data": {"tabs": [tab("first"), tab("second")]}}
    assert [w["code"] for w in advice(dashboard)] == ["repeated_tab_layout"]
    second = dashboard["data"]["tabs"][1]
    second["layout"][2]["h"] = 10
    assert not advice(dashboard)
    second["items"][1]["data"]["tabs"][0]["params"] = {"year": [2024]}
    assert [(w["code"], w["path"]) for w in advice(dashboard)] == [
        ("duplicate_chart_view", "dashboard/data/tabs/1/items/1/data/tabs/0/chartId")]
    original = deepcopy(dashboard)
    second["title"] = "Changed"
    assert not advice(dashboard, current=original)


def test_hint_must_explain_the_measure_even_if_it_explains_the_controls():
    chart = {"kind": "chart", "title": "Число обращений",
             "hint": "Сравните ряды за один период. Наведите курсор для просмотра значений."}
    doc = {"dashboard": {"tabs": [{"items": [chart]}]}}
    assert [w["code"] for w in advice(doc)] == ["widget_hint_method_missing"]
    chart["hint"] += " Считаем уникальные обращения по дате регистрации."
    assert not advice(doc)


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


@pytest.mark.parametrize("section", ["items", "globalItems"])
def test_apply_review_tracks_group_settings_and_defaults_by_id(section):
    data = {"buttonApply": True, "buttonReset": True, "updateControlsOnChange": False,
            "group": [{"id": name, "defaults": {name: ["North"]}} for name in ("origin", "destination")]}
    selector = {"id": "area", "type": "group_control", "data": data}
    tab = {"id": "one", section: [selector, {"id": "other", "type": "group_control",
                                            "data": {"buttonApply": False, "group": [{"id": "day"}]}}]}
    snap = {"data": {"tabs": [tab]}}
    previous = deepcopy(snap)

    def reviews():
        return [w["path"] for w in advice(snap, current=previous) if w["code"] == "selector_apply_unverified"]

    tab[section].reverse()
    data["group"].reverse()
    data["group"][0]["title"] = "Area"
    data["group"][0]["source"] = {"showHint": True, "hint": "Region of delivery"}
    assert not reviews()
    expected = [f"dashboard/data/tabs/0/{section}/1/data/buttonApply"]
    data["group"][0]["source"]["fieldName"] = "shipping_area"
    assert reviews() == expected
    del data["group"][0]["source"]["fieldName"]
    data["buttonReset"] = False
    assert reviews() == expected
    data["buttonReset"] = True
    data["group"][0]["defaults"] = {"destination": ["South"]}
    assert reviews() == expected
    data["buttonApply"] = False
    assert not reviews()


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_applying_group_review_survives_diff_and_save_without_replaying_a_write(installation, monkeypatch, edition):
    from test_authoring_standards import _item

    site, doc, tab = _document(installation, monkeypatch, edition, "dashboard")
    data = _item({"kind": "selector_group", "item_id": "filters", "at": [0, 8, 36, 2], "reset_button": True,
                  "members": [{"item_id": "area", "param_name": "area", "title": "Area", "element": "select",
                               "options": ["North", "South"], "default_value": "North", "width_percent": 70}]})
    tab["items"].append({"id": "filters", "type": "group_control", "namespace": "default", "data": data})
    tab["layout"].append({"i": "filters", "x": 0, "y": 8, "w": 36, "h": 2})
    before = deepcopy(tab)
    update = {"id": "filters", "patch": {"data": {"buttonApply": True}}}
    args = {"object_type": "dashboard", "object_id": "dashboard",
            "dashboard_patch": {"tabs": [{"id": "page", "items": {"update": [update]}}]}}
    diff = site.invoke("object_diff", **args)
    assert diff["ok"] and diff["changed_field_count"] == 1 and tab == before, diff
    saved = site.invoke("object_update", changes=[{**args, "expected_revision": doc["savedId"]}],
                        operation_id="change-apply")
    assert saved["ok"], saved
    path = "dashboard/data/tabs/0/items/2/data/buttonApply"
    for result, prefix in [(diff, ""), (saved, "changes/0/")]:
        assert [w["path"] for w in result["warnings"] if w["code"] == "selector_apply_unverified"] == [prefix + path]
    before["items"][2]["data"]["buttonApply"] = True
    assert doc["data"]["tabs"][0] == before
    same = site.invoke("object_diff", **args)
    assert same["ok"] and same["changed_field_count"] == 0 and not same["warnings"]
    assert [method for method, _ in site.calls if method != "getDashboard"] == ["updateDashboard"]


def test_tooltip_and_heading_advice_follow_the_actual_display_surface():
    from datalens_dev_mcp.authoring.advice import _widget_copy
    from datalens_dev_mcp.editor.analysis import source_advice

    def codes(source):
        return {x["code"] for x in source_advice(source, "tabs/prepare.js")}

    example = """module.exports={
      render:()=>Editor.generateHtml('<td title="A">1</td>'),
      tooltip:{renderer:event=>event.target?.getAttribute('title')}
    };"""
    assert "editor_tooltip_title_review" in codes(example)
    assert "editor_tooltip_title_review" not in codes(example.replace("'title'", "'data-id'"))
    assert "editor_tooltip_title_review" not in codes(example.replace("tooltip:", "other:"))
    seen = []
    _widget_copy({"title": "К прошлому году"}, "chart", lambda code, *_: seen.append(code),
                 hint="One period. Two groups.\nAmounts in тыс.")
    assert seen == ["widget_measure_missing"]
    seen.clear()
    _widget_copy({"title": "Заказы к прошлому году"}, "chart", lambda code, *_: seen.append(code),
                 hint="One period. Two groups\nAmounts in тыс.")
    assert not seen
