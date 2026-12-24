"""Check Editor templates and selector examples locally without DataLens or user profiles."""

import argparse
import json
import math
import tempfile
from datetime import date, timedelta
from pathlib import Path

from playwright.sync_api import sync_playwright

from datalens_dev_mcp.assets.recipes import expand_fragments
from datalens_dev_mcp.authoring.recipes import compile_recipe, list_recipes
from datalens_dev_mcp.authoring.template_bindings import editor_examples

if __package__:
    from .check_selector_apply import verify_selector_apply
else:
    from check_selector_apply import verify_selector_apply


def gallery(root: Path, *, palette_only=False):
    rows = {}
    recipes = list_recipes()

    def register(key, name, data, height, custom=None):
        bindings = {field: [] if field in ("rows", "columns") else {} for field in recipes[name]["required_bindings"]}
        bindings["prepared_data"] = data
        config = compile_recipe(name, bindings, custom, project_root=root, user_config_path=root / "absent.json")
        rows[key] = [config["draft"]["tabs"]["prepare.js"], height]

    start = date(2026, 1, 1)

    def dates(n):
        return [(start + timedelta(days=i)).isoformat() for i in range(n)]

    def curve(n, a=100, b=26, k=0.8, f=0):
        return [round(a + b * math.sin(i * k + f) + math.sin(i * 0.4) * b * 0.6) for i in range(n)]

    def series(n, dense=False):
        a, b = curve(n, k=0.123 if dense else 0.5), curve(n, a=99, k=0.136 if dense else 0.52, f=0.2)
        c = curve(n, a=93, k=0.13 if dense else 0.56, f=0.25)
        return {
            "categories": dates(n),
            "grain": "day",
            "series": [
                {"type": "line", "name": "Заявки", "values": a, "color": "#3976DB"},
                {"type": "line", "name": "Обработаны", "values": b, "color": "#00978C"},
                {"type": "line", "name": "Результаты", "values": c, "color": "#AC62C8"},
            ],
        }

    def stacked(n):
        return {
            "categories": dates(n),
            "grain": "day",
            "stacked": True,
            "series": [
                {
                    "type": "bar",
                    "name": "Переходы из поиска",
                    "values": curve(n, a=20, b=10, k=0.8),
                    "color": "#3976DB",
                },
                {
                    "type": "bar",
                    "name": "Прямые переходы",
                    "values": curve(n, a=30, b=12, k=0.5, f=2),
                    "color": "#308175",
                },
                {
                    "type": "bar",
                    "name": "Корректировка расчета",
                    "values": [-10 - i for i in range(n)],
                    "color": "#A463B8",
                },
            ],
        }

    def kpi(amount=1234567, previous=1200311):
        points = [
            {"value": v if i != 15 else None, "date": day} for i, (v, day) in enumerate(zip(curve(34), dates(34)))
        ]
        return {"value": amount, "previous": previous, "points": points}

    if palette_only:
        for direction in ("neutral", "higher_is_better", "lower_is_better"):
            register(direction, "kpi_sparkline", kpi(), 160, {"kpi": {"direction": direction}})
        return rows

    register("kpi", "kpi_sparkline", kpi(), 160)
    register(
        "compact", "kpi_sparkline", kpi(1681.4, 1695.8), 136,
        {"labels": {"precision": 1}, "geometry": {"spacing": 12}},
    )
    register(
        "mixed",
        "period_series",
        {
            "categories": dates(6),
            "grain": "day",
            "series": [
                {"type": "bar", "name": "Факт", "values": [105, 95, 118, 120, 110, 113], "color": "#16775C"},
                {"type": "line", "name": "План", "values": [102, 98, 117, 121, 108, 111], "color": "#617490"},
            ],
        },
        315,
    )
    register(
        "small",
        "kpi_sparkline",
        kpi(0.0061, 0.0042),
        157,
        {"kpi": {"value_scale": "fraction", "delta_kind": "percentage_points"}, "labels": {"unit": "%"}},
    )
    register("line", "period_series", series(15), 355)
    register("focus", "period_series", {
        "categories": dates(4),
        "series": [
            {"type": "line", "name": "Созданы", "values": [121, 124, 119, 126]},
            {"type": "line", "name": "Завершены", "values": [77, 82, 88, 84]},
            {"type": "line", "name": "Возвраты", "values": [31, 32, 29, 33]},
            {"type": "line", "name": "План", "role": "target", "values": [102] * 4},
        ],
    }, 312)
    register("bar", "period_series", stacked(12), 337)
    register("daily", "period_series", series(365, True), 360)
    matrix = ["noChange", "hwChange", "swChange", "blChange", "missing", "manual_not_applicable", "config_error"]
    columns = [{"key": str(i), "headers": ["Релиз " + str(i // 5 + 1), "Компонент", str(i + 1)]} for i in range(12)]
    columns[0]["hint"] = "Версия компонента на дату выпуска"
    register(
        "matrix",
        "comparison_matrix",
        {
            "columns": columns,
            "rows": [
                {
                    "label": "Основной компонент " + str(i + 1),
                    "cells": [{"value": "v10." + str(j) + ".2", "status": matrix[(j + i) % 7]} for j in range(12)],
                }
                for i in range(10)
            ],
        },
        350,
    )
    register(
        "weekly",
        "weekly_totals_table",
        {
            "weeks": [{"label": f"Неделя {i + 1}"} for i in range(11)],
            "rows": [
                {"label": "Длинное название подразделения " + str(i + 1), "values": curve(11, i * 1000 + 10)}
                for i in range(10)
            ],
        },
        335,
    )
    register(
        "heat",
        "heatmap",
        {
            "grain": "hour",
            "row_labels": ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"],
            "column_labels": [f"{i:02}:00" for i in range(24)],
            "values": [[None if (i + j) % 15 == 0 else (i * j + i * i) % 111 for i in range(24)] for j in range(7)],
        },
        348,
    )
    # Exercise each packaged HTML renderer, including the calendar presets
    # that normally read a Dataset. Native controls and tables export objects
    # for the host to draw and are checked against their inputs in pytest.
    first, last = date(2024, 1, 1), date(2026, 1, 4)
    records = [{"Дата": (first + timedelta(days=i)).isoformat(), "Сумма": 10 + i % 7}
               for i in range((last - first).days + 1)]
    for family, examples in editor_examples().items():
        if recipes[family]["object_type"] != "advanced-chart_node":
            continue
        for slug, sample in examples.items():
            config = compile_recipe(family, **sample, project_root=root, user_config_path=root / "absent.json")
            if slug in rows:
                raise ValueError(f"Gallery key already in use: {slug}")
            rows[slug] = [config["draft"]["tabs"]["prepare.js"], 168 if family == "kpi_sparkline" else 302]
            if "dataset_id" in sample["bindings"]:
                rows[slug].append(records)
    crossings = [{"date": f"2026-{i+1:02d}-01", "value": 1010.4 + i * 10,
                  "target": 1011.6 + i * 10 - i % 2 * 4} for i in range(12)]
    year = compile_recipe("period_series", {
        "template": "combo-time-series",
        "metric": {"label": "Выручка", "unit": "млн ₽", "direction": "higher_is_better"},
        "prepared_data": {"rows": crossings},
    }, project_root=root, user_config_path=root / "absent.json")
    rows["annual"] = [year["draft"]["tabs"]["prepare.js"], 325]
    # Long amounts must not push the last month outside a half-width widget.
    amounts = compile_recipe("period_series", {
        "template": "combo-time-series", "metric": {"label": "Продажи", "unit": "₽"},
        "prepared_data": {"rows": [
            {"date": point["date"], "value": 1_000_000_000 + i * 10, "target": 1_200_000_000 + i}
            for i, point in enumerate(crossings, 1)
        ]},
    }, project_root=root, user_config_path=root / "absent.json")
    rows["annual-amount"] = [amounts["draft"]["tabs"]["prepare.js"], 300]
    compact = compile_recipe("kpi_sparkline", {
        "template": "kpi-value-delta-sparkline", "metric": {"label": "Заказы", "precision": 0},
        "prepared_data": {"value": 1015, "previous": 1000, "previous_period": "План за год",
                          "points": [{"date": label, "value": n} for label, n in zip(dates(12), curve(12), strict=True)]},
    }, project_root=root, user_config_path=root / "absent.json")
    rows["compact-trend"] = [compact["draft"]["tabs"]["prepare.js"], 104]
    # The widget title is outside the measured body. Both calendar captions are inside.
    for key, height, bases, metric in (
        ("calendar", 130, (20, 40), {"label": "Заказы", "number_kind": "count"}),
        ("calendar-amount", 110, (34_567_891, 34_567_898), {"label": "Сумма", "unit": "₽"}),
    ):
        calendar = compile_recipe("kpi_sparkline", {
            "template": "kpi-mtd",
            "metric": {**metric, "additive": True},
            "calendar_window": {"as_of": "2026-08-31"},
            "prepared_data": {"rows": [
                # Vary daily values around the same monthly mean, including for large sums.
                {"date": date(2026, month, day).isoformat(), "value": base + 16 + (day - 16) * max(1, base // 32)}
                for month, base in enumerate(bases, 7) for day in range(1, 32)
            ]},
        }, {"geometry": {"spacing": 12}}, project_root=root, user_config_path=root / "absent.json")
        rows[key] = [calendar["draft"]["tabs"]["prepare.js"], height]
    return rows


CSS = """
* {
  box-sizing:border-box
}
body  {
  font-family:Arial,sans-serif;
  background:#e9ecf1;
  color:#212024;
  padding:0;
  margin:0;

}
main {
  display:grid;
  grid-template-columns:1fr 1fr;
  gap:12px;
  padding:12px
}
section {
  min-width:0;
  background:white;
  border-radius:8px;
  padding:10px
}
#compact {
  width:210px
}
#annual-amount {
  max-width:580px
}
#compact-trend {
  max-width:290px
}
#calendar, #calendar-amount {
  max-width:663px;
  font:13px/18px Arial,sans-serif
}
#calendar-amount { width:186px }
@media (max-width: 480px) {
  #compact { width:186px }
  #calendar { max-width:220px }
}
:root {
  --g-color-base-background:white;
  --g-color-base-float:white;
  --g-color-base-generic:#eff1f5;
  --g-color-base-generic-ultralight:#fbfcfd;
  --g-color-base-generic-medium:#d7dbe0;
  --g-color-text-primary:#252528;
  --g-color-text-secondary:#5c5c63;
  --g-color-text-hint:#6c707d;
  --g-color-line-generic:#dfe0e5;
  --g-color-base-danger-light:#ffdfdf;
  --g-color-base-warning-light:#fff0c3;
  --g-color-base-positive-light:#d0f7d9;
  --g-color-text-positive:#138340;
  --g-color-text-danger:#da3834
}
.dark {
  background:#28292d;
  --g-color-base-background:#15171a;
  --g-color-base-float:#26282b;
  --g-color-base-generic:#2e3137;
  --g-color-base-generic-ultralight:#191a21;
  --g-color-base-generic-medium:#363939;
  --g-color-text-primary:#eeeef1;
  --g-color-text-secondary:#acafb7;
  --g-color-text-hint:#9da2af;
  --g-color-line-generic:#36383d;
  --g-color-base-danger-light:#4f2534;
  --g-color-base-warning-light:#4e3d24;
  --g-color-base-positive-light:#223527;
  --g-color-text-positive:#40ca86;
  --g-color-text-danger:#f87875
}
.dark section  {
  background:var(--g-color-base-background);
  color:var(--g-color-text-primary)
}
@media(max-width:780px) {
  main {
  grid-template-columns:minmax(0,1fr)
}

}
"""

RENDER = """
rows => {
  for (const [key, [source, h, records]] of Object.entries(rows)) {
    const Editor = {
      generateHtml: x => x, wrapFn: x => x, setRawData: () => {},
      getParams: () => ({}), getLoadedData: () => ({source: []})
    };
    const Dataset = {getDatasetRows: () => records};
    const shell = document.createElement('section');
    shell.id = key;
    document.querySelector('main').append(shell);
    const module = {};
    Function('module', 'Editor', 'require', source)(module, Editor, () => Dataset);
    const out = module.exports;
    const size = {
      width: shell.clientWidth - 20,
      height: h
    };
    let state = {};
    const Chart = {getState: () => state, setState: value => { state = value; draw(); }};
    const invoke = (handler, ev) => {
      const fn = Function('Editor', 'Chart', 'return (' + handler.fn.toString() + ')')(Editor, Chart);
      return fn(ev, ...JSON.parse(JSON.stringify(handler.args)));
    };
    const draw = () => { shell.innerHTML = invoke(out.render, size); };
    shell.style.height = h + 20 + 'px';
    draw();
    if (out.events?.click) shell.addEventListener('click', ev => invoke(out.events.click, ev));
    if (out.tooltip?.renderer) {
      const wrap = out.tooltip.renderer;
      shell.addEventListener('mouseover', ev => {
        const txt = invoke(wrap, ev);
        window.lastTooltip = {
          key,
          id: ev.target.getAttribute('data-id'),
          text: txt
        };
      });
    }
  }
}
"""
CHECK = """
() => {
  const r = t => t.getBoundingClientRect();
  return [...document.querySelectorAll('section')].map(el => {
    const texts = [...el.querySelectorAll('svg text')];
    const overflowing = texts.filter(t => r(t).bottom > r(t.ownerSVGElement).bottom + 1 || r(
        t).top < r(t.ownerSVGElement).top - 1 || r(t).left < r(t.ownerSVGElement).left -
      1 || r(t).right > r(t.ownerSVGElement).right + 1);
    let cl = [];
    texts.forEach((t, i) => texts.slice(i + 1).forEach(s => {
      const a = r(t),
        b = r(s);
      if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a
          .bottom, b.bottom) - Math.max(a.top, b.top) > 1) cl.push([t.textContent, s
        .textContent
      ]);
    }));
    return [el.id, el.scrollWidth - el.clientWidth, el.scrollHeight - el.clientHeight,
      overflowing.length, cl.length, cl.slice(0, 2), [...el.querySelectorAll('*')].filter(
        x => x.clientWidth > 0 && x.scrollWidth > x.clientWidth + 2 && getComputedStyle(x)
        .overflowX === 'auto').length
    ]
  })
}
"""

SCROLL = """
s => {
  const panels = [...s.querySelectorAll('*')].filter(e => getComputedStyle(e).overflowX ===
    'auto');
  return panels.map(el => {
    el.scrollLeft = el.scrollWidth;
    el.scrollTop = el.scrollHeight;
    const delta = el.scrollWidth - el.scrollLeft - el.clientWidth;
    const bottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    return Math.abs(delta) <= 1 && Math.abs(bottom) <= 1;
  });
}
"""


# A scrollable container can still trap a value behind a pinned column.
# Measure the short named examples, where every label must be reachable in full.
UNREACHABLE = """
section => {
  section.scrollIntoView({block:'center'});
  const panel = [...section.querySelectorAll('*')].find(e =>
    getComputedStyle(e).overflowX === 'auto' && e.scrollWidth > e.clientWidth + 1);
  if (!panel) return [];
  const initial = panel.scrollLeft;
  const box = panel.getBoundingClientRect();
  const pending = new Map();
  for (const el of panel.querySelectorAll('*')) {
    if (el.children.length || !el.textContent.trim() || el.tagName === 'title') continue;
    const span = document.createRange();
    span.selectNodeContents(el);
    pending.set(el, span);
  }
  const maximum = panel.scrollWidth - panel.clientWidth;
  for (let left = 0; left <= maximum && pending.size; left++) {
    panel.scrollLeft = left;
    for (const [el, span] of pending) {
      const rect = span.getBoundingClientRect();
      if (!rect.width || rect.left < box.left - 1 || rect.right > box.right + 1) continue;
      const visible = x => {
        const front = document.elementFromPoint(x, rect.top + rect.height / 2);
        return front && (front.contains(el) || el.contains(front));
      };
      if (visible(rect.left + 1) && visible(rect.right - 1)) pending.delete(el);
    }
  }
  panel.scrollLeft = initial;
  return [...pending.keys()].map(e => e.textContent.trim());
}
"""


# The center of a bounding box may lie outside a sector, a narrow link or a ring.
# Exercise an actual painted, reachable part of the mark with a real pointer.
HIT_POINT = """
el => {
  el.scrollIntoView({block: 'center', inline: 'center'});
  const rect = el.getBoundingClientRect();
  const samples = [.5, .25, .75, .125, .875, .04, .96];
  for (const u of samples) for (const v of samples) {
    const x = Math.floor(rect.left + rect.width * u);
    const y = Math.floor(rect.top + rect.height * v);
    if (document.elementFromPoint(x, y) === el) return [x, y];
  }
}
"""


def check_toolbar(page):
    """Exercise the same header fragment with and without room for all the keys."""
    fragment = expand_fragments("// @include seriesToolbar")
    for width in (612, 302):
        fits = page.evaluate("""width => {
            """ + fragment + """
            const wrapper = document.createElement('div');
            wrapper.style.cssText = 'width:' + width + 'px;font:12px Arial';
            const controls = '<button>По дням</button><button>С начала месяца</button>';
            const keys = ['Декабрь', 'Ноябрь', 'Год назад'].map(s => '<span>● ' + s + '</span>');
            wrapper.innerHTML = seriesToolbar(controls, keys.join(''), 'млн ₽');
            document.body.append(wrapper);
            const row = wrapper.firstElementChild;
            const [modes, a, b, c, unit] = [...row.children].map(el => el.getBoundingClientRect());
            const aligned = [a,b,c,unit].every(r => Math.abs(r.top + r.height/2 - modes.top - modes.height/2) < 1);
            const safe = row.scrollWidth <= row.clientWidth && modes.right < a.left &&
              (width > 500 ? aligned && c.right < unit.left : c.top >= a.bottom);
            wrapper.remove();
            return safe;
        }""", width)
        if not fits:
            raise RuntimeError(f"Clipped keys or detached legend at {width}px")


def check_legend(page):
    chart = page.locator("#focus")
    initial = chart.inner_html()
    labels = chart.locator('text[font-weight="600"]').all_text_contents()
    if not {"126", "84", "33"} <= set(labels) or "102" in labels or "План 102" not in chart.inner_text():
        raise RuntimeError(f"Expected three endpoint labels and one common target in the key: {labels}")
    legend = chart.locator('[data-id="legend-1"]').last
    point = chart.locator('[data-id="combo-bucket-0"]')
    legend.click()
    point.hover()
    text = page.evaluate("window.lastTooltip.text")
    if "Завершены" not in text or "Созданы" in text or "Возвраты" in text:
        raise RuntimeError("Legend focus did not reach the tooltip")
    if {"126", "33"}.intersection(chart.locator('text[font-weight="600"]').all_text_contents()):
        raise RuntimeError("Legend focus did not reach the plot")
    legend.click()
    if chart.inner_html() != initial:
        raise RuntimeError("Clicking the selected key did not restore all series")


def check_kpi_palette(page, palette):
    """Read the rendered change even when only primary and secondary theme text colors exist."""
    page.evaluate(RENDER, palette)
    ratios = page.evaluate("""() => {
      const ctx = document.createElement('canvas').getContext('2d');
      function paint(color) {
        ctx.fillStyle = color;
        ctx.fillRect(0, 0, 1, 1);
        const [r, g, b] = [...ctx.getImageData(0, 0, 1, 1).data]
          .map(c => c / 255).map(c => c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
      }
      return Array.from(document.querySelectorAll('main section'), el => {
        const badge = el.querySelector('[data-id="kpi-delta"]');
        for (const name of ['base-generic', 'base-positive-light', 'base-danger-light',
                            'text-positive', 'text-danger']) badge.style.setProperty('--g-color-' + name, 'initial');
        const css = getComputedStyle(badge);
        paint(getComputedStyle(el).backgroundColor);
        const bg = paint(css.backgroundColor);
        const fg = paint(css.color);
        return (Math.max(fg, bg) + 0.05) / (Math.min(fg, bg) + 0.05);
      });
    }""")
    if len(ratios) != len(palette) or min(ratios) < 4.5:
        raise RuntimeError(f"Low contrast in KPI changes without optional theme colors: {ratios}")
    page.locator('main').evaluate("el => el.replaceChildren()")


def check_calendar_card(page, key, current, previous, delta, *, wrapped):
    result = page.locator("#" + key).evaluate("""el => {
      const body = el.firstElementChild;
      const svg = body.querySelector('svg');
      const plot = svg.getBoundingClientRect();
      const rect = id => body.querySelector('[data-id="' + id + '"]').getBoundingClientRect();
      const prior = rect('kpi-previous'), value = rect('kpi-value'), badge = rect('kpi-delta');
      return {
        text: body.innerText,
        height: plot.height,
        line: svg.querySelector('polyline[fill="none"]').getBoundingClientRect().height,
        wrapped: badge.top >= value.bottom,
        fits: getComputedStyle(body).padding === '12px' &&
          (badge.top >= value.bottom || badge.left >= value.right) &&
          prior.top >= Math.max(value.bottom, badge.bottom) && plot.top >= prior.bottom &&
          plot.bottom <= body.getBoundingClientRect().bottom - 12 &&
          body.scrollHeight <= body.clientHeight && body.scrollWidth <= body.clientWidth
      };
    }""")
    labels = ["01.08–31.08.2026", current, delta, "01.07–31.07.2026", previous]
    if (
        " ".join(result["text"].split()) != " ".join(labels) or result["wrapped"] != wrapped
        or not result["fits"] or result["height"] < 18 or result["line"] <= 0
    ):
        raise RuntimeError(f"{key} lost a period, value or trend: {result}")


def inspect(page, rows, output, width, skin, palette):
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)[:135]))
    page.route("**/*", lambda route: route.abort())
    page.set_content(f'<!doctype html><html><style>{CSS}</style><body class="{skin}"><main></main></body></html>')
    check_toolbar(page)
    check_kpi_palette(page, palette)
    page.evaluate(RENDER, rows)
    # Chromium paints this SVG attribute, but Editor rejects the entire chart before display.
    if page.locator("svg[vector-effect], svg [vector-effect]").count():
        raise RuntimeError("The rendered SVG uses vector-effect, which is unsupported in Editor")
    if page.locator("main [data-role]").count():
        raise RuntimeError("DataLens Cloud rejects data-role in generated HTML. Use data-id for event targets.")
    state = page.evaluate(CHECK)
    if page.locator('main [role="status"]').count():
        raise RuntimeError("Synthetic chart with data rendered an empty or error state")
    failures = [item for item in state if any(item[1:5])]
    if failures:
        raise RuntimeError(f"Unexpected overflow or intersecting labels: {failures}")
    if page.locator("#compact-trend svg").evaluate("e => e.getBoundingClientRect().height") < 17:
        raise RuntimeError("Comparison squeezed the visible sparkline below its minimum height")
    if page.locator("#comparison-matrix [role=columnheader]").evaluate_all(
        "cells => cells.some(e => e.scrollHeight > e.clientHeight + 1 || e.scrollWidth > e.clientWidth + 1)"
    ):
        raise RuntimeError("A numeric matrix header or its hint is clipped")
    if width >= 1440 and page.locator("#annual-amount svg").evaluate(
        "e => e.getBoundingClientRect().width > e.parentElement.clientWidth + 1"
    ):
        raise RuntimeError("Annual comparison requires scrolling just to see the last period")
    if page.locator('#annual-amount text[font-weight="600"]').count():
        raise RuntimeError("Wide actual labels span adjacent months on a compact comparison")
    check_legend(page)
    fits = page.locator("#compact").evaluate("""el => {
      const rect = selector => el.querySelector(selector).getBoundingClientRect();
      const value = rect('[data-id="kpi-value"]');
      const delta = rect('[data-id="kpi-delta"]');
      const prior = rect('[data-id="kpi-previous"]');
      const plot = rect('svg');
      return delta.left > value.right && delta.top < value.bottom &&
        prior.top >= value.bottom && plot.height >= 18 && plot.top >= prior.bottom &&
        plot.bottom <= el.getBoundingClientRect().bottom;
    }""")
    if not fits:
        raise RuntimeError("Narrow KPI lost its side badge, prior value or sparkline")
    check_calendar_card(page, "calendar", "1 736", "1 116", "+56%", wrapped=False)
    check_calendar_card(page, "calendar-amount", "1 071 605 334 ₽", "1 071 605 117 ₽", "+0,00002%", wrapped=True)
    # A tall viewBox squeezed into the remaining height can center the line inside a full-width SVG.
    # Measure the rendered endpoints, including the real SVG transform and a gap in the data.
    for key in ("compact", "kpi", "small", "calendar", "calendar-amount"):
        edges = page.locator("#" + key).evaluate("""el => {
          const points = [...el.querySelectorAll('circle[data-id^="sparkline-point-"]')];
          const middle = point => {
            const box = point.getBoundingClientRect();
            return box.x + box.width / 2;
          };
          const row = el.querySelector('[data-id="kpi-value"]').parentElement.getBoundingClientRect();
          return [middle(points[0]) - row.left, row.right - middle(points.at(-1))];
        }""")
        if any(distance < 0 or distance > 4 for distance in edges):
            raise RuntimeError(f"Sparkline misses KPI content edges in {key} at {width}px: {edges}")
    readable = page.locator("#mixed").evaluate("""el => {
      const boxes = selector => [...el.querySelectorAll(selector)];
      const bars = boxes('rect[opacity="0.90"]').map(b => b.getBoundingClientRect());
      const all = boxes('text[font-weight="600"]');
      const actual = new Set(['105', '95', '118', '120', '110', '113']);
      const targets = new Set(['102', '98', '117', '121', '108', '111']);
      const shown = new Set(all.map(t => t.textContent));
      if (all.length !== actual.size + targets.size ||
          ![...actual, ...targets].every(v => shown.has(v))) return false;
      const inside = all.filter(t => {
        const r = t.getBoundingClientRect();
        return bars.some(b => r.left < b.right && b.left < r.right && r.top < b.bottom && b.top < r.bottom);
      });
      const moved = inside.filter(t => actual.has(t.textContent));
      if (!moved.length || moved.some(t => getComputedStyle(t).fill !== 'rgb(255, 255, 255)')) return false;
      const labels = inside.filter(t => targets.has(t.textContent));
      return labels.length > 0 && labels.every(t => {
        const style = getComputedStyle(t);
        return style.fill === getComputedStyle(t.ownerSVGElement).color &&
          style.stroke === getComputedStyle(el).backgroundColor &&
          style.fill !== style.stroke && style.paintOrder.startsWith('stroke');
      });
    }""")
    if not readable:
        raise RuntimeError("Missing or indistinguishable line labels on top of bars")
    for key in ("pie", "donut"):
        legend = page.locator(f"#{key}").evaluate("""el => {
          const frame = el.firstElementChild.getBoundingClientRect();
          const rows = [...el.querySelectorAll('div[data-id]')];
          return rows.length > 0 && rows.every(row => {
            const r = row.getBoundingClientRect();
            const cells = [...row.children];
            return r.left >= frame.left + 11.5 && r.right <= frame.right - 11.5 &&
              cells.every((c,i) => getComputedStyle(c).fontSize === '12px' &&
                c.scrollWidth <= c.clientWidth + 1 &&
                (!i || c.getBoundingClientRect().left >= cells[i-1].getBoundingClientRect().right));
          });
        }""")
        if not legend:
            raise RuntimeError(f"Unreadable legend or missing side padding in {key} at {width}px")
    tiles = page.locator("#treemap svg").text_content()
    if any(s not in tiles for s in ("Север", "Юг", "Центр", "млн ₽", "%")) or page.locator("#treemap div[data-id]").count():
        raise RuntimeError(f"Missing tile labels or repeated legend in treemap at {width}px")
    fits = page.locator("#share-bars div[data-id], #pareto div[data-id]").evaluate_all("""rows =>
      rows.length === 5 && rows.every(row => {
        const [name,track,end] = [...row.children].map(cell => cell.getBoundingClientRect());
        const badge = row.querySelector('b').getBoundingClientRect();
        return name.right < track.left && track.right < end.left &&
          badge.left >= track.left && badge.right <= track.right + 1 && badge.bottom <= track.bottom + 1 &&
          row.scrollWidth <= row.clientWidth + 1;
      })""")
    if not fits:
        raise RuntimeError(f"Overlapping amounts or clipped share labels at {width}px")
    column = page.locator("#share-column [data-id=contributions]").evaluate("""labels => {
      const stack = labels.previousElementSibling, parts = [...stack.children];
      const bar = stack.getBoundingClientRect(), list = labels.getBoundingClientRect();
      return parts.length === 4 && bar.right < list.left && list.left - bar.right <= 18 &&
        [0.46, 0.40, 0.02, 0.12].every((share,i) =>
          Math.abs(parts[i].getBoundingClientRect().height / bar.height - share) < 0.002) &&
        stack.innerText.includes('46,0%') && !parts[2].innerText.trim() &&
        labels.innerText.includes('2,0%') && labels.innerText.includes('460 кг') &&
        labels.scrollWidth <= labels.clientWidth + 1;
    }""")
    if not column:
        raise RuntimeError(f"Contribution geometry or small share label changed at {width}px")
    stages = page.locator("#funnel [data-id]").evaluate_all("""rows => rows.map((row, i) => {
      const badge = row.querySelector('b');
      const label = badge?.nextElementSibling;
      return badge?.textContent === String(i + 1) && label?.innerText.trim().length > 0 &&
        badge.getBoundingClientRect().right < label.getBoundingClientRect().left &&
        label.scrollWidth <= label.clientWidth + 1 &&
        label.getBoundingClientRect().right <= row.children[1].getBoundingClientRect().left;
    })""")
    if not stages or not all(stages):
        raise RuntimeError(f"Missing or overlapping funnel stage at {width}px")
    if output:
        page.screenshot(path=output / f"{width}-{skin}.png", full_page=True)
    columns_hint = "Версия компонента на дату выпуска"
    hovers = 0
    for key in rows:
        section = page.locator("#" + key)
        section.scroll_into_view_if_needed()
        if key in {"comparison-matrix", "weekly-totals", "sankey"}:
            hidden = section.evaluate(UNREACHABLE)
            if hidden:
                raise RuntimeError(f"Labels remain hidden after scrolling {key} at {width}px: {hidden}")
        if key == "source-status":
            status = section.inner_text()
            if "07:15 UTC" not in status or "Нет времени обновления" not in status:
                raise RuntimeError("Unverified time or lost time zone in source list")
            continue
        if key == "annual":
            labels = section.locator('text[font-weight="600"]').all_text_contents()
            if not all(f"{1010 + i*10:,}".replace(",", " ") in labels for i in range(12)):
                raise RuntimeError("Missing actual after label placement near plan")
        targets = section.locator('[data-id]:not([data-id^="legend-"])')
        if targets.count() == 0:
            raise RuntimeError(f"Missing points in {key}")
        ids = set()
        if key == "matrix" and targets.first.get_attribute("data-id") != "matrix-head-2-0":
            raise RuntimeError("Grouped column header lost its hover target")
        edges = (targets.first,) if key == "kpi-value-only" else (targets.first, targets.last)
        for target in edges:
            page.mouse.move(1, 1)
            point = target.evaluate(HIT_POINT)
            if point is None:
                raise RuntimeError(f"Unreachable mark {target.get_attribute('data-id')} in {key}")
            page.evaluate("window.lastTooltip=null")
            page.mouse.move(*point)
            tip = page.evaluate("window.lastTooltip")
            if (not tip or tip["key"] != key or tip["id"] != target.get_attribute("data-id")
                    or not tip.get("text") or "undefined" in tip["text"]):
                raise RuntimeError(f"Missing tooltip at {target.get_attribute('data-id')} in {key}")
            if key in {"matrix", "weekly"} and " \u00b7 " in tip["text"]:
                raise RuntimeError(f"Generated tooltip includes a redundant separator in {key}")
            if key == "matrix" and tip["id"].startswith("matrix-head-") and columns_hint not in tip["text"]:
                raise RuntimeError("Grouped column tooltip is missing its definition")
            if key == "annual" and "Факт минус план" not in tip["text"]:
                raise RuntimeError("Signed plan comparison missing in annual chart")
            if key == "annual-amount" and tip["id"] == "combo-bucket-11" and (
                "1 000 000 120" not in tip["text"] or "1 200 000 012" not in tip["text"]
            ):
                raise RuntimeError("Last month lost an exact amount")
            if key == "bullet-actual-target":
                # Use the same theme and CSS cascade as the chart. The sample has
                # a shortfall with growth, then a surplus with negative growth.
                signals = section.evaluate("""(el, html) => {
                  const pop = document.createElement('div');
                  pop.style.cssText = 'position:absolute;visibility:hidden';
                  pop.innerHTML = html;
                  el.append(pop);
                  const values = [...pop.querySelectorAll('strong')].slice(1);
                  const probe = document.createElement('span');
                  pop.append(probe);
                  const match = (i, sign, role) => {
                    probe.style.color = 'var(--g-color-text-' + role + ')';
                    return values[i]?.textContent.startsWith(sign) &&
                      getComputedStyle(values[i]).color === getComputedStyle(probe).color;
                  };
                  const ok = el.querySelector('[data-id]').getAttribute('data-id') ===
                    window.lastTooltip.id ? match(2,'−','danger') && match(4,'+','positive') :
                    match(2,'+','positive') && match(4,'−','danger');
                  pop.remove();
                  return ok;
                }""", tip["text"])
                if not signals:
                    raise RuntimeError(f"Wrong comparison sign or visible color in {skin} at {tip['id']}")
            ids.add(tip["id"])
            hovers += 1
        if len(ids) != len(edges):
            raise RuntimeError(f"Unreachable edge in {key}")
        clipped = section.evaluate(SCROLL)
        if not all(clipped) or (key in {"heat", "weekly", "matrix"} and not clipped):
            raise RuntimeError(f"Unreachable last column or row in {key}")
    page.evaluate("window.scrollTo(0,document.documentElement.scrollHeight)")
    if errors or not page.evaluate("window.scrollY+innerHeight>=document.documentElement.scrollHeight-1"):
        raise RuntimeError(f"Rendering or scroll failure: {errors}")
    if output:
        page.screenshot(path=output / f"end-{width}-{skin}.png", full_page=True)
    print(json.dumps({"width": width, "theme": skin, "widgets": len(state), "hovers": hovers, "end": True}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--executable", help="Optional local Chromium executable")
    parser.add_argument("--selectors-only", action="store_true", help="Run only the synthetic group interactions")
    parser.add_argument("--output", type=Path, help="New directory for synthetic screenshots")
    args = parser.parse_args()
    if args.output:
        args.output.mkdir(parents=True, exist_ok=False)
    with sync_playwright() as api:
        browser = api.chromium.launch(
            headless=True,
            executable_path=args.executable,
            chromium_sandbox=True,
            args=["--disable-background-networking", "--no-first-run"],
        )
        try:
            for edition in ("yacloud", "enterprise"):
                verify_selector_apply(browser, edition)
            if args.selectors_only:
                return
            with tempfile.TemporaryDirectory() as tmp:
                rows = gallery(Path(tmp))
                palette = gallery(Path(tmp), palette_only=True)
            for width in [420, 1440, 1920]:
                for skin in ("light", "dark"):
                    page = browser.new_page(
                        viewport={"width": width, "height": 870}, color_scheme=skin, service_workers="block"
                    )
                    try:
                        inspect(page, rows, args.output, width, skin, palette)
                    finally:
                        page.close()
        finally:
            browser.close()


if __name__ == "__main__":
    main()
