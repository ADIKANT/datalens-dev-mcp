"""Measure the labels that survive compilation at real widget widths."""
import re
import xml.etree.ElementTree as ET

import pytest
from test_editor_templates import runtime

from datalens_dev_mcp.authoring.recipes import compile_recipe


def periods(series, **data):
    return compile_recipe("period_series", {
        "metric": {"label": "Units"}, "date": {}, "comparison": {},
        "prepared_data": {"categories": ["A", "B", "C"], "series": series, **data},
    })["draft"]


def svg_of(result):
    return ET.fromstring(re.search(r"<svg\b.*?</svg>", result["html"], re.DOTALL).group())


def test_close_across_dates_does_not_destroy_scale_or_column_alignment():
    n = 14
    bars = [{"name": name, "type": "bar", "color": color, "values": [base + i * 29 for i in range(n)]}
            for name, base, color in [("Paid", 4123456, "#135580"), ("Sent", 3901234, "#006644")]]
    data = periods(bars, categories=[str(i + 1) for i in range(n)])
    for width in [1510, 913]:
        out = runtime(data, width=width, height=250, focus="combo-bucket-0")
        svg = svg_of(out)
        marks = [r for r in svg.iter("rect") if r.get("fill") in {b["color"] for b in bars}]
        labels = [t for t in svg.iter("text") if t.get("font-weight") == "600"]
        assert "млн" in out["html"] and len(marks) == len(labels) == 2 * n
        for rect, text in zip(marks, labels, strict=True):
            assert text.text == ("4,1" if rect.get("fill") == bars[0]["color"] else "3,9")
            assert float(text.get("x")) == pytest.approx(float(rect.get("x")) + float(rect.get("width")) / 2, abs=.15)
            assert float(text.get("y")) < float(rect.get("y"))
        assert "4 123 456" in out["tip"] and out["raw"][1][2] == 4123456


def test_mixed_series_keep_pairs_or_sample_whole_categories():
    n = 10
    series = [{"name": "S" + str(i), "type": "line",
               "values": [208000000 + i * 100 + j * 1000000 for j in range(n)]} for i in range(5)]
    series.extend({"name": str(m), "type": "bar", "values": [m * 1000000 + 718 + i * 125 for i in range(n)]}
                  for m in (233, 223))
    draft = periods(series, categories=[str(i) for i in range(n)])
    for width in (820, 452, 820):
        output = runtime(draft, width=width, height=304, focus="combo-bucket-9")
        text = [t.text for t in svg_of(output).iter("text") if t.get("font-weight") == "600"]
        assert text.count("233") == text.count("223") >= (10 if width == 820 else 2)
        assert all("млн" not in t and len(t) <= 6 for t in text)
        assert "223 001 843" in output["tip"]


def test_conditional_target_outranks_automatic_column_style():
    source = {"categories": ["A", "B"], "series": [
        {"name": "Actual", "type": "bar", "role": "actual", "values": [13, 8]},
        {"name": "Plan", "type": "line", "role": "target", "values": [10, 10]}]}
    draft = compile_recipe("period_series", {
        "metric": {}, "template": "vertical-bar-time-bucket", "prepared_data": source,
    })["draft"]
    out = runtime(draft, width=550, focus="combo-bucket-1")
    assert list(svg_of(out).iter("polyline"))
    assert "Plan" in out["tip"] and [r[2] for r in out["raw"][1:]] == [13, 8, 10, 10]


def test_single_period_comparison_uses_categories_and_changes_metric():
    for name in ["Returns", "Enquiries"]:
        series = [{"name": name, "type": "bar", "values": [125]},
                  {"name": "Year ago", "type": "bar", "values": [110]}]
        out = runtime(periods(series, categories=["2026-01-01"], periodLabels=["2026", "2025"],
                              metricLabel=name), width=290, focus="combo-bucket-1")
        svg = svg_of(out)
        assert {"2026", "2025"} <= {list(tag.itertext())[-1] for tag in svg.iter("text")}
        assert name in out["html"] and "legend-0" not in out["html"] and "01.01.26" not in out["html"]
        assert "2025" in out["tip"] and "110" in out["tip"]
    # A pair of unrelated series must keep the legend.
    assert "legend-0" in runtime(periods(series, categories=["2026-01-01"]))["html"]


def test_normalized_parts_compare_counts_not_percentage_rates():
    rows = [{"name": name, "type": "bar", "unit": "%", "values": values, "counts": amounts}
            for name, values, amounts in [
                ("Late", [20, 20, 30], [100, 125, 60]), ("Early", [80, 80, 70], [400, 500, 140])]]
    draft = periods(rows, normalized=True, stacked=True, countLabel="Orders")
    out = runtime(draft, focus="combo-bucket-1")
    assert "125" in out["tip"] and "20%" in out["tip"] and "+25%" in out["tip"] and "500" in out["tip"]
    assert [row[2] for row in out["raw"][1:]] == [100, 125, 60, 400, 500, 140]
    assert "−52%" in runtime(draft, focus="combo-bucket-2")["tip"]
    rows[0]["counts"] = [0, None, 62]
    out = runtime(periods(rows, normalized=True, stacked=True), focus="combo-bucket-1")
    assert "Infinity" not in out["tip"] and "NaN" not in out["tip"]


def test_share_header_and_data_share_the_same_grid_on_resize():
    draft = compile_recipe("part_to_whole", {
        "template": "share-bars", "metric": {"label": "Orders"},
        "prepared_data": {"rows": [{"label": "East", "value": 10, "total": 40},
                                   {"label": "West", "value": 30, "total": 40}]}
    })["draft"]
    for width in (294, 603):
        out = runtime(draft, width=width, focus="datum-0")
        columns = re.findall("grid-template-columns:([^;]+);", out["html"])
        assert len(columns) == 3 and len(set(columns)) == 1
        assert re.search(r'<span></span><span[^>]+text-align:right[^>]*>Доля, %</span>'
                         r'<span[^>]+text-align:right[^>]*>Orders</span>', out["html"])
        assert "25,0%" in out["html"] and "75,0%" in out["html"]


def test_short_card_preserves_the_measurement_and_the_explanation_on_hover():
    draft = compile_recipe("kpi_sparkline", {
        "template": "kpi-value-only", "metric": {"label": "Closed", "value_scale": "percent",
                                                 "precision": 1},
        "prepared_data": {"value": 84.012345, "current_period": "January"}
    }, {"visible_title": {"owner": "body"}, "hint": {"owner": "body", "enabled": True,
                                                       "text": "Measured. Includes all orders."}})["draft"]
    out = runtime(draft, width=124, height=88, focus="kpi-value")
    assert "84,0%" in out["html"] and "84,01%" in out["tip"] and "January" in out["tip"]
    assert "Measured. Includes all orders" in out["tip"] and "orders." not in out["tip"]
    assert "84.012345" in str(out["raw"])


def test_switching_from_one_year_to_months_restores_the_comparison_legend():
    def compare(grain, dates):
        series = [{"name": name, "type": "bar", "values": values[:len(dates)]}
                  for name, values in [("Bookings", [125, 32]), ("Last year", [110, 23])]]
        return compile_recipe("period_series", {
            "metric": {"label": "Orders"}, "date": {},
            "comparison": {"method": "year_over_year_columns"},
            "prepared_data": {"categories": dates, "series": series, "grain": grain},
        })["draft"]

    draft = compare("year", ["2026-01-01"])
    assert draft["placement"]["title"]["owner"] == "body"
    annual = runtime(draft, width=326)
    assert "Bookings к прошлому году" in annual["html"] and "legend-0" not in annual["html"]
    assert annual["raw"][1:] == [["2026", "Bookings", 125], ["2025", "Bookings", 110]]
    for dates in [["2026-01-01"], ["2026-01-01", "2026-02-01"]]:
        month = runtime(compare("month", dates))
        assert "legend-0" in month["html"] and "Last year" in month["html"]
        assert len(month["raw"]) == 1 + 2 * len(dates)


def test_return_from_final_page_uses_first_row_and_discards_old_filter_state():
    records = [{"label": f"Item-{i:04}", "values": [i, -i]} for i in range(1080)]
    draft = compile_recipe("diverging_bars", {
        "object_name": "Changes", "prepared_data": {
            "rows": records, "columns": [{"label": "West"}, {"label": "East"}]}})["draft"]
    first = runtime(draft, width=456)
    last = runtime(draft, width=456, clicks=["page-last"])
    assert "1057–1080" in last["html"] and "Item-1056" in last["html"]
    assert "Item-0000" not in last["html"] and "Item-1079" in last["html"]
    assert last["html"].index("page-first") < last["html"].index("Item-1056")
    assert runtime(draft, width=456, clicks=["page-first"], state=last["state"])["html"] == first["html"]
    changed = runtime(draft, width=456, params={"region": ["East"]}, state=last["state"])
    assert changed["html"] == first["html"] and changed["raw"] == last["raw"]


def test_expand_sort_restore_with_opposite_measure_directions_and_neutral_value():
    cols = [{"label": "Area"}, {"label": "Site"},
            {"label": "Output", "signed": True, "direction": "higher_is_better"},
            {"label": "Cost", "signed": True, "direction": "lower_is_better"},
            {"label": "Change", "signed": True}]
    rows = [{"values": ["East", "Area 1", 1.5, 4, 11],
             "text": ["East", "Area 1", "+1,5%", "4%", "11%"]},
            {"values": ["West", "Area 2", 2, 0, -5]}]
    draft = compile_recipe("interactive_table", {
        "object_name": "Sites", "column_count": 13,
        "prepared_data": {"dimensions": 2, "columns": cols, "rows": rows}})["draft"]
    assert draft["placement"]["suggested_height"] >= 12
    default = runtime(draft)
    detail = runtime(draft, clicks=["row-0"])
    html = detail["html"]
    assert "<colgroup" not in html and html.count("<th ") == len(cols)
    assert "East / Area 1" in html and "Output</span> <b" in html
    assert "column-gap:" in html and "++" not in html
    for value, color in [("+1,5%", "#06A662"), ("+4%", "#F12C43"), ("+11%", "--g-color-text-primary")]:
        matches = re.findall(r'<b style="([^"]+)">' + re.escape(value) + "</b>", html)
        assert len(matches) == 2 and all(color in style for style in matches)
    sorted_view = runtime(draft, clicks=["sort-2"], state=detail["state"])
    assert sorted_view["html"].index("West") < sorted_view["html"].index("East")
    assert runtime(draft, clicks=["reset-view"], state=sorted_view["state"])["html"] == default["html"]
    assert detail["raw"][1] == rows[0]["values"]


def test_geographic_axes_keep_sign_and_missing_locations_are_reported():
    draft = compile_recipe("geo_bubbles", {"object_name": "Sites", "prepared_data": {
        "dimension": "Site", "metric": "Quality", "sizeLabel": "Orders", "thresholds": [50, 75],
        "rows": [{"label": "Point A", "lat": -56, "lon": -45, "size": 100, "value": 90},
                 {"label": "Point B", "lat": None, "lon": None, "size": 10, "value": 45}]}})["draft"]
    out = runtime(draft, width=740, height=348, focus="datum-0")
    assert "Широта в градусах, на север" in out["html"] and "Долгота в градусах, на восток" in out["html"]
    assert "Без отметки на графике 1" in out["html"] and out["html"].count("<circle ") == 1
    assert "Point A" in out["tip"] and "−56,00°" in out["tip"] and "90%" in out["tip"]
    assert out["raw"][2] == ["Point B", 45, 10, None, None]


def test_matrix_tip_uses_full_interval_label_and_signed_units():
    draft = compile_recipe("heatmap", {"object_name": "Scores", "metric": {"label": "Score"},
                                       "template": "matrix-heatmap", "prepared_data": {
        "row_labels": ["East"], "column_labels": ["2026-10-01"], "column_ranges": ["01.10–15.10.2026"],
        "values": [[-3.9]], "signed": True, "unit": "п. п.", "metricLabel": "To target",
        "precision": 1, "direction": "higher_is_better"}})["draft"]
    view = runtime(draft, focus="heat-0-0")
    assert all(t in view["tip"] for t in ["East", "01.10–15.10.2026", "To target", "−3,9 п. п.", "<strong>"])
    assert view["raw"][1] == ["East", -3.9]


@pytest.mark.parametrize("family,data,message", [
    ("diverging_bars", {"columns": [{"label": "Amount"}], "rows": [{"label": "A", "values": [1, 2]}]},
     "one value per column"),
    ("interactive_table", {"columns": [{"label": "Group"}, {"label": "Units", "direction": "guess"}],
                            "rows": []}, "directions"),
    ("geo_bubbles", {"thresholds": [80, 65], "rows": []}, "thresholds"),
])
def test_ambiguous_or_unaligned_data_cannot_reach_editor(family, data, message):
    with pytest.raises(ValueError, match=message):
        compile_recipe(family, {"object_name": "Units", "prepared_data": data})
