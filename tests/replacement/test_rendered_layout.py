"""Inspect the authored SVG instead of accepting a style flag as evidence."""

import math
import re
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from itertools import pairwise

import pytest
from test_visual_fidelity import render


def _lines(width=376, n=15, *, equal=False, previous=False):
    rows = []
    for i, color in enumerate(["#3976DB", "#00978C", "#AC62C8"]):
        vals = [
            round(156 + math.sin(x * (0.11 if n > 80 else 0.53) + i * (0 if equal else 0.13)) * 22) for x in range(n)
        ]
        row = {"type": "line", "values": vals, "name": f"Metric {i}", "color": color}
        if previous:
            row["comparisonValues"] = [v + 3 for v in vals]
        rows.append(row)
    return _svg(rows, n, width)


def _svg(rows, n, width, **options):
    data = {
        "categories": [(date(2026, 1, 1) + timedelta(days=i)).isoformat() for i in range(n)],
        "grain": "day",
        "series": rows,
        **options,
    }
    html = render(
        "period_series",
        {"metric": {}, "date": {}, "comparison": {}, "prepared_data": data},
        {"width": width, "height": 337},
    )
    return ET.fromstring(re.search(r"<svg\b.*?</svg>", html, re.DOTALL).group())


def _labels(svg):
    return [text for text in svg.iter("text") if text.get("font-weight") == "600"]


def test_line_labels_on_bars_use_the_theme_and_keep_series_colors():
    bar = {"type": "bar", "name": "Actual", "values": [105, 106], "color": "#16775C"}
    line = {"type": "line", "name": "Target", "values": [102, 104], "color": "#617490"}
    svg = _svg([bar, line], 2, 480)
    bars = [rect for rect in svg.iter("rect") if rect.get("fill") == bar["color"]]
    labels = [t for t in _labels(svg) if t.text in {"102", "104"}]
    assert len(labels) == len(bars) == 2
    halo, mark = svg.iter("polyline")
    assert mark.get("stroke") == line["color"] and "--g-color-base-background" in halo.get("stroke")
    assert mark.get("points") == halo.get("points")
    assert float(halo.get("stroke-width")) > float(mark.get("stroke-width"))
    for tag, rect in zip(labels, bars, strict=True):
        assert float(rect.get("x")) < float(tag.get("x")) < float(rect.get("x")) + float(rect.get("width"))
        assert float(rect.get("y")) < float(tag.get("y")) < float(rect.get("y")) + float(rect.get("height"))
        assert "--g-color-text-primary" in tag.get("fill")
        assert "--g-color-base-background" in tag.get("stroke")
        assert tag.get("paint-order") == "stroke"
    single = _svg([line], 2, 480)
    assert any(t.get("stroke") == line["color"] for t in single.iter("polyline"))
    plain = _labels(single)
    assert plain and all(line["color"] in t.get("fill") and "--g-color-text-primary" in t.get("fill")
                         and t.get("stroke") is None for t in plain)


@pytest.mark.parametrize(
    "width,n,previous", [(376, 15, False), (590, 15, True), (912, 15, False), (376, 365, False), (880, 365, True)]
)
def test_line_labels_clear_all_plotted_segments(width, n, previous):
    svg = _lines(width, n, previous=previous)
    labels = _labels(svg)
    assert len(labels) >= 2
    assert len(labels) <= (max(5, width // 26) if n > 100 else 3 * n)
    segments = []
    for mark in svg.iter("polyline"):
        points = [tuple(map(float, p.split(","))) for p in mark.get("points").split()]
        segments.extend(pairwise(points))
    for tag in labels:
        x, y = float(tag.get("x")), float(tag.get("y"))
        half = 3.5 * len(tag.text)
        for (x0, y0), (x1, y1) in segments:
            if x1 < x - half or x0 > x + half:
                continue
            ys = [y0 + (y1 - y0) * (a - x0) / (x1 - x0) for a in (max(x0, x - half), min(x1, x + half))]
            assert max(ys) < y - 10 or min(ys) > y + 2, (tag.text, (x, y), (x0, y0), (x1, y1))
    assert len([e for e in svg.iter("rect") if e.get("data-id", "").startswith("combo-bucket-")]) == n


def test_duplicate_line_points_are_not_labeled_three_times():
    svg = _lines(900, 8, equal=True)
    labels = _labels(svg)
    assert 2 <= len(labels) <= 8
    ticks = [int(t.text) for t in svg.iter("text") if t.get("text-anchor") == "end"]
    assert 0 < min(ticks) <= 144 and max(ticks) >= 178


def test_dense_bars_never_overlap_other_time_intervals_and_totals_are_readable():
    bars = [
        {"type": "bar", "name": name, "color": color, "values": [x] * 100}
        for x, name, color in [(19, "Positive", "#126086"), (-4, "Correction", "#784A8C")]
    ]
    svg = _svg(bars, 100, 392, stacked=True)
    rects = [tag for tag in svg.iter("rect") if tag.get("rx") is not None]
    assert len(rects) == 200 and all(float(r.get("opacity", "1")) == 1 for r in rects)
    for i in range(2, len(rects), 2):
        left = float(rects[i - 2].get("x"))
        assert left + float(rects[i - 2].get("width")) <= float(rects[i].get("x")) + 0.12
    for bar in bars:
        bar["values"] = bar["values"][:6]
    svg = _svg(bars, 6, 912, stacked=True)
    assert sum(t.text == "-4" for t in _labels(svg)) == 6
    assert sum(t.text == "19" for t in _labels(svg)) == 6


@pytest.mark.parametrize("width,n", [(376, 15), (376, 365), (646, 12), (880, 365)])
def test_dense_time_axis_retains_first_and_last_dates(width, n):
    svg = _lines(width, n)
    dates = [
        (tag.findtext("title"), tag.find("title").tail) for tag in svg.iter("text") if tag.find("title") is not None
    ]
    assert dates[0] == ("2026-01-01", "01.01.26")
    end = date(2026, 1, 1) + timedelta(days=n - 1)
    assert dates[-1] == (end.isoformat(), end.strftime("%d.%m.%y"))
    assert len(dates) >= 4
    assert len(set(dates)) == len(dates)


def test_readable_segment_values_in_a_compact_stack_remain_visible():
    rows = [{"type": "bar", "name": str(n), "color": "#308175", "values": [n] * 12} for n in (21, 32)]
    svg = _svg(rows, 12, 376, stacked=True)
    for expected in ("21", "32", "53"):
        assert sum(tag.text == expected for tag in _labels(svg)) == 12


def test_dense_labels_are_distributed_across_the_year():
    svg = _lines(920, 365)
    labels = _labels(svg)
    bins = {int(float(label.get("x")) * 4 / 920) for label in labels}
    assert bins == {0, 1, 2, 3}
