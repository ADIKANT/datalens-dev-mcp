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
    register("adaptive", "period_series", {
        "categories": ["Север", "Восток", "Запад", "Алтай", "Урал", "Юг"],
        "series": [
            {"name": name, "type": kind, "role": role, "values": values, "unit": "%", "format": "percent"}
            for name, kind, role, values in [
                ("Принято", "bar", "actual", [72.5, 63.2, 76.6, 91.5, 93.1, 75.5]),
                ("Доставлено", "bar", "actual", [60.1, 68.4, 68.0, 90.3, 86.3, 79.7]),
                ("Цель", "line", "target", [81.7] * 6),
                ("План", "line", "target", [81.72] * 6),
            ]
        ],
    }, 300, {"labels": {"percent_precision": 1}})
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
    for key, second in (("paired-bars", [12358, 11248]), ("thin-stack", [158, 248])):
        register(key, "period_series", {
            "categories": ["2025-01-01", "2026-01-01"], "stacked": key == "thin-stack",
            "series": [{"type": "bar", "name": "Первый", "values": [12347, 11239]},
                       {"type": "bar", "name": "Второй", "values": second}],
        }, 325)
    register("scaled-pairs", "period_series", {
        "categories": dates(14),
        "series": [{"type": "bar", "name": "Ordered", "values": [4100000] * 14},
                   {"type": "bar", "name": "Shipped", "values": [3900000] * 14}],
    }, 320)
    # Exercise each HTML renderer, including presets that normally read a Dataset.
    first, last = date(2024, 1, 1), date(2026, 1, 4)
    records = [{"Дата": (first + timedelta(days=i)).isoformat(), "Сумма": 10 + i % 7}
               for i in range((last - first).days + 1)]
    for family, examples in editor_examples().items():
        if recipes[family]["object_type"] != "advanced-chart_node":
            continue
        for slug, sample in examples.items():
            if slug == "signed-ranking":
                # The last page should be shorter than the first one.
                sample["bindings"]["prepared_data"]["rows"] = [
                    {"label": f"Группа {i}", "values": [i - 25, 10 - i]} for i in range(53)
                ]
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


THEME_CHECK = Path(__file__).with_name("check_theme_contrast.js").read_text(encoding="utf-8")


def table_samples(root):
    samples = editor_examples()["editor_table"]
    sample = samples["detail-table"]["bindings"]
    sample["columns"][-1].update(kind="delta", direction="higher_is_better", data_bar=True)
    sample["prepared_data"]["rows"][-1]["total"] = -7
    sample["prepared_data"]["total"] = {"region": "Total", "total": 11}
    return {key: compile_recipe("editor_table", **item, project_root=root,
                                user_config_path=root / "absent.json")["draft"]["tabs"]["prepare.js"]
            for key, item in samples.items()}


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
#paired-bars { max-width:300px }
#thin-stack { max-width:440px }
#calendar, #calendar-amount {
  max-width:663px;
  font:13px/18px Arial,sans-serif
}
#calendar-amount { width:186px }
@media (max-width: 480px) {
  #compact { width:186px }
  #calendar { max-width:220px }
}
/* Reference DataLens surfaces include translucent text, status tints and grid lines. */
:root {
  --g-color-base-background:#fff;
  --g-color-base-float:#fff;
  --g-color-base-generic:#0000000d;
  --g-color-base-generic-ultralight:#fafafa;
  --g-color-base-generic-medium:#00000026;
  --g-color-text-primary:#000000d9;
  --g-color-text-secondary:#00000080;
  --g-color-text-hint:#0000004d;
  --g-color-line-generic:#0000001a;
  --g-color-base-danger-light:#ff6a5933;
  --g-color-base-warning-light:#ffca2b4d;
  --g-color-base-positive-light:#7fd16933;
  --g-color-text-positive:#76bf62;
  --g-color-text-danger:#e96254;
  --g-color-text-warning:#d3a729;
  --g-color-text-info:#027bfe;
  --g-color-base-info-light:#027bfe1a;
}
.dark {
  background:#28292d;
  --g-color-base-background:#1d1e1f;
  --g-color-base-float:#28292a;
  --g-color-base-generic:#ffffff1a;
  --g-color-base-generic-ultralight:#222323;
  --g-color-base-generic-medium:#ffffff40;
  --g-color-text-primary:#ffffffd9;
  --g-color-text-secondary:#ffffff80;
  --g-color-text-hint:#ffffff4d;
  --g-color-line-generic:#ffffff26;
  --g-color-base-danger-light:#ff6a5933;
  --g-color-base-warning-light:#ffca2b33;
  --g-color-base-positive-light:#7fd16926;
  --g-color-text-positive:#7fd169;
  --g-color-text-danger:#ff6a59;
  --g-color-text-warning:#ffca2b;
  --g-color-text-info:#027bfe;
  --g-color-base-info-light:#027bfe33;
}
.dark section {
  background:#343535;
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
      getParams: () => key === 'tab-menu' ? {dashboard_id:['test']} : {},
      getLoadedData: () => ({source: []})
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
    // Resize the original widget, keeping its click handler, state and data.
    shell.resizeChart = (width, height=h) => {
      shell.style.width = width ? width + 20 + 'px' : '';
      shell.style.height = height + 20 + 'px';
      Object.assign(size, {width:shell.clientWidth - 20, height});
      draw();
    };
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


def check_resizing(page):
    chart = page.locator("#adaptive")
    initial = chart.inner_html()
    # Inspect actual paint bounds. A scrollable inner panel can hide part of a fitting widget.
    samples = chart.evaluate("""el => {
      const box = n => n.getBoundingClientRect();
      return [920, 515, 434, 433, 432, 431, 430, 429, 350, 300, 288, 255, 432].map(width => {
        el.resizeChart(width);
        const svg = el.querySelector('svg'), frame = box(svg.parentNode);
        const buckets = [...svg.querySelectorAll('[data-id^="combo-bucket-"]')];
        const labels = [...svg.querySelectorAll('text[font-weight="600"]')].map(box);
        const ticks = [...svg.querySelectorAll('text title')].map(t => t.textContent);
        const visible = [...buckets, ...svg.querySelectorAll('text')].every(t => {
          const r = box(t);
          return r.width > 0 && r.left >= frame.left - 1 && r.right <= frame.right + 1 &&
            r.top >= frame.top - 1 && r.bottom <= frame.bottom + 1;
        });
        const targets = [2, 3].map(i => box(el.querySelector('div[data-id="legend-' + i + '"]')));
        const split = Math.abs(targets[0].top - targets[1].top) > 1;
        // Adjacent percentages can run together even without a literal overlap.
        const collide = labels.some((a,i) => labels.slice(i+1).some(b =>
          Math.min(a.right,b.right) - Math.max(a.left,b.left) > -3 &&
          Math.min(a.bottom,b.bottom) - Math.max(a.top,b.top) > 1));
        return [width, buckets.length, labels.length, ticks, visible, collide, split];
      });
    }""")
    for width, *result in samples:
        if result != [6, 12, ["Север", "Восток", "Запад", "Алтай", "Урал", "Юг"], True, False, False]:
            raise RuntimeError(f"Clipped plot, crowded values or split target keys at {width}px: {result}")
    if chart.inner_text().count("81,7%") != 1:
        raise RuntimeError("Repeating the rounded target")
    last = chart.locator('[data-id="combo-bucket-5"]')
    last.hover()
    detail = page.evaluate("window.lastTooltip.text")
    if not all(value in detail for value in ("Юг", "81,70%", "81,72%", "75,5%", "79,7%")):
        raise RuntimeError("Last group or precise targets missing from the tooltip")
    # Click the swatch, then resize the same chart in both dimensions before clicking the key text.
    swatch = chart.locator('span[data-id="legend-2"]').first
    swatch.hover()
    if page.evaluate("window.lastTooltip.text"):
        raise RuntimeError("A data tooltip can cover the legend or describe a stale action")
    key = chart.locator('div[data-id="legend-2"]')
    action = key.get_attribute("title")
    swatch.click()
    if not action or action == key.get_attribute("title"):
        raise RuntimeError("Legend action did not change after selection")
    for width, height in ((270, 228), (700, 340)):
        chart.evaluate("(el,[w,h]) => el.resizeChart(w,h)", [width, height])
        last.hover()
        tip = page.evaluate("window.lastTooltip.text")
        if "81,70%" not in tip or "81,72%" in tip or chart.locator('text[font-weight="600"]').count():
            raise RuntimeError("Target selection lost or duplicated on resize")
    chart.locator('span[data-id="legend-2"]').last.click()
    chart.evaluate("el => el.resizeChart()")
    if chart.inner_html() != initial:
        raise RuntimeError("Unexpected change after resizing and restoring the selection")


def check_row_actions(page):
    # A successful API read cannot detect a button covered by another hover target.
    tree = page.locator("#treemap")
    initial = tree.inner_html()
    toggle = tree.locator('[data-id="legend-view-list"]')
    toggle.hover()
    if page.evaluate("window.lastTooltip.text"):
        raise RuntimeError("Unexpected hint on the list toggle")
    toggle.click()
    tree.evaluate("el => el.resizeChart(320,246)")
    if tree.locator("svg").count() or tree.locator('div[data-id^="datum-"]').count() != 3:
        raise RuntimeError("Treemap did not switch to its full list or lost it on resize")
    tree.locator('div[data-id="datum-2"]').hover()
    if "Юг" not in page.evaluate("window.lastTooltip.text"):
        raise RuntimeError("List hover opened the wrong item")
    tree.locator('[data-id="legend-view-tiles"]').click()
    tree.evaluate("el => el.resizeChart()")
    if tree.inner_html() != initial:
        raise RuntimeError("Failed to return to the same treemap")
    flow = page.locator("#sankey")
    flow.evaluate("el => el.resizeChart(320,266)")
    initial = flow.inner_html()
    edge = flow.locator('path[data-id="datum-0"]')
    other = flow.locator('path[data-id="datum-1"]')
    geometry = other.get_attribute("d")
    amount = other.get_attribute("stroke-width")
    tone = other.get_attribute("stroke")
    point = edge.evaluate(HIT_POINT)
    if not point:
        raise RuntimeError("The first flow is unreachable")
    page.mouse.click(*point)
    if (other.get_attribute("stroke") == tone or other.get_attribute("d") != geometry
            or other.get_attribute("stroke-width") != amount):
        raise RuntimeError("Flow selection is lost or changes the underlying quantities")
    page.mouse.click(*point)
    if flow.inner_html() != initial:
        raise RuntimeError("Clicking the same flow did not restore all links")
    flow.evaluate("el => el.resizeChart()")
    stack = page.locator("#stacked-100")
    original = stack.inner_html()
    key = stack.locator('[data-id="legend-1"]')
    key.click(position={"x": 5, "y": 7})
    segment = stack.locator('[data-id="datum-1"]').last
    ratio = segment.evaluate("el => el.getBoundingClientRect().width / el.parentNode.getBoundingClientRect().width")
    segment.hover()
    tip = page.evaluate("window.lastTooltip.text")
    if (abs(ratio - 15.2 / (134.7 + 15.2)) > .001 or "10,1%" not in tip
            or "149,9" not in tip or stack.locator('[data-id="datum-0"]').count()):
        raise RuntimeError("Selected share changed its denominator, amount or hover target")
    key.click()
    if stack.inner_html() != original:
        raise RuntimeError("The normalized bars did not return to the full selection")
    columns = page.locator("#normalized-column")
    original = columns.inner_html()
    columns.locator('[data-id="legend-0"]').click()
    columns.evaluate("el => el.resizeChart(282,230)")
    mark = columns.locator('[data-id="datum-2"]').last
    fraction = mark.evaluate("e => e.getBoundingClientRect().height / e.parentNode.getBoundingClientRect().height")
    mark.hover()
    tip = page.evaluate("window.lastTooltip.text")
    if abs(fraction - .25) > .001 or any(v not in tip for v in ("Фев", "25,0%", "50", "200")):
        raise RuntimeError("Selected column no longer shows the share in the original month")
    columns.locator('[data-id="legend-0"]').click()
    columns.evaluate("el => el.resizeChart()")
    if columns.inner_html() != original:
        raise RuntimeError("The monthly groups changed on restore")
    for kind in ("donut", "pie"):
        chart = page.locator("#" + kind)
        before = chart.inner_html()
        row = chart.locator('div[data-id="datum-1"]')
        sector = chart.locator('svg [data-id="datum-1"]')
        geometry = sector.get_attribute("d")
        row.click()
        if (sector.get_attribute("d") != geometry or sector.get_attribute("stroke-width") != "3"
                or "36,2%" not in row.inner_text()):
            raise RuntimeError(f"Selecting a row distorted the proportions in {kind}")
        point = sector.evaluate(HIT_POINT)
        if not point:
            raise RuntimeError(f"Unreachable sector in {kind}")
        page.mouse.click(*point)
        if chart.inner_html() != before:
            raise RuntimeError(f"Clicking a sector failed to restore {kind}")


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


def inspect(page, rows, output, width, skin, palette, tables):
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)[:135]))
    page.route("**/*", lambda route: route.abort())
    page.set_content(f'<!doctype html><html><style>{CSS}</style><body class="{skin}"><main></main></body></html>')
    page.evaluate(THEME_CHECK)
    cells = page.evaluate("sources => inspectTables(sources)", tables)
    if cells["failures"] or not cells["bars"] or cells["tables"] != len(tables):
        raise RuntimeError(f"Check table text on the bar and on the surrounding cell in {skin}: {cells}")
    check_toolbar(page)
    check_kpi_palette(page, palette)
    page.evaluate(RENDER, rows)
    # Chromium paints this SVG attribute, but Editor rejects the entire chart before display.
    if page.locator("svg[vector-effect], svg [vector-effect]").count():
        raise RuntimeError("The rendered SVG uses vector-effect, which is unsupported in Editor")
    if page.locator("main [data-role]").count():
        raise RuntimeError("DataLens Cloud rejects data-role in generated HTML. Use data-id for event targets.")
    state = page.evaluate(CHECK)
    report = page.evaluate("() => themeCheck(document.querySelector('main'))")
    if report["labels"] < len(rows) or report["failures"]:
        raise RuntimeError(f"Low label contrast at {width}px in {skin}: {report['failures'][:5]}")
    tip_labels = 0
    if page.locator('main [role="status"]').count():
        names = page.locator('main [role="status"]').evaluate_all("els => els.map(e => e.closest('section').id)")
        raise RuntimeError(f"Synthetic chart with data rendered an empty or error state in {names}")
    failures = [item for item in state if any(item[1:5])]
    if failures:
        raise RuntimeError(f"Unexpected overflow or intersecting labels: {failures}")
    scaled = page.locator("#scaled-pairs svg")
    if scaled.evaluate("e => e.getBoundingClientRect().width") >= 800:
        centers = scaled.evaluate("""svg => {
          const labels = [...svg.querySelectorAll('text[font-weight="600"]')];
          const bars = [...svg.querySelectorAll('rect')].filter(r => !r.hasAttribute('data-id'));
          const center = r => r.x + r.width / 2;
          return labels.length === 28 && bars.length === labels.length &&
            labels.every((label,i) => {
              const mark = bars[i].getBBox(), box = label.getBBox();
              return label.textContent === (i % 2 ? '3,9' : '4,1') &&
                Math.abs(center(box)-center(mark)) < 1 && box.y + box.height < mark.y;
            });
        }""")
        if not centers:
            raise RuntimeError("Scaled values must appear above the corresponding bars")
    for key, amounts in (("paired-bars", ["12 347", "12 358", "11 239", "11 248"]),
                         ("thin-stack", ["12 347", "158", "12 505", "11 239", "248", "11 487"])):
        actual = page.locator(f'#{key} svg text[font-weight="600"]').all_text_contents()
        if sorted(actual) != sorted(amounts):
            raise RuntimeError(f"Lost a visible amount in {key} at {width}px: {actual}")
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
    if width == 1440:
        check_resizing(page)
        check_row_actions(page)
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
      const bars = boxes('rect[rx]').map(b => b.getBoundingClientRect());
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
      // The widget's surface may differ from the theme background used for a halo.
      // themeCheck measures the actual text against its painted halo in both themes.
      const probe = document.createElement('span');
      probe.style.background = 'var(--g-color-base-background)';
      el.appendChild(probe);
      const halo = getComputedStyle(probe).backgroundColor;
      probe.remove();
      return labels.length > 0 && labels.every(t => {
        const style = getComputedStyle(t);
        return style.fill === getComputedStyle(t.ownerSVGElement).color &&
          style.stroke === halo && parseFloat(style.strokeWidth) >= 2 &&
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
        if key == "tab-menu":
            if not section.evaluate("""el => {
                const links = Array.from(el.querySelectorAll('a'));
                return links.length === 2 && links.every((link, i) => {
                    const tile = link.getBoundingClientRect(), label = link.firstElementChild.getBoundingClientRect();
                    return link.href === 'https://example.org/test?tab=' + ['sales','stock'][i]
                      && Math.abs(tile.left+tile.right-label.left-label.right) < 2
                      && Math.abs(tile.top+tile.bottom-label.top-label.bottom) < 2;
                });
            }"""):
                raise RuntimeError("Missing or misaligned navigation links")
            continue
        if key == "expandable-table":
            if section.locator("colgroup").count():
                raise RuntimeError("Editor rejects colgroup in interactive tables")
            section.locator('[data-id="row-0"]').first.click()
            if not section.locator("td[colspan] span").first.evaluate("""label =>
                    label.nextElementSibling.getBoundingClientRect().left -
                    label.getBoundingClientRect().right >= 10"""):
                raise RuntimeError("Expanded label touches its value")
            section.locator('[data-id="reset-view"]').click()
            if section.locator("td[colspan]").count():
                raise RuntimeError("Expanded row survived reset")
            targets = section.locator('[data-id^="sort-"]')
        elif key == "signed-ranking":
            section.locator('[data-id="page-last"]').click()
            if not section.locator('[data-id="rank-48"]').is_visible():
                raise RuntimeError("Last page did not appear")
            section.locator('[data-id="page-first"]').click()
            if not section.locator('[data-id="rank-0"]').evaluate("row => row.parentElement.scrollTop === 0"):
                raise RuntimeError("First page retained its scroll offset")
            targets = section.locator('[data-id^="rank-"]')
        else:
            targets = section.locator('[data-id]:not([data-id^="legend-"])')
        if targets.count() == 0:
            raise RuntimeError(f"Missing points in {key}")
        ids = set()
        if key == "matrix" and targets.first.get_attribute("data-id") != "matrix-head-2-0":
            raise RuntimeError("Grouped column header lost its hover target")
        edges = (targets.first,) if key == "kpi-value-only" else (targets.first, targets.last)
        for target in edges:
            page.mouse.move(1, 1)
            if key == "signed-ranking":
                target.scroll_into_view_if_needed()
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
            sample = page.evaluate("html => inspectTip(html)", tip["text"])
            if not sample["labels"] or sample["failures"]:
                raise RuntimeError(f"Tooltip contrast in {key}, {skin} at {width}px: {sample['failures'][:3]}")
            tip_labels += sample["labels"]
            if key == "bullet-actual-target":
                # First a shortfall with growth, then a surplus with negative growth.
                expected = [["−", -1], ["+", 1]]
                if target != edges[0]:
                    expected.reverse()
                if sample["changes"][2:5:2] != expected:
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
    print(json.dumps({"width": width, "theme": skin, "widgets": len(state), "hovers": hovers,
                      "labels": report["labels"], "tooltip_labels": tip_labels, "tables": cells["tables"],
                      "table_labels": cells["labels"], "end": True}))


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
                tables = table_samples(Path(tmp))
            for width in [420, 1440, 1920]:
                for skin in ("light", "dark"):
                    page = browser.new_page(
                        viewport={"width": width, "height": 870}, color_scheme=skin, service_workers="block"
                    )
                    try:
                        inspect(page, rows, args.output, width, skin, palette, tables)
                    finally:
                        page.close()
        finally:
            browser.close()


if __name__ == "__main__":
    main()
