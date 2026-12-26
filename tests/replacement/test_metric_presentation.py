"""Business units must survive compilation, rendering, hover and export."""
import re
import subprocess

import pytest
from test_editor_templates import runtime

from datalens_dev_mcp.authoring.recipes import compile_recipe
from datalens_dev_mcp.authoring.validation import validate_drafts


def card(metric, current, previous, **options):
    data = {"value": current, "previous": previous, "previous_period": "01.05–07.05", "points": []}
    draft = compile_recipe("kpi_sparkline", {"metric": {"label": "Metric", **metric},
                           "prepared_data": data}, options)["draft"]
    return runtime(draft, focus="kpi-value")


@pytest.mark.parametrize("kind", [{"number_kind": "count"}, {"number_kind": "unit_price"},
                                  {"number_kind": "volume"}, {"value_scale": "fraction"},
                                  {"value_scale": "percent", "precision": 3}])
def test_metric_defaults_survive_recompilation(kind):
    draft = compile_recipe("category_chart", {"template": "horizontal-bar",
                           "metric": {"label": "Metric", **kind},
                           "prepared_data": {"rows": [{"label": "Item", "value": .42}]}})["draft"]
    checked = validate_drafts([draft])
    assert checked["ok"], checked["items"][0]["errors"]


def test_fraction_matrix_uses_points_for_gap_and_percent_for_change():
    draft = compile_recipe("comparison_matrix", {"rows": [], "metric": {"label": "Rate",
                           "value_scale": "fraction"}, "prepared_data": {"rows": [
                               {"label": "North", "current": .8004, "previous": .8}]}})["draft"]
    out = runtime(draft)
    assert all(text in out["html"] for text in ("80,04%", "80,00%", "0,04 п. п.", "0,05%"))
    assert out["raw"][1] == ["North", .8004, .8]


def test_card_and_trend_tooltips_identify_the_measure_and_only_observed_periods():
    def chart(**fields):
        return compile_recipe("kpi_sparkline", {
            "template": "kpi-value-sparkline", "metric": {"label": "Заявки <A>"},
            "prepared_data": {"value": 128, "points": [{"date": "2025-06-15", "value": 79}], **fields},
        })["draft"]

    draft = chart(current_period="09.06–15.06")
    summary = runtime(draft, focus="kpi-value")["tip"]
    point = runtime(draft, focus="sparkline-point-0")["tip"]
    for tip in (summary, point):
        assert tip.count("Заявки &lt;A&gt;") == 1 and "<A>" not in tip
    assert "09.06–15.06" in summary and "128" in summary
    assert "2025-06-15" in point and "79" in point and "09.06–15.06" not in point
    undated = runtime(chart(), focus="kpi-value")["tip"]
    assert "Значение" in undated and "Период" not in undated and "2025-06-15" not in undated


def test_units_keep_price_digits_and_round_only_the_volume_label():
    price = card({"number_kind": "unit_price", "unit": "€/kg"}, 107.29, 105.05)
    assert "107,29" in price["html"] and "105,05" in price["tip"]
    volume = card({"number_kind": "volume", "unit": "t"}, 1247.26, 205.18)
    assert "1 247" in volume["html"] and "1 247," not in volume["html"]
    assert "1 247,26" in volume["tip"] and "205,18" in volume["tip"]
    assert "1247.26" in str(volume["raw"])
    assert "1 247,26" in card({"number_kind": "volume", "precision": 2}, 1247.26, 160.04)["html"]
    assert "0,008" in card({"number_kind": "volume"}, 0.008, 0)["html"]
    count = card({"number_kind": "count"}, 1234, 1199)
    assert re.search(r">1 234<", count["html"])
    assert "01.05–07.05" in count["html"]


def test_explicit_thousands_are_display_units_and_raw_counts_keep_their_scale():
    for unit, kind in (("тыс. шт.", "count"), ("тыс. т", "volume"), ("тыс. ₽", None)):
        metric = {"unit": unit, **({"number_kind": kind} if kind else {})}
        scaled = card(metric, 154.26, 140.83)
        assert "154,3" in scaled["html"] and "140,8" in scaled["tip"]
        assert "154.26" in str(scaled["raw"])
        assert "154,26" in card({**metric, "precision": 2}, 154.26, 140.83)["html"]
        assert "154,3" not in card(metric, 154.26, 140.83, labels={"precision": 0})["html"]
    assert "154,26" in card({"unit": "тыс. ₽", "number_kind": "unit_price"}, 154.26, 140.83)["html"]
    paired = card({"unit": "тыс. заказов"}, 10.24, 10.22)
    assert all(v in paired["html"] for v in ("10,24", "10,22"))
    counts = card({"number_kind": "count", "unit": "шт."}, 10240, 10220)
    assert "10 240" in counts["html"] and "10 220" in counts["html"]


@pytest.mark.parametrize("scale,now,prior,left,right,delta", [
    ("fraction", .8004, .80, "80,04%", "80,00%", "+0,04 п. п."),
    ("percent", 79.96, 80, "79,96%", "80,00%", "-0,04 п. п."),
    ("percent", 80.1, 80, "80,1%", "80,0%", "+0,1 п. п."),
    ("percent", 80.83, 80.41, "80,8%", "80,4%", "+0,4 п. п."),
    ("percent", 81.24, 80, "81,2%", "80,0%", "+1,2 п. п."),
    ("fraction", 0.00003, 0, "0,003%", "0,000%", "+0,003 п. п."),
])
def test_share_change_uses_the_displayed_scale(scale, now, prior, left, right, delta):
    out = card({"value_scale": scale, "delta_kind": "percentage_points"}, now, prior)
    for surface in ("html", "tip"):
        assert all(part in out[surface] for part in (left, right, delta)), out[surface]


@pytest.mark.parametrize("family,template,data,focus", [
    ("category_chart", "horizontal-bar", {"rows": [{"label": "A", "value": .8123}]}, "datum-0"),
    ("period_series", "line-chart", {"rows": [{"date": "2026-05-04", "value": .8123}]}, "combo-bucket-0"),
    ("heatmap", "matrix-heatmap", {"row_labels": ["A"], "column_labels": ["May"], "values": [[.8123]]},
     "heat-0-0"),
])
def test_fraction_is_scaled_once_and_export_is_unchanged(family, template, data, focus):
    draft = compile_recipe(family, {"template": template, "metric": {"label": "Rate", "value_scale": "fraction"},
                                    "prepared_data": data})["draft"]
    out = runtime(draft, focus=focus, width=560)
    assert "81,2%" in out["html"] and "81,2%" in out["tip"]
    assert "0.8123" in str(out["raw"]) and "81.23" not in str(out["raw"])


def test_wizard_native_format_and_explicit_overrides():
    def wizard(metric, **options):
        return compile_recipe("categorical_bar", {
            "category": {"field_guid": "region"}, "dataset_id": "demo",
            "metric": {"field_guid": "value", "label": "Value", **metric}, **options,
        })["draft"]["wizard"]["formats"]["value"]

    assert wizard({"number_kind": "unit_price"})["precision"] == 2
    assert wizard({"aggregation": "count"})["precision"] == 0
    assert wizard({"value_scale": "fraction"}) == {"format": "percent", "precision": 1}
    assert wizard({"value_scale": "percent"}) == {"postfix": "%", "precision": 1}
    assert wizard({"number_kind": "volume"}, native={"formats": {"value": {"precision": 3}}}) == {"precision": 3}


def test_period_legend_focus_restore_and_filter_change_do_not_reassign_data():
    def build(names, **presentation):
        series = [{"name": name, "type": "line", "values": [i * 10 + 1, i * 10 + 2],
                   "comparisonValues": [i * 10 + 3, i * 10 + 4]} for i, name in enumerate(names)]
        return compile_recipe("period_series", {
            "template": "multiline-chart", "metric": {"label": "Sales"},
            "prepared_data": {"categories": ["2026-03-01", "2026-03-02"], "series": series},
        }, presentation)["draft"]

    draft = build(["Red", "Blue", "Teal", "Gold"])
    initial = runtime(draft, focus="combo-bucket-0", width=710)
    assert 'data-id="legend-1"' in initial["html"]
    selected = runtime(draft, focus="combo-bucket-0", width=710,
                       clicks=["legend-1"], state={"otherControl": "keep"})
    assert "Blue" in selected["tip"] and "11" in selected["tip"] and "13" in selected["tip"]
    assert "Red" not in selected["tip"] and "Gold" not in selected["tip"]
    assert all(name in selected["html"] for name in ("Blue", "Red", "Teal", "Gold"))
    assert selected["html"].count("<polyline") < initial["html"].count("<polyline")
    assert selected["raw"] == initial["raw"] and selected["state"]["otherControl"] == "keep"
    restored = runtime(draft, focus="combo-bucket-0", width=710, clicks=["legend-1"], state=selected["state"])
    assert (restored["html"], restored["tip"]) == (initial["html"], initial["tip"])
    filtered = runtime(build(["Red", "Teal"]), focus="combo-bucket-0", state=selected["state"])
    assert "Red" in filtered["tip"] and "Teal" in filtered["tip"]
    hidden = runtime(build(["Red", "Blue"], legend={"mode": "hidden"}), focus="combo-bucket-0")
    assert 'data-id="legend-' not in hidden["html"] and "Red" in hidden["tip"]


def test_targets_share_only_a_caption_and_keep_exact_values_on_hover_and_export():
    def build(levels, **style):
        return compile_recipe("period_series", {
            "metric": {}, "date": {}, "comparison": {},
            "prepared_data": {
                "categories": ["East", "North", "South"],
                "series": [{"name": "Count", "type": "bar", "values": [60, 71, 68]}] + [
                    {"name": name, "type": "line", "values": values, "role": "target",
                     "format": "percent", "unit": "%"} for name, values in levels.items()
                ],
            },
        }, {"labels": {"percent_precision": 1}, **style})["draft"]

    levels = {"Goal": [61.73] * 3, "Plan": [61.71] * 3}
    chart = build(levels)
    result = runtime(chart, focus="combo-bucket-2")
    assert result["html"].count("61,7%") == 1
    assert all(s in result["tip"] for s in ("South", "61,73%", "61,71%"))
    assert "Период South" not in result["tip"] and "День South" not in result["tip"]
    hidden = runtime(build(levels, labels={"visible": False, "percent_precision": 1}),
                     focus="combo-bucket-1")
    assert "61,7%" not in hidden["html"] and "61,73%" in hidden["tip"]
    assert all(n in str(result["raw"]) for n in ("61.73", "61.71"))
    focused = runtime(chart, focus="combo-bucket-2", clicks=["legend-2"])
    assert "61,71%" in focused["tip"] and "61,73%" not in focused["tip"]
    assert focused["html"].count("61,7%") == 1 and "font-weight=\"600\"" not in focused["html"]
    assert focused["raw"] == result["raw"]
    fixed = runtime(build({"Goal": [40] * 3}, legend={"mode": "hidden"}), width=720)
    assert fixed["html"].count(">40,0%</text>") == 1
    for changing in ([61.71, 61.73, 61.72], [61.71, None, 61.71]):
        varied = runtime(build({"Goal": changing}), width=720)
        assert "Goal 61,7%" not in varied["html"]
        assert varied["model"]["series"][1]["values"] == changing


def test_complete_and_partial_weeks_show_both_bounds_without_fabricating_days():
    def view(data, date=None):
        return runtime(compile_recipe("period_series", {
            "template": "line-chart", "metric": {"label": "Cases", "additive": True},
            "date": date or {"granularity": "week"}, "prepared_data": data,
        })["draft"], focus="combo-bucket-0")

    source = {"categories": ["2025-12-29"], "comparisonCategories": ["2025-12-22"],
              "series": [{"name": "Cases", "type": "line", "values": [9], "comparisonValues": [4]}]}
    tip = view(source)["tip"]
    assert "29.12.25–04.01.26" in tip and "22.12.25–28.12.25" in tip
    partial = view({**source, "currentRanges": ["2025-12-29 — 2025-12-31"],
                    "comparisonRanges": ["2025-12-22 — 2025-12-24"]})
    assert "29.12.25–31.12.25" in partial["tip"] and "22.12.25–24.12.25" in partial["tip"]
    assert "04.01.26" not in partial["tip"]
    one = view({"rows": [{"date": "2025-12-29", "value": 4}]},
               {"step_parameter": "step", "default_step": "week", "aggregation": "sum"})
    assert "29.12.25" in one["tip"] and "04.01.26" not in one["tip"]


def test_heatmap_calendar_and_color_key_use_the_same_metric_as_cells():
    draft = compile_recipe("heatmap", {"template": "matrix-heatmap", "metric": {"label": "Share",
                           "value_scale": "fraction"}, "prepared_data": {"grain": "week",
                           "row_labels": ["A", "B"], "column_labels": ["2026-04-06"], "values": [[0], [.65]]}})["draft"]
    result = runtime(draft, focus="heat-1-0")
    assert "06.04" in result["tip"] and "12.04" in result["tip"]
    assert "06.04" in result["html"] and "12.04" in result["html"]
    assert "linear-gradient(" in result["html"] and "100,0%" in result["html"]
    assert "65,0%" in result["tip"] and "0,0%" in result["html"]


def test_quarter_and_year_are_real_groupings_and_export_observed_dates():
    steps = ["auto", "day", "week", "month", "quarter", "year"]
    control = compile_recipe("selector", {
        "template": "time-step-selector", "consumers": ["period_series"],
        "parameter": {"default": "quarter"},
        "options": [{"value": s, "title": s.title()} for s in steps],
    })["draft"]
    days = ["2025-12-31", "2026-01-02", "2026-03-30", "2026-04-01"]
    rows = [{"date": date, "value": 2**i} for i, date in enumerate(days)]
    chart = compile_recipe("period_series", {
        "template": "line-chart", "date": {"aggregation": "sum", "default_step": "quarter"},
        "metric": {"label": "Orders", "additive": True}, "prepared_data": {"rows": rows},
    })["draft"]
    assert validate_drafts([control, chart])["ok"]
    assert [o["value"] for o in runtime(control)["native"]["controls"][0]["content"]] == steps
    quarterly = runtime(chart, focus="combo-bucket-1")
    assert quarterly["model"]["categories"] == ["2025-10-01", "2026-01-01", "2026-04-01"]
    assert quarterly["model"]["series"][0]["values"] == [1, 6, 8]
    assert "02.01.26–30.03.26" in quarterly["tip"]
    assert "2026-03-30" in quarterly["raw"][2][0] and quarterly["raw"][2][2] == 6
    annual = runtime(chart, params={"time_step": ["year"]})
    assert annual["model"]["series"][0]["values"] == [1, 14]
    assert "2026-01-02" in annual["raw"][2][0] and "2026-04-01" in annual["raw"][2][0]
    assert runtime(chart, params={"time_step": ["quarter"]})["raw"] == quarterly["raw"]


def test_as_of_and_trend_use_the_same_local_day_across_midnight():
    days = ["2025-12-31", "2025-12-31T21:00:00Z", "2026-01-02"]
    rows = [{"date": day, "value": 2**i} for i, day in enumerate(days)]
    common = {"date": {"time_zone": "Asia/Tokyo"}, "metric": {"label": "Orders", "additive": True},
              "prepared_data": {"rows": rows}}
    kpi = compile_recipe("kpi_sparkline", {**common, "template": "kpi-day"})["draft"]
    for day in ("2026-01-01", "2025-12-31T15:00:00Z", "2026-01-01T00:00:00+09:00"):
        out = runtime(kpi, params={"as_of": [day]})["model"]
        assert (out["value"], out["previous"]) == (2, 1)
        assert "01.01.2026" in out["current_period"]
    trend = compile_recipe("period_series", {
        **common, "date": {**common["date"], "aggregation": "sum"}, "template": "line-chart",
    })["draft"]
    out = runtime(trend, params={"time_step": ["year"]})
    assert out["model"]["series"][0]["values"] == [1, 6]
    assert out["raw"][2][0] == "2026-01-01 — 2026-01-02"


def test_each_quarter_contains_only_its_three_prior_year_months():
    def months(year):
        return [f"{year}-{m:02}-01" for m in range(1, 13)]

    prior = [1, 10, 100, 3, 30, 300, 4, 40, 400, 7, 70, 700]
    chart = compile_recipe("period_series", {
        "template": "line-chart", "date": {"aggregation": "sum", "default_step": "quarter",
                                          "source_grain": "month"},
        "metric": {"label": "Orders", "additive": True},
        "prepared_data": {"categories": months(2024), "comparisonCategories": months(2023),
                          "series": [{"type": "line", "name": "Orders", "values": list(range(1, 13)),
                                      "comparisonValues": prior}]},
    })["draft"]
    out = runtime(chart, focus="combo-bucket-2")
    assert out["model"]["series"][0]["values"] == [6, 15, 24, 33]
    assert out["model"]["series"][0]["comparisonValues"] == [111, 333, 444, 777]
    assert out["raw"][2][-2:] == ["2023-04-01 — 2023-06-30", 333]
    assert "01.07.24–30.09.24" in out["tip"] and "01.07.23–30.09.23" in out["tip"]
    monthly = runtime(chart, params={"time_step": ["month"]})
    assert monthly["model"]["series"][0]["comparisonValues"] == prior
    assert monthly["raw"][2][0] == "2024-02-01 — 2024-02-29"
    assert monthly["raw"][2][3] == "2023-02-01 — 2023-02-28"
    annual = runtime(chart, params={"time_step": ["year"]}, focus="combo-bucket-0")
    assert annual["raw"][1][0] == "2024-01-01 — 2024-12-31"
    assert annual["raw"][1][3:] == ["2023-01-01 — 2023-12-31", sum(prior)]
    assert "31.12.24" in annual["tip"] and "31.12.23" in annual["tip"]


def grouped_periods(grain="month", dates=("2024-01-01", "2024-02-01"), *, step="auto", **ranges):
    return compile_recipe("period_series", {
        "template": "line-chart", "metric": {"label": "Count", "additive": True},
        "date": {"aggregation": "sum", "default_step": step, **({"source_grain": grain} if grain else {})},
        "prepared_data": {"rows": [{"date": d, "value": i + 1} for i, d in enumerate(dates)], **ranges},
    })["draft"]


def test_declared_months_keep_partial_endpoints_and_real_dates_stay_observations():
    days = grouped_periods(None, step="quarter")
    assert runtime(days)["raw"][1][0] == "2024-01-01 — 2024-02-01"
    assert any(item["code"] == "source_grain_unconfirmed" for item in validate_drafts([days])["items"][0]["warnings"])
    clipped = grouped_periods(step="quarter", currentRanges=["2024-01-15 — 2024-01-31",
                                                           "2024-02-01 — 2024-02-16"])
    assert runtime(clipped)["raw"][1] == ["2024-01-15 — 2024-02-16", "Count", 3]
    partial = grouped_periods(step="quarter", currentRanges=["2024-01-20 — 2024-01-31", None])
    assert runtime(partial)["raw"][1][0] == "2024-01-20 — 2024-02-29"
    assert runtime(grouped_periods(step="quarter"))["raw"][1][0] == "2024-01-01 — 2024-02-29"
    assert not any(item["code"] == "source_grain_unconfirmed"
                   for item in validate_drafts([partial])["items"][0]["warnings"])


@pytest.mark.parametrize(("grain", "start", "end"), [
    ("week", "2025-12-29", "2026-01-04"), ("month", "2024-02-01", "2024-02-29"),
    ("quarter", "2024-10-01", "2024-12-31"), ("year", "2024-01-01", "2024-12-31"),
])
def test_auto_does_not_explode_a_single_aggregate_into_days(grain, start, end):
    out = runtime(grouped_periods(grain, [start]))
    assert out["model"]["grain"] == grain
    assert out["raw"][1][0] == f"{start} — {end}"


def test_step_selector_must_not_disaggregate_months():
    def control(steps):
        return compile_recipe("selector", {
            "template": "time-step-selector", "consumers": ["period_series"], "parameter": {"default": "month"},
            "options": [{"value": s, "title": s.title()} for s in steps],
        })["draft"]

    chart = grouped_periods(step="month")
    assert validate_drafts([control(["month", "quarter", "year"]), chart])["ok"]
    invalid = validate_drafts([control(["auto", "day", "week", "month"]), chart])
    assert not invalid["ok"] and invalid["provider_writes"] == 0
    assert invalid["items"][0]["errors"][0]["code"] == "selector_source_grain_mismatch"
    with pytest.raises(ValueError, match="source_grain"):
        grouped_periods(step="week")
    with pytest.raises(ValueError, match="source_grain"):
        grouped_periods("week", ["2025-12-29"], step="year")
    with pytest.raises(subprocess.CalledProcessError):
        runtime(chart, params={"time_step": ["day"]})
    with pytest.raises((ValueError, subprocess.CalledProcessError)):
        runtime(grouped_periods(dates=["2024-01-09"], step="year"))


def test_explicit_partial_calendar_bounds_survive_row_conversion_and_export():
    data = {"rows": [{"date": "2026-01-05", "value": 3, "previous": 4}],
            "currentRanges": ["2026-01-07 — 2026-01-09"], "comparisonRanges": ["2025-12-31 — 2026-01-02"]}
    chart = compile_recipe("period_series", {"template": "line-chart", "date": {"granularity": "week"},
                           "metric": {"label": "Cases"}, "prepared_data": data})["draft"]
    result = runtime(chart, focus="combo-bucket-0")
    assert "07.01.26–09.01.26" in result["tip"] and "31.12.25–02.01.26" in result["tip"]
    assert "11.01.26" not in result["tip"] and "2026-01-09" in result["raw"][1][0]
    assert "2026-01-02" in result["raw"][1][3]


def test_weekly_heading_uses_full_or_clipped_range_and_one_known_day():
    data = {"weeks": [{"date_from": "2025-12-29"},
                      {"date_from": "2026-01-05", "observed_from": "2026-01-07", "observed_to": "2026-01-09"},
                      {"date_from": "2026-01-12", "date_to": "2026-01-12"}],
            "rows": [{"label": "A", "values": [3, 4, 5]}]}
    chart = compile_recipe("weekly_totals_table", {"template": "weekly-totals", "group": {}, "date": {},
                           "metric": {"label": "Cases"}, "prepared_data": data})["draft"]
    result = runtime(chart, focus="weekly-head-0")
    assert "29.12.25–04.01.26" in result["html"] and "2026-01-04" in result["tip"]
    assert "07.01–09.01" in result["html"] and "2026-01-09" in result["raw"][0][2]
    assert "18.01" not in result["html"] and "2026-01-18" not in str(result["raw"])


def test_axis_owns_the_scale_for_each_mark_and_keeps_raw_values_on_hover():
    def render(series, stacked=False, **style):
        chart = compile_recipe("period_series", {
            "metric": {}, "date": {}, "comparison": {},
            "prepared_data": {"categories": ["A", "B", "C"], "stacked": stacked, "series": series},
        }, style)["draft"]
        return runtime(chart, width=640, focus="combo-bucket-0")

    line = {"name": "Units", "type": "line", "values": [317000, 309000, 367000]}
    result = render([line])
    assert "тыс." in result["html"] and ">317</text>" in result["html"]
    assert "317 000" in result["tip"] and "317000" in str(result["raw"])
    hidden = render([line], axes_gridlines={"y_labels": False})
    assert "тыс." not in hidden["html"] and "317 000" in hidden["html"]
    pair = [{"name": name, "type": "bar", "values": [n, n, n]}
            for name, n in (("A", 4100000), ("B", 3900000))]
    html = render(pair)["html"]
    assert "млн" in html and ">4,1</text>" in html and ">3,9</text>" in html
    stacked = render(pair, stacked=True)
    marks = re.findall(r'<text[^>]*font-weight="600"[^>]*>([^<]+)</text>', stacked["html"])
    assert marks.count("8") == 3 and not any("млн" in mark for mark in marks)
    exact = render([line], labels={"abbreviation": "none"})
    assert "317 000" in exact["html"] and "тыс." not in exact["html"]
    assert "4 100 000" in stacked["tip"] and "3 900 000" in stacked["tip"]
    mixed = render([line, {**line, "name": "Cost", "axis": "right", "unit": "USD"}])
    assert ">317</text>" in mixed["html"] and "317 000 USD" in mixed["tip"]
    assert "тыс. USD" not in mixed["html"]


def test_table_height_recommendation_counts_columns_and_bounded_visible_rows():
    def table(columns, rows, **style):
        return compile_recipe("native_detail_table", {
            "dataset_id": "synthetic", "object_name": "Rows", "row_count": rows,
            "columns": [{"field_guid": f"field-{i}"} for i in range(columns)],
        }, style)["draft"]

    wide = table(16, 6)
    assert wide["placement"]["suggested_height"] >= 12
    assert wide["placement"]["suggested_height"] > table(2, 2)["placement"]["suggested_height"]
    assert table(16, 20000)["placement"]["suggested_height"] == table(16, 200)["placement"]["suggested_height"]
    manual = table(16, 6, geometry={"height": 5})
    assert manual["visual_contract"]["geometry"]["height"] == 5
    assert manual["placement"]["suggested_height"] >= 12
    with pytest.raises(ValueError, match="page_size"):
        table(16, 6, table={"page_size": "5"})


def test_hints_preserve_sentence_breaks_and_units_on_widget_and_table():
    note = "Делим на 2. Округляем до 0,1.\n\nСумма в тыс. руб."
    expected = note.replace("0,1.", "0,1")
    draft = compile_recipe("editor_table", {
        "object_name": "Totals", "template": "detail-table",
        "columns": [{"key": "a", "label": "Amount", "kind": "number", "hint": note}],
        "prepared_data": {"rows": [{"a": 200}]},
    }, {"hint": {"text": note}})["draft"]
    assert draft["placement"]["hint"]["text"] == expected
    assert runtime(draft)["native"]["head"][0]["hint"] == expected

    series = compile_recipe("period_series", {
        "metric": {"label": "Amount"}, "date": {}, "comparison": {},
        "prepared_data": {"categories": ["A", "B"], "subtitle": note,
                          "series": [{"name": "Sales", "type": "line", "values": [5, 8]}]},
    }, {"visible_title": {"visible": True, "owner": "body"}, "hint": {"enabled": True, "owner": "body"}})["draft"]
    result = runtime(series, focus="chart-hint")
    assert 'data-id="chart-hint"' in result["html"] and expected in result["tip"]
