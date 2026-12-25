"""Execute the actual packaged Sources and Prepare with synthetic Dataset rows."""

import subprocess

import pytest
from test_editor_templates import runtime
from test_kpi_dataset_binding import bindings
from test_source_runtime_contracts import _run_sources

from datalens_dev_mcp.authoring.recipes import compile_recipe
from datalens_dev_mcp.authoring.validation import validate_drafts


def assert_source_quality(draft):
    result = validate_drafts([draft])
    assert result["ok"]
    warnings = result["items"][0]["warnings"]
    assert not [w for w in warnings if w["code"] in {"js_function_comment_missing", "widget_copy_separator"}]


def table(limit):
    return {"object_name": "Orders", "dataset_id": "db", "source_limit": limit,
            "fields": [{"guid": "a", "title": "Group"}, {"guid": "b", "title": "Units"}],
            "row_fields": {"group": "a", "units": "b"},
            "columns": [{"key": "group", "label": "Group"}, {"key": "units", "label": "Count", "kind": "number"}]}


@pytest.mark.parametrize("locale", ["ru", "en"])
def test_table_keeps_the_last_complete_row_and_never_exports_the_sentinel(locale):
    result = compile_recipe("editor_table", table(3), presentation={"locale": locale})
    draft = result["draft"]
    assert_source_quality(draft)
    assert _run_sources(draft["tabs"], {})["limit"] == 4
    rows = [{"Group": "A", "Units": 0}, {"Group": "B", "Units": None}, {"Group": "C", "Units": 2}]
    full = runtime(draft, records=rows)
    assert len(full["native"]["rows"]) == 3
    assert full["raw"] == [["Group", "Count"], ["A", 0], ["B", None], ["C", 2]]
    partial = runtime(draft, records=rows + [{"Group": "private-sentinel", "Units": 9}])
    native = partial["native"]
    assert len(native["head"]) == 1 and native["head"][0]["type"] == "text"
    assert len(native["rows"]) == 1 and not native["footer"] and "raw" not in partial
    assert ("отбор" if locale == "ru" else "filter") in native["rows"][0]["cells"][0]["value"]
    assert "private-sentinel" not in str(partial) and "Count" not in str(native)
    assert runtime(draft, records=rows)["raw"] == full["raw"]
    assert runtime(draft)["native"]["rows"] == []
    assert "source_row_limit_throw" not in {w["code"] for w in result["warnings"]}


@pytest.mark.parametrize("name", ["comparison_matrix", "weekly_totals_table", "kpi_sparkline"])
def test_incomplete_groups_never_become_full_totals_or_an_empty_period(name):
    spec = {**bindings(), "object_name": "Volume", "source_limit": 2}
    spec["metric"]["label"] = "Volume"
    if name == "comparison_matrix":
        spec["rows"] = [spec.pop("date")]
    elif name == "weekly_totals_table":
        spec["group"] = spec.pop("comparison")
        spec["metric"]["aggregation"] = "sum"
    else:
        spec["value_mode"] = "sum"
        spec["metric"]["additive"] = True
    result = compile_recipe(name, spec)
    draft = result["draft"]
    assert_source_quality(draft)
    plan, = result["summary"]["source_plan"]["queries"]
    assert plan["output_limit"] == 2 and plan["limit"] == _run_sources(draft["tabs"], {})["limit"] == 3
    rows = [{"date": f"2026-02-0{i}", "current": i, "previous": 1} for i in range(1, 4)]
    complete = runtime(draft, records=rows[:2])
    assert "raw" in complete and "role=\"status\"" not in complete["html"]
    if name == "kpi_sparkline":
        assert complete["model"]["value"] == 3
    partial = runtime(draft, records=rows)
    assert "Лимит строк" in partial["html"] and "Показана часть" not in partial["html"]
    assert "raw" not in partial and "Нет данных" not in partial["html"]
    assert "Нет данных" in runtime(draft)["html"]


def test_empty_editor_indicator_exports_only_headers_and_remains_empty(enterprise_26_10):
    spec = {**bindings(), "object_name": "Volume", "value_mode": "sum", "source_limit": 2}
    spec["metric"].update(label="Volume", additive=True)
    draft = compile_recipe("kpi_sparkline", spec)["draft"]
    zero = {"date": "2026-02-03", "current": 0, "previous": 5}
    populated = runtime(draft, records=[zero])
    assert populated["raw"][1] == ["2026-02-03", 0]
    empty = runtime(draft, records=[])
    assert "Нет данных" in empty["html"] and empty["raw"] == [populated["raw"][0]]
    assert empty["raw"] == [["Период", "Значение"]]
    assert "raw" not in runtime(draft, records=[zero] * 3)
    # Enterprise returns the tabular projection of the header, with zero rows.
    site = enterprise_26_10
    site.routes["getChartData"] = {"chartType": "editor", "results": [
        {"schema": [{"name": column} for column in empty["raw"][0]], "rows": []}]}
    result = site.invoke("chart_data", chart_id="empty", timing_only=True)
    assert result["ok"] and result["values_verified"] is False and result["visual_verified"] is False
    assert "Значение" not in str(result) and "rows" not in result


def test_matrix_with_a_full_provider_page_cannot_prove_coverage():
    spec = {**bindings(), "object_name": "Volume", "source_limit": 100000}
    spec["rows"] = [spec.pop("date")]
    result = compile_recipe("comparison_matrix", spec)
    draft = result["draft"]
    query, = result["summary"]["source_plan"]["queries"]
    assert query["coverage"] == "bounded_at_provider_cap"
    assert query["limit"] == _run_sources(draft["tabs"], {})["limit"] == 100000
    script = """const Editor={getLoadedData:()=>({source:[]}),generateHtml:s=>s,
    wrapFn:({fn,args})=>e=>fn(e,...args),setRawData:()=>{throw Error("partial export")}};
const require=()=>({getDatasetRows:()=>new Array(100000).fill({date:"hidden",current:1,previous:0})});
""" + draft["tabs"]["prepare.js"] + """
console.log(module.exports.render({width:400,height:220}));"""
    html = subprocess.check_output(["node"], input=script, text=True)
    assert "Лимит строк" in html and "hidden" not in html


def test_separately_aggregated_kpi_keeps_the_total_but_omits_a_partial_trend():
    spec = {**bindings(), "source_limit": 1, "value_mode": "aggregate",
            "fields": [{"guid": "date", "title": "date"},
                       {"guid": "current", "title": "current", "type": "MEASURE", "aggregation": "avg"}],
            "periods": {"current": {"param_name": "now", "default": ["2026-01-01", "2026-01-03"]}}}
    spec.pop("comparison")
    spec["metric"]["label"] = "Average"
    result = compile_recipe("kpi_sparkline", spec, presentation={"comparison": {"enabled": False}})
    assert_source_quality(result["draft"])
    assert [(q["role"], q["limit"]) for q in result["summary"]["source_plan"]["queries"]] == [
        ("trend", 2), ("current_total", 2)]
    js = """const Editor={getParams:()=>({now:['2026-01-01','2026-01-03']}),
    getLoadedData:()=>({source:[],current_total:[]}),generateHtml:s=>s,wrapFn:({fn,args})=>e=>fn(e,...args),
    setRawData:()=>{throw Error('partial export')}};
const require=()=>({getDatasetRows:({datasetName:n})=>n==='source'?
    [{date:'2026-01-01',current:8},{date:'2026-01-02',current:1}]:[{current:37}]});
""" + result["draft"]["tabs"]["prepare.js"] + """
console.log(module.exports.render({width:360,height:224}));"""
    html = subprocess.check_output(["node"], text=True, input=js)
    assert "37" in html and "Динамика скрыта" in html and "<svg" not in html
    failed = subprocess.run(["node"], input=js.replace("[{current:37}]", "[{current:37},{current:38}]"),
                            capture_output=True, text=True, check=False)
    assert failed.returncode and "requires one aggregate row" in failed.stderr


@pytest.mark.parametrize(("recipe", "template", "record"), [
    ("category_chart", "horizontal-bar", {"label": "A", "value": 2}),
    ("heatmap", "matrix-heatmap", {"row": "A", "column": "B", "value": 1}),
    ("period_series", "combo-time-series", {"date": "2026-02-01", "value": 2, "target": 3}),
    ("kpi_sparkline", "kpi-mtd", {"date": "2026-02-01", "value": 1}),
    ("source_status", "source-status", {"source": "A"}),
])
def test_row_transforms_keep_the_coverage_reason_before_mapping_or_aggregating(recipe, template, record):
    spec = {"template": template, "metric": {"label": "Volume", "additive": True},
            "dataset_id": "orders", "fields": [{"title": k, "guid": k} for k in record],
            "row_fields": {k: k for k in record}, "source_limit": 1}
    if recipe == "source_status":
        del spec["metric"]
        spec["object_name"] = "Health"
    draft = compile_recipe(recipe, spec)["draft"]
    partial = runtime(draft, records=[record, record])
    assert "Лимит строк" in partial["html"] and "raw" not in partial
    assert "Лимит строк" not in runtime(draft, records=[record])["html"]


def test_source_overflow_preserves_selector_choices_reset_and_independent_controls():
    draft = compile_recipe("selector_group", {
        "template": "selector-group", "object_name": "Filters", "consumers": ["period_series"],
        "controls": [
            {"type": "select", "name": "region", "label": "Region", "field": "id", "title_field": "label"},
            {"type": "select", "name": "type", "label": "Type", "options": ["A", "B"]},
            {"type": "range-datepicker", "name": "first", "param_to": "last", "label": "Period"},
        ],
        "dataset_id": "regions", "fields": [{"title": k, "guid": k} for k in ("id", "label")],
        "row_fields": {"id": "id", "label": "label"}, "source_limit": 2,
    }, presentation={"selector": {"reset": True}})["draft"]
    rows = [{"id": str(i), "label": f"Group {i}"} for i in range(3)]
    dynamic, fixed, dates, *buttons = runtime(draft, records=rows, params={"region": ["7"]})["native"]["controls"]
    assert "Неполный список" in dynamic["label"] and dynamic["searchable"]
    assert [v["value"] for v in dynamic["content"]] == ["7", "0", "1"]
    assert dynamic["content"][1]["title"] == "Group 0"
    assert fixed["label"] == "Type" and len(fixed["content"]) == 2 and dates["paramTo"] == "last"
    assert any(b["onClick"]["action"] == "setInitialParams" for b in buttons)
    reset = runtime(draft, records=rows[:2])["native"]["controls"][0]
    assert reset["label"] == "Region" and [v["value"] for v in reset["content"]] == ["0", "1"]
