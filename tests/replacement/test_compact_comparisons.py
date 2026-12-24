"""Business display choices must preserve the amounts behind the labels."""

import json
import re
import subprocess

import pytest
from test_rendered_layout import _labels, _svg

from datalens_dev_mcp.assets.recipes import renderer_source
from datalens_dev_mcp.authoring.recipes import compile_recipe, list_recipes


def _card(value, previous, unit="млн ₽", compact=True, direction="higher_is_better"):
    presentation = list_recipes()["kpi_sparkline"]["visual_contract"]
    presentation["kpi"]["direction"] = direction
    presentation["locale"] = "ru"
    presentation["labels"].update(unit=unit, precision=1, compact_millions=compact)
    payload = {"value": value, "previous": previous, "points": []}
    source = renderer_source("kpi_sparkline_renderer.js")
    js = "const Editor={wrapFn:x=>x,generateHtml:x=>x};\n" + source
    js += "\nconst chart=module.exports(" + json.dumps(payload) + "," + json.dumps(presentation) + ");"
    js += """
const run=(p,e)=>require('node:vm').runInNewContext('('+p.fn.toString()+')',{Editor})(e,...p.args);
console.log(JSON.stringify([
  run(chart.render,{width:360,height:180}),
  run(chart.tooltip.renderer,{target:{getAttribute:()=>'kpi-value'}})
]));
"""
    return json.loads(subprocess.check_output(["node", "-e", js], text=True))


def test_million_card_separates_labels_and_tooltips():
    body, tip = _card(1342.7, 1203.2)
    assert "1 343" in body and "1 203," not in body
    assert "1 342,7" in tip and "1 203,2" in tip
    assert "1 342,7" in _card(1342.7, None, compact=False)[0]
    assert "1 342,7" in _card(1342.7, None, unit="т")[0]
    assert "35,7" in _card(35.7, 23.2)[0]
    close, _ = _card(567.5, 567.4)
    assert "567,5" in close and "567,4" in close
    assert ">0 <small>млн ₽<" in _card(0.0, None)[0]
    assert "kpi-value" not in _card(None, None)[0]


@pytest.mark.parametrize(
    "direction,color", [("higher_is_better", "positive"), ("lower_is_better", "danger"), ("neutral", "secondary")]
)
def test_tooltip_mirrors_card_assessment(direction, color):
    _, tip = _card(150, 125, direction=direction)
    assert "+20%" in tip and "--g-color-text-" + color in tip
    assert "--g-color-text-danger" in _card(125, 150)[1]
    assert "--g-color-text-danger" not in _card(150, None)[1]


@pytest.mark.parametrize("sign", [1, -1])
def test_mixed_bar_labels_clear_overlapping_target(sign):
    actual = [sign * n for n in (110, 102, 105, 120)]
    goal = [sign * n for n in (111, 103, 106, 121)]
    bars = {"type": "bar", "values": actual, "name": "Amount", "color": "#14604B"}
    line = {"type": "line", "values": goal, "name": "Goal", "color": "#883778"}
    svg = _svg([bars, line], 4, 540)
    assert {str(v) for v in goal} <= {t.text for t in _labels(svg)}
    points = [tuple(map(float, xy.split(","))) for xy in next(svg.iter("polyline")).get("points").split()]
    for value, (x, y) in zip(actual, points, strict=True):
        tag = next((t for t in _labels(svg) if t.text == str(value)), None)
        assert tag is not None, value
        assert abs(float(tag.get("x")) - x) < 1
        assert not float(tag.get("y")) - 14 < y < float(tag.get("y")) + 6
    hidden = _svg([{**bars, "showBarLabels": False}, line], 4, 540)
    assert not set(map(str, actual)).intersection(t.text for t in _labels(hidden))


def test_million_series_uses_source_unit_when_labels_omit_it():
    bindings = {
        "metric": {},
        "date": {},
        "comparison": {},
        "prepared_data": {
            "categories": ["2026-03-02", "2026-03-03"],
            "series": [
                {
                    "type": "bar",
                    "values": [125.6, 138.3],
                    "unit": "млн ₽",
                    "format": "decimal1",
                    "labelUnit": "",
                    "name": "Amount",
                }
            ],
        },
    }
    options = {"labels": {"compact_millions": True}}
    draft = compile_recipe("period_series", bindings, options, user_config_path="/nonexistent/profile.json")["draft"]
    code = "const Editor={wrapFn:({fn,args})=>e=>fn(e,...args),generateHtml:x=>x};\n"
    code += draft["tabs"]["prepare.js"]
    code += """
const html=module.exports.render({width:540,height:320});
const tip=module.exports.tooltip.renderer({target:{getAttribute:()=>'combo-bucket-0'}});
console.log(JSON.stringify([html,tip]));
"""
    html, tip = json.loads(subprocess.check_output(["node", "-e", code], text=True))
    assert re.search(r">126</text>", html) and re.search(r">138</text>", html)
    assert re.search(r"125[.,]6 млн ₽", tip)
    with pytest.raises(ValueError, match="compact_millions"):
        compile_recipe("period_series", bindings, {"labels": {"compact_millions": "yes"}})
