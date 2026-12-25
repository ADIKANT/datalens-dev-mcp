"""Controlled source examples run through the compiled Prepare and isolated render callbacks."""
import json
import subprocess
from copy import deepcopy

import pytest

from datalens_dev_mcp.authoring.recipes import compile_recipe

RUN = r"""
const vm = require('node:vm');
const [source, input] = JSON.parse(require('fs').readFileSync(0, 'utf8'));
let raw = null;
const Editor = {
  getLoadedData: () => input,
  getParams: () => input.params || {},
  setRawData: data => {raw = data;},
  wrapFn: spec => spec,
  generateHtml: html => html
};
const environment = {Editor, module: {exports: {}}};
vm.runInNewContext(source, environment);
const render = environment.module.exports.render;
const draw = vm.runInNewContext('(' + render.fn.toString() + ')', {Editor});
const html = draw({width: 420, height: 260}, ...render.args);
console.log(JSON.stringify({raw, html, input}));
"""


def calculated(formula, inputs, tmp_path, **options):
    prepared = """
    // В тестовой выборке факты уже ограничены правами пользователя.
    const {facts, state} = Editor.getLoadedData();
    const params = Editor.getParams();
    const value = state ? null : (""" + formula + """);
    module.exports = {value, state, points: [], previous: null};
    """
    binding = {"metric": {"label": "Synthetic"}, "date": {}, "comparison": {},
               "source": {"meta": {}, "sources_js": "module.exports = {};", "prepare_js": prepared}}
    result = compile_recipe("kpi_sparkline", binding, presentation={"kpi": {"sparkline": False, **options}},
                            user_config_path=tmp_path / "none")
    assert result["ok"]
    payload = result["draft"]["tabs"]["prepare.js"]
    arguments = json.dumps([payload, deepcopy(inputs)], ensure_ascii=False)
    observed = json.loads(subprocess.check_output(["node", "-e", RUN], input=arguments, text=True))
    assert observed["input"] == inputs
    assert "NaN" not in observed["html"] and "Infinity" not in observed["html"]
    return observed


ISSUES = [
    {"id": "a", "category": "x", "issue": 1}, {"id": "a", "category": "y", "issue": 2},
    {"id": "b", "category": "x", "issue": 3}, {"id": "c", "category": "y", "issue": 4},
    {"id": "c", "category": "y", "issue": 5},
]
OPERATIONS = [
    {"order": "first", "contract": "one", "value": 200, "currency": "A"},
    {"order": "first", "contract": "one", "value": -75, "currency": "A"},
    {"order": "second", "contract": "one", "value": 20, "currency": "B"},
]
INTERVALS = [
    {"state": "active", "calendar": 3, "work": 1}, {"state": "hold", "calendar": 2, "work": 2},
    {"state": "active", "calendar": 4, "work": 3},
]


@pytest.mark.parametrize(("facts", "formula", "expected"), [
    (ISSUES, "new Set(facts.map(x => x.id)).size", 3),
    (ISSUES, "facts.length", 5),
    (ISSUES, "facts.filter(x => x.category === 'x').length / facts.length", 0.4),
    (ISSUES, ("new Set(facts.filter(x => x.category === 'x').map(x => x.id)).size / "
             "new Set(facts.map(x => x.id)).size"), 2 / 3),
    (OPERATIONS, "new Set(facts.map(x => x.order)).size", 2),
    (OPERATIONS, "new Set(facts.map(x => x.contract)).size", 1),
    (OPERATIONS, "facts.filter(x => x.currency === 'A').reduce((s, x) => s + x.value, 0)", 125),
    (INTERVALS, "facts.filter(x => x.state === 'active').reduce((s, x) => s + x.calendar, 0)", 7),
    (INTERVALS, "facts.filter(x => x.state === 'active').reduce((s, x) => s + x.work, 0)", 4),
    ([{"cost": 100, "n": 1}, {"cost": 100, "n": 9}],
     "facts.reduce((s, x) => s + x.cost, 0) / facts.reduce((s, x) => s + x.n, 0)", 20),
    ([{"cost": 0}], "facts[0].cost", 0),
    (ISSUES[:2], "new Set(facts.map(x => x.id)).size", 1),
    (ISSUES[2:], "new Set(facts.map(x => x.id)).size", 2),
])
def test_source_grain_currency_and_distinct_values(tmp_path, facts, formula, expected):
    result = calculated(formula, {"facts": facts}, tmp_path)
    assert result["raw"][1][1] == pytest.approx(expected)
    assert "Нет данных" not in result["html"]


@pytest.mark.parametrize(("elapsed", "coefficient", "projection"), [(10, 1, 300), (10, 1.5, 400), (30, 2, 100)])
def test_scenario_preserves_actuals_and_closes_at_month_end(tmp_path, elapsed, coefficient, projection):
    scenario = {"facts": [100], "params": {"days": elapsed, "coefficient": coefficient}}
    result = calculated("facts[0] + facts[0] / params.days * (30 - params.days) * params.coefficient", scenario, tmp_path)
    assert result["raw"][1][1] == projection


@pytest.mark.parametrize(("state", "shown"), [
    ("source_missing", "Источник отсутствует"), ("permission_denied", "Нет доступа к источнику"),
    ("source_empty", "Источник пуст"), ("stale", "Данные устарели"),
    ("extract_stale", "Экстракт отстает"), ("error", "Данные недоступны"),
    ("missing_fields", "Недостаточно полей"), ("limit_exceeded", "Превышен лимит данных"),
    ("unsupported_version", "Версия API не позволяет проверить данные"),
])
def test_data_failure_does_not_look_like_a_zero_or_a_measurement(tmp_path, state, shown):
    result = calculated("facts.length", {"facts": [], "state": state}, tmp_path)
    assert shown in result["html"]
    assert result["raw"] is None


def test_empty_comparison_without_sparkline_exports_a_header_without_a_measurement(tmp_path):
    result = calculated("facts.length", {"facts": [], "state": "no_data"}, tmp_path)
    assert "Нет данных" in result["html"]
    assert result["raw"] == [["Период", "Значение", "Предыдущее значение"]]


def test_small_timeline_keeps_local_inclusive_days_and_excludes_cancelled_or_undated_rows():
    """One fixture for the Editor skill's timeline checks, independent of the recipe catalog."""
    from datalens_dev_mcp.editor.formatting import format_editor_source
    from datalens_dev_mcp.editor.validation import validate_editor_draft

    fixture = """
    // Границы заданы календарными датами в локальном часовом поясе проекта.
    const rows = [
      {key: "A", start: "2026-01-30", end: "2026-02-01"},
      {key: "B", start: "2026-02-01", end: "2026-02-02", after: "A"},
      {key: "C", start: "2026-01-31", end: "2026-02-01", cancelled: true},
      {key: "D"}
    ];
    // Последний день включен. Отмененные и недатированные задачи не занимают ресурс.
    const days = ["2026-01-30", "2026-01-31", "2026-02-01", "2026-02-02"];
    const cells = days.map(day => rows.filter(r =>
      r.start && r.start <= day && r.end >= day && !r.cancelled
    ).map(r => r.key).join(","));
    const undated = rows.filter(r => !r.start).map(r => r.key);
    module.exports = {
      render: Editor.wrapFn({
        args: [cells, undated],
        fn: function(options, cells, undated) {
          // Одна сетка сохраняет выравнивание подписей при прокрутке длинной шкалы.
          const heading = '<div style="position:sticky;top:0">Период</div>';
          const label = '<span style="position:sticky;left:0">Задачи</span>';
          const layout = '<section style="overflow:auto;display:grid">';
          const marks = cells.map(c => '<span>' + c + '</span>').join('');
          return Editor.generateHtml(layout + heading + label + marks +
            '<span>Без периода ' + undated.join(',') + '</span></section>');
        }
      })
    };
    """
    formatted = format_editor_source(fixture)
    draft = {"variant": "advanced-chart_node", "tabs": {"meta.json": "{}", "params.js": "module.exports = {};",
             "sources.js": "module.exports = {};", "prepare.js": formatted, "controls.js": "module.exports = {};"}}
    assert validate_editor_draft(draft)["ok"]
    outputs = [json.loads(subprocess.check_output(["node", "-e", RUN], input=json.dumps([js, {}]), text=True))
               for js in (fixture, formatted)]
    assert outputs[0] == outputs[1]
    assert "<span>A</span><span>A</span><span>A,B</span><span>B</span>" in outputs[0]["html"]
    assert "Без периода D" in outputs[0]["html"]
