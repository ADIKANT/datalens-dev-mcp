"""Check the same category designs with one, many and filtered groups."""

import re
import subprocess

import pytest
from test_editor_templates import _render_jobs, runtime

from datalens_dev_mcp.assets.recipes import ACTUAL, SIGNALS
from datalens_dev_mcp.authoring.recipes import compile_recipe


def view(template, rows, *, width=620, metric=None, focus="datum-0", **options):
    family = ("part_to_whole" if template in {"share-bars", "share-column", "treemap", "donut"} else
              "distribution" if template in {"bubble", "scatter"} else "category_chart")
    draft = compile_recipe(family, {"template": template, "metric": {"label": "Net", **(metric or {})},
                                    "prepared_data": {"rows": rows}, **options})["draft"]
    return runtime(draft, width=width, height=270, focus=focus)


def test_target_color_describes_outcome_and_keeps_percentage_point_sign():
    rows = [{"label": "A", "value": .2004, "target": .2},
            {"label": "B", "value": .155, "target": .2}]
    metric = {"value_scale": "fraction", "direction": "lower_is_better"}
    out = view("bullet-actual-target", rows, metric=metric)
    assert "План 20,0%" in out["html"]
    assert ">%<" not in out["html"]
    assert "+0,04 п. п." in out["tip"] and "20,04%" in out["tip"]
    assert "−4,5 п. п." in out["html"]
    for part, role in zip(out["html"].split('data-id="datum-1"'), ("negative", "positive"), strict=True):
        assert f"background:{SIGNALS[role]}" in part
        assert "--g-color-text-" + ("danger" if role == "negative" else "positive") in part
    assert "20,04%" in out["html"] and "%%" not in out["html"]
    rows[0]["target"] = .3
    neutral = view("bullet-actual-target", rows, metric={"value_scale": "fraction"})
    assert "План 20" not in neutral["html"] and "30,0%" in neutral["tip"]
    assert "--g-color-text-positive" not in neutral["html"]
    assert "#117963" not in neutral["html"]


def test_source_column_names_do_not_assign_an_outcome_to_neutral_bars():
    rows = [{"label": "One", "value": 19, "outcome": "#BA3548",
             "gap": {"ink": "#147657", "text": "unrelated column"}}]
    out = view("horizontal-bar", rows)
    assert "unrelated column" not in out["html"] and ACTUAL in out["html"]
    assert "#BA3548" not in out["html"] and "#147657" not in out["html"]


def test_compact_bars_use_the_label_width_and_keep_cumulative_separate():
    def result(label):
        return view("pareto", [{"label": label, "value": 785}, {"label": "B", "value": 15}])
    short = result("A")
    long = result("A category with several words")
    track = r"grid-template-columns:(\d+)px "
    assert int(re.search(track, short["html"])[1]) < int(re.search(track, long["html"])[1])
    assert "text-align:right" in short["html"]
    assert 'justify-content:flex-end' in short["html"] and "98,1%" in short["html"]
    assert "100,0%" in short["html"] and "785" in short["tip"]
    assert "A category with several words" in long["html"]


def test_short_rankings_offer_compact_geometry_and_keep_manual_dimensions():
    def size(count, **presentation):
        args = {"template": "horizontal-bar", "metric": {"label": "Orders"},
                "prepared_data": {"rows": [{"label": str(i), "value": i} for i in range(count)]}}
        return compile_recipe("category_chart", args, presentation)["draft"]["visual_contract"]["geometry"]

    assert size(2)["height"] < size(9)["height"]
    assert size(2, geometry={"height": 11})["height"] == 11


def test_axis_advice_is_scoped_to_marks_that_need_the_labels():
    from datalens_dev_mcp.authoring.advice import advice

    args = {"template": "bubble", "metric": {"label": "Items"},
            "prepared_data": {"rows": [{"label": "North", "x": 4, "y": 9, "size": 10}]}}
    missing = compile_recipe("distribution", args)["draft"]
    assert {w["code"] for w in advice(missing)} >= {"distribution_labels_missing"}
    labeled = compile_recipe("distribution", dict(args, x_label="Price", y_label="Count", size_label="kg"))["draft"]
    assert "distribution_labels_missing" not in {w["code"] for w in advice(labeled)}


def test_filtered_share_keeps_unfiltered_total_in_tooltip_and_export():
    rows = [{"label": "West", "value": 15, "total": 60}]
    out = view("share-bars", rows, metric={"unit": "kg"})
    assert "25,0%" in out["html"] and "25,0%" in out["tip"] and "100,0%" not in out["html"]
    assert "15 kg" in out["tip"] and "60 kg" in out["tip"]
    assert out["raw"] == [["label", "value", "total"], ["West", 15, 60]]
    zero = view("share-bars", [{"label": "West", "value": 0, "total": 0}])
    assert 'role="status"' in zero["html"] and "0,0%" not in zero["html"]
    empty = view("share-bars", [{"label": "West", "value": 0, "total": None}])
    assert 'role="status"' in empty["html"]
    with pytest.raises(ValueError, match="total"):
        view("share-bars", [{"label": "West", "value": 5}])
    for second in [{"value": 55, "total": 60}, {"value": 10, "total": 40}]:
        with pytest.raises((ValueError, subprocess.CalledProcessError)):
            view("share-bars", [*rows, {"label": "East", **second}])


@pytest.mark.parametrize("metric", [{"number_kind": "unit_price"}, {"aggregation": "countd"},
                                    {"unit": "%"}, {"value_scale": "fraction"}])
def test_do_not_infer_totals_from_nonadditive_metrics(metric):
    for template in ("pareto", "donut"):
        with pytest.raises(ValueError, match="additive"):
            view(template, [{"label": "A", "value": 1}], metric=metric)


def test_contribution_column_keeps_small_groups_and_unselected_remainder():
    rows = [{"label": "Large", "value": 740, "total": 1000},
            {"label": "Small", "value": 2, "total": 1000}, {"label": "None", "value": 0, "total": 1000}]
    out = view("share-column", rows, width=292, metric={"unit": "kg", "number_kind": "volume"})
    assert set(re.findall(r"\s(data-[\w-]+)=", out["html"])) == {"data-id"}
    bars, labels = out["html"].split('data-id="contributions"')
    assert "74,0%" in bars and "0,2%" not in bars
    assert "Large" in labels and "740 kg" in labels and "74,0%" not in labels
    assert "Small" in labels and "0,2%" in labels and "None" in labels and "0,0%" in labels
    assert "Вне отбора" in labels and "25,8%" in out["html"]
    assert "1 000,00 kg" in out["tip"]
    assert out["raw"][1:] == [[r["label"], r["value"], r["total"]] for r in rows]


def test_treemap_labels_include_quantity_without_repeating_a_complete_key():
    rows = [{"label": "West", "value": 60}, {"label": "East", "value": 40}]
    out = view("treemap", rows, metric={"unit": "kg"})
    svg = out["html"].split("</svg>")[0]
    assert "60 kg" in svg and "West" in svg and "60,0%" in svg
    assert out["html"].count("West") == 1
    data = [*rows, {"label": "Entire small region", "value": 1}, {"label": "Zero", "value": 0}]
    draft = compile_recipe("part_to_whole", {
        "template": "treemap", "metric": {"label": "Weight"}, "prepared_data": {"rows": data},
    })["draft"]
    dense, = _render_jobs([{"tabs": draft["tabs"], "noState": True, "width": 248, "height": 270}])
    assert "Entire small region" in dense["html"].split("</svg>")[1]
    assert "legend-view-list" not in dense["html"]
    initial = runtime(draft, width=248)
    assert 'data-id="legend-view-list"' in initial["html"] and "Zero" not in initial["html"]
    ignored = runtime(draft, width=248, clicks=["datum-0", "legend-0", "chart-hint"])
    assert ignored["html"] == initial["html"] and not ignored["state"]
    listing = runtime(draft, width=248, clicks=["legend-view-list"], state={"other": True})
    assert "<svg" not in listing["html"] and 'data-id="legend-view-tiles"' in listing["html"]
    assert all(row["label"] in listing["html"] for row in data)
    assert listing["raw"] == initial["raw"] and listing["state"]["other"]
    restored = runtime(draft, width=248, clicks=["legend-view-tiles"], state=listing["state"])
    assert restored["html"] == initial["html"]


@pytest.mark.parametrize("template", ["stacked-100", "grouped-bar"])
def test_group_focus_keeps_the_original_scale_denominator_and_export(template):
    def build(names, **settings):
        rows = [{"label": "North", "series": name, "value": value}
                for name, value in zip(names, (3, 9), strict=True)]
        return compile_recipe("category_chart", {
            "template": template, "metric": {"label": "Count", "additive": True},
            "prepared_data": {"rows": rows},
        }, settings)["draft"]

    chart = build(["A", "B"])
    initial = runtime(chart, focus="datum-0")
    focused = runtime(chart, focus="datum-0", clicks=["legend-0", "legend-2", "datum-1"])
    assert 'data-id="datum-1"' in initial["html"] and 'data-id="datum-1"' not in focused["html"]
    assert focused["model"]["hi"] == initial["model"]["hi"] == 9
    assert focused["raw"] == initial["raw"] and focused["tip"] == initial["tip"]
    if template == "stacked-100":
        assert "width:25%" in focused["html"] and "25,0%" in focused["html"]
        assert all(v in focused["tip"] for v in (">3<", "25,0%", ">12<"))
    assert runtime(chart, clicks=["legend-0"], state=focused["state"])["html"] == initial["html"]
    changed = runtime(build(["C", "D"]), state=focused["state"])
    assert 'data-id="datum-1"' in changed["html"]
    hidden = runtime(build(["A", "B"], legend={"mode": "hidden"}))
    assert 'data-id="legend-' not in hidden["html"] and 'data-id="datum-1"' in hidden["html"]


def test_bubble_legend_explains_area_and_both_coordinates_without_ambiguous_numbers():
    points = [{"label": "138", "x": 22.4, "y": 103, "series": "Group A", "size": 39},
              {"label": "13", "x": 31.7, "y": 32, "series": "Group B", "size": 33}]
    out = view("bubble", points, x_label="Item price", y_label="Orders", size_label="Weight, kg")
    assert "Площадь" in out["html"] and "Weight, kg" in out["html"]
    for part in ("Item price", "Orders", "Group A", "Group B"):
        assert part in out["html"]
    assert all(text in out["tip"] for text in ("138", "22,4", "103", "Weight, kg", "39"))
    assert out["raw"][1][-3:] == [22.4, 103, 39]
    chart = compile_recipe("distribution", {
        "template": "bubble", "metric": {"label": "Net"}, "x_label": "Item price", "y_label": "Orders",
        "size_label": "Weight, kg", "prepared_data": {"rows": points},
    })["draft"]
    focused = runtime(chart, width=620, height=270, clicks=["legend-1"])
    assert 'data-id="datum-0"' not in focused["html"] and focused["raw"] == out["raw"]
    circle = re.compile(r'<circle data-id="datum-1"[^>]+>')
    assert circle.search(focused["html"])[0] == circle.search(out["html"])[0]


def test_normalized_columns_keep_period_order_and_distinguish_a_missing_group_from_zero():
    rows = [{"label": month, "series": name, "value": n} for month, name, n in (
        ("Jan", "Site", 2), ("Jan", "App", 6), ("Feb", "App", 0), ("Feb", "Site", 0),
    )]

    def build(data, **metric):
        return compile_recipe("category_chart", {
            "template": "normalized-column", "metric": {"label": "Orders", **metric},
            "prepared_data": {"rows": data},
        })["draft"]

    for metric in ({}, {"additive": False}, {"additive": True, "unit": "%"},
                   {"additive": True, "aggregation": "countd"}):
        with pytest.raises(ValueError, match="additive"):
            build(rows, **metric)
    draft = build(rows, additive=True)
    full = runtime(draft, focus="datum-0")
    assert [g["name"] for g in full["model"]["groups"]] == ["Jan", "Feb"]
    assert full["model"]["groups"][1]["ids"] == [3, 2]
    assert [r["share"] for r in full["model"]["rows"]] == ["25,0%", "75,0%", "–", "–"]
    focus = runtime(draft, clicks=["legend-0"], focus="datum-0")
    assert "height:25%" in focus["html"] and "height:75%" not in focus["html"]
    assert all(value in focus["tip"] for value in (">2<", ">8<", "25,0%"))
    assert "100,0%" not in focus["html"] and focus["raw"] == full["raw"]
    incomplete = runtime(build(rows[:-1], additive=True))
    assert 'role="status"' in incomplete["html"] and "25,0%" not in incomplete["html"]
    for invalid in (rows + rows[:1], [{**rows[0], "value": -1}, *rows[1:]]):
        with pytest.raises(subprocess.CalledProcessError):
            runtime(build(invalid, additive=True))
