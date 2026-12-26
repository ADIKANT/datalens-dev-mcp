import json
import re
import subprocess

import pytest
from test_temporal_preparation import prepare
from test_visual_family_runtime import _run_renderer

from datalens_dev_mcp.authoring.recipes import compile_recipe, list_recipes


@pytest.mark.parametrize(("days", "grain"), [(14, "day"), (15, "week"), (60, "week"), (61, "month")])
def test_automatic_granularity_explicit_sums(days, grain):
    from datetime import date, timedelta

    labels = [(date(2024, 1, 1) + timedelta(days=i)).isoformat() for i in range(days)]
    data = {"categories": labels, "series": [{"type": "line", "values": [1] * days}]}
    result = prepare("period_series", data, {"granularity": "auto", "aggregation": "sum"})
    assert result["grain"] == grain
    assert sum(result["series"][0]["values"]) == days


@pytest.mark.parametrize(("grain", "end", "middle"), [
    ("quarter", "2025-07-01", "2025-04-01"), ("year", "2027-01-01", "2026-01-01"),
])
def test_calendar_gaps_at_larger_grain(grain, end, middle):
    data = {"categories": [end, "2025-01-01"],
            "series": [{"type": "line", "values": [0, 1], "comparisonValues": [12, 4]}]}
    result = prepare("period_series", data, {"granularity": grain})
    assert result["categories"][1] == middle
    assert result["series"][0]["values"] == [1, None, 0]
    assert result["series"][0]["comparisonValues"] == [4, None, 12]


def test_prior_only_series_stays_visible_and_suppressed_zero_is_not_a_gap():
    contract = list_recipes()["period_series"]["visual_contract"]
    data = {"categories": ["2025-01-01"], "series": [
        {"type": "line", "name": "Prior", "values": [None], "comparisonValues": [11]},
        {"type": "line", "name": "Quiet", "values": [0]},
        {"type": "line", "name": "Tiny", "values": [.0004], "format": "fraction"},
        {"type": "line", "name": "Absent", "values": [None], "comparisonValues": [None]},
    ]}
    output = _run_renderer("period_series_renderer.js", data, contract, target_id="combo-bucket-0")
    html, tooltip = output["html"], output["tooltip"]
    assert "Prior" in html and "Absent" not in html and "Quiet" in html
    assert "11" in tooltip and "&lt;1%" in tooltip and "Quiet" not in tooltip
    assert "Absent" not in tooltip and "Текущий" in tooltip
    contract["comparison"]["enabled"] = False
    output = _run_renderer("period_series_renderer.js", data, contract, target_id="combo-bucket-0")
    assert "Prior" not in output["html"] and "Текущий" not in output["tooltip"]


@pytest.mark.parametrize(
    "current,previous,style,unit,left,right,delta",
    [
        (15.06, 15, "decimal1", "kg", "15,06 kg", "15,00 kg", "+0,4%"),
        (99.8, 100, "percent", "", "99,8%", "100,0%", "-0,2%"),
        (0.751, 0.75, "fraction", "", "75,1%", "75,0%", "+0,13%"),
        (0.002, 0.001, "fraction", "", "0,2%", "0,1%", "+100%"),
        (25, 0, "integer", "", "25", "0", "—"),
    ],
)
def test_series_tooltip_disambiguates_only_visible_pairs(current, previous, style, unit, left, right, delta):
    contract = list_recipes()["period_series"]["visual_contract"]
    contract["comparison"]["enabled"] = True
    contract["tooltip"]["comparison"].update(values=True, relative_delta=True)
    item = {"type": "line", "name": "Example", "format": style, "unit": unit,
            "values": [current], "comparisonValues": [previous]}
    data = {"categories": ["2025-02-01"], "series": [item]}
    tip = _run_renderer("period_series_renderer.js", data, contract, target_id="combo-bucket-0")["tooltip"]
    assert f">{left}<" in tip and f">{right}<" in tip
    assert f"Изменение {delta}" in tip
    assert "+&lt;" not in tip
    contract["tooltip"]["comparison"]["values"] = False
    hidden = _run_renderer("period_series_renderer.js", data, contract, target_id="combo-bucket-0")["tooltip"]
    assert "Предыдущий" not in hidden and "Изменение" not in hidden


@pytest.mark.parametrize("locale", ["ru", "en"])
def test_quarter_and_kpi_keep_context_without_decorative_separators(locale):
    recipes = list_recipes()
    series = recipes["period_series"]["visual_contract"]
    series["locale"] = locale
    data = {"grain": "quarter", "categories": ["2026-04-01"], "series": [
        {"type": "line", "name": "Sales", "values": [13], "comparisonValues": [10]},
    ]}
    chart = _run_renderer("period_series_renderer.js", data, series, target_id="combo-bucket-0")
    assert "Q2 2026" in chart["html"] and "Q2 2026" in chart["tooltip"]
    assert "+30%" in chart["tooltip"]
    kpi = recipes["kpi_sparkline"]["visual_contract"]
    kpi["locale"] = locale
    kpi["tooltip"]["raw_values"] = True
    values = {"value": 23, "previous": 20, "current_period": "2026", "previous_period": "2025"}
    card = _run_renderer("kpi_sparkline_renderer.js", values, kpi, target_id="kpi-value")
    assert all(part in card["tooltip"] for part in ("2026", "2025", "23", "20", "+15%"))
    for output in (chart, card):
        assert all("\u00b7" not in text for text in output.values())


def test_kpi_uses_same_close_pair_on_card_and_tooltip_without_raw_diagnostics():
    contract = list_recipes()["kpi_sparkline"]["visual_contract"]
    contract["kpi"].update(value_scale="fraction", delta_kind="relative", direction="higher_is_better")
    contract["labels"].update(unit="%", percent_precision=0)
    data = {"value": .854, "previous": .853, "points": [{"value": .854}, {"value": None}]}
    output = _run_renderer("kpi_sparkline_renderer.js", data, contract, target_id="kpi-value")
    for part in ("html", "tooltip"):
        assert all(text in output[part] for text in ("85,4%", "85,3%", "+0,12%"))
        assert "0.854" not in output[part] and "Без округления" not in output[part]
    tip = _run_renderer("kpi_sparkline_renderer.js", data, contract, target_id="sparkline-point-0")
    assert "85,4%" in tip["tooltip"]
    contract["labels"]["percent_precision"] = 4
    detailed = _run_renderer("kpi_sparkline_renderer.js", data, contract, target_id="kpi-value")
    for part in ("html", "tooltip"):
        assert all(text in detailed[part] for text in ("85,4000%", "85,3000%", "+0,1172%"))


def test_russian_kpi_without_double_scaling_and_diagnostics():
    contract = list_recipes()["kpi_sparkline"]["visual_contract"]
    contract["kpi"].update(value_scale="fraction", delta_kind="percentage_points")
    contract["labels"]["unit"] = "%"
    data = {"value": 0.28, "previous": 0.24, "points": [{"value": 0.002, "date": "2025-04-01"}]}
    output = _run_renderer("kpi_sparkline_renderer.js", data, contract, target_id="kpi-value")
    assert "28%" in output["html"] and "+4 п. п." in output["tooltip"]
    assert "Текущий" in output["tooltip"] and "0.28" not in output["tooltip"]
    tip = _run_renderer("kpi_sparkline_renderer.js", data, contract, target_id="sparkline-point-0")
    assert "&lt;1%" in tip["tooltip"]


def test_long_sql_is_exact_and_double_format_is_stable():
    from datalens_dev_mcp.editor.formatting import format_editor_source

    query = "SELECT 'Значение', 'слово   с пробелами', 'x\\\\y'\n" + (" -- не менять комментарий\n" * 30)
    bound = {"metric": {}, "comparison": {}, "date": {},
             "direct_source": {"kind": "ql", "connection_id": "synthetic", "sql_query": query,
                               "prepare_js": "module.exports = {value: 5, previous: null, points: []};"}}
    tabs = compile_recipe("kpi_sparkline", bound)["draft"]["tabs"]
    code = tabs["sources.js"]
    assert "подключ" in code.lower()
    for key, source in tabs.items():
        if key.endswith(".js"):
            assert format_editor_source(source) == source
    assert max(len(line) for line in code.splitlines()) < 200
    script = "const Editor = {getId: key => key, getParams: () => ({})};\n" + code
    script += "\nconsole.log(JSON.stringify(module.exports));"
    result = json.loads(subprocess.check_output(["node", "-e", script]))
    assert next(iter(result.values()))["data"]["sql_query"] == query


def test_hourly_heatmap_keeps_zeros_and_does_not_fill_missing_hours():
    contract = list_recipes()["heatmap"]["visual_contract"]
    data = {"grain": "hour", "row_labels": ["Пн"], "column_labels": ["12:00", "0", "23"],
            "values": [[9, 0, None]]}
    html = _run_renderer("heatmap_renderer.js", data, contract)["html"]
    assert html.count('<th scope="col"') == 24
    assert html.index("00:00") < html.index("12:00") < html.index("23:00")
    for time, title, label in [("00:00", "0", "0"), ("12:00", "9", "9"), ("23:00", "Нет наблюдений", "")]:
        cell = html.split(f'aria-label="Пн, {time}\n{title}"', 1)[1].split(">", 1)[1].split("</td>", 1)[0]
        assert re.sub(r"<[^>]*>", "", cell) == label
    assert "overflow:auto" in html


@pytest.mark.parametrize("kind", ["string", "switch"])
def test_js_controls_preserve_param_and_reset_is_optional(kind):
    switch = kind == "switch"
    bound = {"parameter": {"type": kind, "name": "mode", "label": "Период",
                           "default": False if switch else "a"}, "consumers": ["consumer"]}
    if not switch:
        bound["options"] = ["a", "b"]
    result = compile_recipe("selector", bound, presentation={"selector": {"reset": True}})
    tabs = result["draft"]["tabs"]
    script = tabs["controls.js"] + "\nconsole.log(JSON.stringify(module.exports));"
    control, reset = json.loads(subprocess.check_output(["node", "-e", script]))["controls"]
    assert control["label"] == "Период" and control["param"] == "mode"
    assert reset["label"] == "Сбросить" and reset["onClick"]["action"] == "setInitialParams"
    if switch:
        assert control["type"] == "switch" and "labelPlacement" not in control
        assert '"false"' in tabs["params.js"]
    else:
        assert control["labelPlacement"] == "left" and control["required"] is False


def test_weekly_missing_and_zero_totals_are_distinct_after_chronological_sort():
    contract = list_recipes()["weekly_totals_table"]["visual_contract"]
    data = {"weeks": [{"date_from": "2025-01-06", "label": "25w02"},
                      {"date_from": "2024-12-30", "label": "25w01"}],
            "rows": [{"label": "A", "values": [None, None]}, {"label": "B", "values": [0, None]}]}
    out = _run_renderer("weekly_totals_renderer.js", data, contract, target_id="weekly-cell-1-0")
    html = out["html"]
    assert html.index("25w01") < html.index("25w02")
    assert 'title="—"' in html.split('data-id="weekly-row-total-0"', 1)[1].split(">", 1)[0]
    assert "2024-12-30" in out["tooltip"] and "—" in out["tooltip"]


def test_svg_advice_identifies_the_shape_and_distinguishes_text_from_attributes():
    from datalens_dev_mcp.editor.analysis import source_advice

    source = """const mark = `<polyline stroke="${ink}" ` +
  ' vector-effect="non-scaling-stroke" points="1,2 3,4"/>';
module.exports = Editor.generateHtml(mark);"""
    warnings = source_advice(source, "tabs/prepare.js")
    assert [(v["code"], v["path"]) for v in warnings] == [("js_svg_attribute", "tabs/prepare.js/2")]
    assert not source_advice(source.replace(" vector-effect=", " data-vector-effect="), "tabs/prepare.js")
    assert not source_advice(source.replace("<polyline", "<span>").replace("/>", "</span>"), "tabs/prepare.js")
    assert not source_advice(source.replace("Editor.generateHtml(mark)", "mark"), "tabs/prepare.js")


def test_self_contained_javascript_assets_stay_readable_and_stable():
    from importlib.resources import files

    from datalens_dev_mcp.assets.recipes import expand_fragments, renderer_source
    from datalens_dev_mcp.editor.analysis import source_advice
    from datalens_dev_mcp.editor.formatting import format_editor_source

    root = files("datalens_dev_mcp.assets.recipes")
    sources = {}
    for asset in root.iterdir():
        if not asset.name.endswith(".js"):
            continue
        raw = asset.read_text(encoding="utf-8")
        assert raw == format_editor_source(raw), asset.name
        bundled = renderer_source(asset.name) if asset.name.endswith("_renderer.js") else expand_fragments(raw)
        assert "@include" not in bundled and any("а" <= c <= "я" for c in bundled)
        encoded = format_editor_source(bundled)
        assert format_editor_source(encoded) == encoded
        assert max(map(len, encoded.splitlines())) <= 100, asset.name
        assert not source_advice(encoded, asset.name)
        sources[asset.name] = encoded
    # Like node --check on stdin, parse each asset in CommonJS function scope.
    # Some shared fragments return from the renderer that includes them.
    assert sources
    check = """
    const scripts = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
    const {compileFunction} = require("node:vm");
    const params = ["exports", "require", "module", "__filename", "__dirname"];
    for (const [filename, code] of Object.entries(scripts)) compileFunction(code, params, {filename});
    """
    subprocess.run(["node", "-e", check], input=json.dumps(sources), text=True, check=True, timeout=30)


@pytest.mark.parametrize("tag", ["div", "span", "g", "path", "table", "td"])
def test_editor_flags_data_role_in_opening_tags_only(tag):
    from datalens_dev_mcp.editor.analysis import source_advice

    source = ("const mark = '<" + tag + " ' +\n"
              "  'data-role=\"mark\" data-id=\"datum-0\">';\n"
              "module.exports = Editor.generateHtml(mark);")
    warnings = source_advice(source, "tabs/prepare.js")
    assert [(v["code"], v["path"]) for v in warnings] == [("js_html_attribute", "tabs/prepare.js/2")]
    assert not source_advice(source.replace("data-role", "data-id"), "tabs/prepare.js")
    assert not source_advice(source.replace("data-role", "role"), "tabs/prepare.js")
    assert not source_advice(source.replace("Editor.generateHtml(mark)", "mark"), "tabs/prepare.js")
    assert not source_advice(source.replace("<" + tag + " ", "<div> "), "tabs/prepare.js")


@pytest.mark.parametrize("source", [
    """'<div title="Check data-role=x">Data</div>'""",
    """`<a title="Example rel=next">Link</a>`""",
    """'<path title="Show ' + label + ' vector-effect=none" />'""",
    r'''"<div title=\"Check data-role=x\">Data</div>"''',
])
def test_attribute_examples_in_quoted_text_are_not_markup(source):
    from datalens_dev_mcp.editor.analysis import source_advice

    assert not source_advice("Editor.generateHtml(" + source + ")", "tabs/prepare.js")


def test_editor_rejected_table_markup_review_is_scoped_to_markup():
    from datalens_dev_mcp.editor.analysis import source_advice

    def review(text):
        return [issue["code"] for issue in source_advice(text, "tabs/prepare.js")]

    source = "const html = '<table><colgroup>' + columns + '</colgroup></table>';\nEditor.generateHtml(html)"
    assert review(source) == ["editor_table_markup_review"]
    assert not review(source.replace("colgroup", "thead"))
    assert not review(source.replace("Editor.generateHtml", "exportTable"))
    assert not review("Editor.generateHtml('<div title=\"Avoid <colgroup>\">Table</div>')")


@pytest.mark.parametrize("name", ["kpi_sparkline", "comparison_matrix", "period_series",
                                  "heatmap", "weekly_totals_table", "selector"])
def test_formatted_asset_preserves_isolated_renderer_output(name):
    from datalens_dev_mcp.assets.recipes import renderer_source
    from datalens_dev_mcp.editor.formatting import format_editor_source

    spec = list_recipes()[name]
    source = renderer_source(spec["renderer"])
    data = {
        "period_series": {"categories": ["x", "y"], "series": [{"type": "line", "values": [0, -1]}]},
        "kpi_sparkline": {"value": 0.003, "previous": 0, "points": [None, 0, 1]},
        "comparison_matrix": {"rows": [{"label": "A", "current": 0, "previous": 1}]},
        "heatmap": {"row_labels": ["А"], "column_labels": ["0", "1"], "values": [[None, 0]]},
        "weekly_totals_table": {"weeks": [{"label": "25w01"}], "rows": [{"label": "B", "values": [2]}]},
        "selector": [{"title": "Север", "value": "north"}],
    }[name]
    script = r"""
    const vm = require('node:vm');
    const [source, formatted, data, presentation] = JSON.parse(require('fs').readFileSync(0, 'utf8'));
    const Editor = {wrapFn: x => x, generateHtml: html => html};
    const run = (source) => {
      const box = {module: {}, Editor};
      vm.runInNewContext(source, box);
      const chart = box.module.exports(data, presentation);
      if (chart.controls) return chart.controls;
      const fn = vm.runInNewContext('(' + chart.render.fn.toString() + ')', {Editor});
      return [420, 1366, 1920].map(width => fn({width, height: 320}, ...chart.render.args));
    };
    console.log(JSON.stringify([run(source), run(formatted)]));
    """
    for theme in ("light", "dark"):
        config = spec["visual_contract"]
        config["states_theme"]["theme"] = theme
        stdin = json.dumps([source, format_editor_source(source), data, config])
        before, after = json.loads(subprocess.check_output(["node", "-e", script], text=True, input=stdin))
        assert before == after
        assert "NaN" not in str(after) and "Infinity" not in str(after)


@pytest.mark.parametrize("tag", [
    """'<a href="' + path + '" target="_blank" rel="noopener">View</a>'""",
    """`<a rel="noreferrer" href="${path}">View</a>`""",
])
def test_link_advice_identifies_unsupported_attribute(tag):
    from datalens_dev_mcp.editor.analysis import source_advice

    source = "const link = " + tag + ";\nmodule.exports = Editor.generateHtml(link);"
    found = [item for item in source_advice(source, "tabs/prepare.js") if item["code"] == "js_link_attribute"]
    assert len(found) == 1 and found[0]["path"] == "tabs/prepare.js/1"
    assert not source_advice("// " + source, "tabs/prepare.js")
    assert not source_advice(source.replace(" rel=", " data-rel="), "tabs/prepare.js")


@pytest.mark.parametrize(("source", "warn"), [
    ("const s = '<a href=\"/search?rel=all\">Find</a>'", False),
    ("const s = '<a href=\"/\">Home</a>'; const note = 'data rel=book'", False),
    ("const s = '<A REL=\"noopener\" href=\"/\">Home</A>'", True),
    ("const s = '<a href=\"' + target + '\" rel=\"external\">Go</a>'", True),
])
def test_link_attribute_advice_is_specific_to_anchor_markup(source, warn):
    from datalens_dev_mcp.editor.analysis import source_advice

    code = source + "; module.exports = Editor.generateHtml(s);"
    warnings = [item for item in source_advice(code, "tabs/prepare.js") if item["code"] == "js_link_attribute"]
    assert bool(warnings) is warn
