from __future__ import annotations

import json
import subprocess

import pytest

from datalens_dev_mcp.authoring.dataset_source import compile_direct_source, matrix_dataset_source
from datalens_dev_mcp.authoring.recipes import compile_recipe


def _dataset_bindings() -> dict:
    return {
        "dataset_id": "dataset-synthetic",
        "rows": [{"field_guid": "region"}],
        "metric": {"field_guid": "current"},
        "comparison": {"field_guid": "previous"},
        "fields": [
            {"guid": "region", "title": "Region", "type": "DIMENSION"},
            {"guid": "current", "title": "Current", "type": "MEASURE"},
            {"guid": "previous", "title": "Previous", "type": "MEASURE"},
        ],
        "selectors": [
            {
                "param_name": "region_filter",
                "field_guid": "region",
                "default": [],
                "empty_selection": "all",
                "operation": "IN",
            }
        ],
        "source_limit": 25,
    }


def _run_sources(source: dict, params: dict) -> dict:
    script = "const Editor={getId:()=> 'dataset-synthetic',getParams:()=> (" + json.dumps(params) + ")};\n"
    script += "const require=()=>({buildSource:x=>x});\n" + source.get("sources_js", source.get("sources.js"))
    script += "console.log(JSON.stringify(module.exports));"
    return json.loads(subprocess.check_output(["node", "-e", script], text=True))["source"]


def test_dataset_source_uses_documented_builder_and_selector_without_static_restore() -> None:
    source = matrix_dataset_source(_dataset_bindings())

    selected = _run_sources(source, {"region_filter": ["north"]})
    cleared = _run_sources(source, {"region_filter": []})
    cleared_from_dashboard_default = _run_sources(source, {"region_filter": [""]})

    assert selected["id"] == "dataset-synthetic"
    assert selected["columns"] == ["Region", "Current", "Previous"]
    assert selected["where"] == [{"column": "Region", "type": "title", "operation": "IN", "values": ["north"]}]
    assert selected["limit"] == 26  # One extra group proves whether the requested output is complete.
    assert cleared["where"] == []
    assert cleared_from_dashboard_default["where"] == []
    assert source["params"] == {"region_filter": []}
    assert "updateParams" not in source["sources_js"]


def test_dataset_source_accepts_scalar_selector_value_from_dashboard_runtime() -> None:
    source = matrix_dataset_source(_dataset_bindings())

    selected = _run_sources(source, {"region_filter": "north"})

    assert selected["where"] == [{"column": "Region", "type": "title", "operation": "IN", "values": ["north"]}]


@pytest.mark.parametrize("value, expected", [
    (["2026-09-29", "2026-09-30"], ["2026-09-29", "2026-09-30"]),
    (["2026-09-29T00:00:00Z", "2026-09-30T23:59:59.999Z"], ["2026-09-29", "2026-09-30"]),
    (["2026-09-29T01:00:00+03:00", "2026-09-30T01:00:00+03:00"], ["2026-09-28", "2026-09-29"]),
    ([], None), ([""], None), (None, None),
])
def test_explicit_calendar_control_normalizes_only_selected_filter(value, expected):
    bindings = _dataset_bindings()
    bindings["selectors"].append({"param_name": "period", "field_guid": "region", "operation": "BETWEEN",
                                  "empty_selection": "all", "date_input": "utc_calendar_date"})
    source = matrix_dataset_source(bindings)
    query = _run_sources(source, {"region_filter": ["north"], "period": value})
    assert query["where"][0]["values"] == ["north"]
    assert [item["values"] for item in query["where"][1:]] == ([] if expected is None else [expected])
    assert source["params"]["period"] == []


def test_project_dates_keep_plain_dates_and_apply_dst_only_to_instants():
    bindings = _dataset_bindings()
    field = {"param_name": "period", "field_guid": "region", "operation": "BETWEEN",
             "empty_selection": "all", "date_input": "project_calendar_date"}
    bindings["selectors"] = [field]
    with pytest.raises(ValueError, match="time_zone"):
        matrix_dataset_source(bindings)
    field["time_zone"] = "America/New_York"
    source = matrix_dataset_source(bindings)
    values = ["2026-02-01T04:00:00Z", "2026-08-01T04:00:00Z"]
    assert _run_sources(source, {"period": values})["where"][0]["values"] == ["2026-01-31", "2026-08-01"]
    days = ["2026-02-01", "2026-08-01"]
    assert _run_sources(source, {"period": days})["where"][0]["values"] == days
    field["date_input"] = "utc_calendar_date"
    with pytest.raises(ValueError, match="time_zone"):
        matrix_dataset_source(bindings)


def test_native_interval_delegates_to_editor_and_keeps_instant_timezone():
    bindings = _dataset_bindings()
    bindings["selectors"] = [{"param_name": "period", "field_guid": "region", "operation": "BETWEEN",
                               "empty_selection": "all", "date_input": "iso_datetime"}]
    source = matrix_dataset_source(bindings)
    # Resolver stub checks only delegation. Provider-native resolution is a separate live proof.
    script = """const Editor={getId:()=> 'dataset', getParams:()=>({period:['__interval___relative_-1d___relative_+0d']}),
      resolveInterval:v=> {if(v!=='__interval___relative_-1d___relative_+0d') throw Error('wrong input');
        return {from:'2026-09-29T00:00:00+03:00',to:'2026-09-30T23:59:59+03:00'};}};
      const require=()=>({buildSource:x=>x});
    """ + source["sources_js"] + "console.log(JSON.stringify(module.exports.source));"
    query = json.loads(subprocess.check_output(["node", "-e", script], text=True))
    assert query["where"][0]["values"] == ['2026-09-29T00:00:00+03:00', '2026-09-30T23:59:59+03:00']


@pytest.mark.parametrize(
    ("loaded", "message"),
    [
        ({}, "source alias is missing"),
        ({"source": [{"event": "error", "data": {"message": "synthetic upstream"}}]}, "source failed"),
    ],
)
def test_dataset_prepare_distinguishes_missing_alias_and_upstream_error(loaded: dict, message: str) -> None:
    source = matrix_dataset_source(_dataset_bindings())
    script = "const Editor={getLoadedData:()=> (" + json.dumps(loaded) + ")};\n"
    script += "const require=()=>({getDatasetRows:()=>[]});\n" + source["prepare_js"]
    result = subprocess.run(["node", "-e", script], text=True, capture_output=True, check=False)
    assert result.returncode != 0
    assert message in result.stderr


def test_dataset_prepare_keeps_valid_empty_result_distinct() -> None:
    source = matrix_dataset_source(_dataset_bindings())
    loaded = {"source": [{"event": "metadata", "data": {"names": ["Region", "Current", "Previous"]}}]}
    script = "const Editor={getLoadedData:()=> (" + json.dumps(loaded) + ")};\n"
    script += "const require=()=>({getDatasetRows:()=>[]});\n" + source["prepare_js"]
    script += "console.log(JSON.stringify(module.exports));"
    result = json.loads(subprocess.check_output(["node", "-e", script], text=True))
    assert result == {"rows": [], "state": "no_data"}


def test_dataset_prepare_delegates_non_array_loaded_source_to_dataset_runtime() -> None:
    """The provider may expose an opaque loaded-source handle consumed by libs/dataset/v2."""
    source = matrix_dataset_source(_dataset_bindings())
    loaded = {"source": {"status": "loaded"}}
    script = "const Editor={getLoadedData:()=> (" + json.dumps(loaded) + ")};\n"
    script += (
        "const require=()=>({getDatasetRows:()=>[{Region:'north',Current:3,Previous:2}]});\n" + source["prepare_js"]
    )
    script += "console.log(JSON.stringify(module.exports));"

    result = json.loads(subprocess.check_output(["node", "-e", script], text=True))

    assert result == {
        "rows": [{"label": "north", "current": 3, "previous": 2}],
        "state": "ready",
    }


def test_weekly_recipe_compiles_dataset_rows_to_iso_week_totals(tmp_path) -> None:
    result = compile_recipe(
        "weekly_totals_table",
        {
            "dataset_id": "dataset-synthetic",
            "fields": [
                {"guid": "day", "title": "Day", "type": "DIMENSION"},
                {"guid": "priority", "title": "Priority", "type": "DIMENSION"},
                {"guid": "current", "title": "Current issues", "type": "MEASURE", "aggregation": "sum"},
            ],
            "group": {"field_guid": "priority", "label": "Priority"},
            "date": {"field_guid": "day", "label": "ISO week"},
            "metric": {"field_guid": "current", "label": "Current issues"},
        },
        user_config_path=tmp_path / "absent.json",
    )
    source = result["draft"]["tabs"]
    loaded = {"source": {"status": "loaded"}}
    rows = [
        {"Day": "2026-09-01", "Priority": "High", "Current issues": 12},
        {"Day": "2026-09-02", "Priority": "Medium", "Current issues": 8},
        {"Day": "2026-09-03", "Priority": "Low", "Current issues": 5},
    ]
    script = "const Editor={wrapFn:x=>x,getLoadedData:()=> (" + json.dumps(loaded) + ")};\n"
    script += "const require=()=>({getDatasetRows:()=>" + json.dumps(rows) + "});\n" + source["prepare.js"]
    script += "console.log(JSON.stringify(module.exports.render.args[0]));"

    prepared = json.loads(subprocess.check_output(["node", "-e", script], text=True))

    assert prepared == {
        "weeks": [
            {
                "key": "2026-W36",
                "label": "2026-W36",
                "date_from": "2026-08-31",
                "date_to": "2026-09-06",
                "observed_from": "2026-09-01",
                "observed_to": "2026-09-03",
            }
        ],
        "rows": [
            {"label": "High", "values": [12], "value_states": ["value"], "total": 12},
            {"label": "Low", "values": [5], "value_states": ["value"], "total": 5},
            {"label": "Medium", "values": [8], "value_states": ["value"], "total": 8},
        ],
        "total_values": [25],
        "grand_total": 25,
        "state": "ready",
    }


def test_direct_ql_and_api_sources_compile_only_documented_shapes() -> None:
    ql = compile_direct_source(
        {
            "kind": "ql",
            "connection_id": "connection-synthetic",
            "sql_query": "select 1 as synthetic_value",
        }
    )
    api = compile_direct_source(
        {
            "kind": "api",
            "connection_id": "api-connection-synthetic",
            "path": "/synthetic",
            "method": "POST",
            "body": {"limit": 1},
        }
    )

    assert ql["meta"] == {"links": {"connection": "connection-synthetic"}}
    assert "qlConnectionId: Editor.getId('connection')" in ql["sources_js"]
    assert "sql_query" in ql["sources_js"]
    assert "apiConnectionId: Editor.getId('connection')" in api["sources_js"]
    assert 'method: "POST"' in api["sources_js"]
    assert "fetch(" not in api["sources_js"]


def test_recipe_accepts_short_direct_source_binding_and_declares_params(tmp_path) -> None:
    result = compile_recipe(
        "kpi_sparkline",
        {
            "direct_source": {
                "kind": "ql",
                "connection_id": "connection-synthetic",
                "sql_query": "select 1 as current_value, 1 as previous_value",
                "prepare_js": "module.exports = {value: 1, previous: 1, points: []};",
                "params": {"region_filter": []},
            },
            "metric": {"field_guid": "current", "label": "Synthetic KPI"},
            "date": {"field_guid": "date"},
            "comparison": {"method": "previous_period", "label": "Previous"},
        },
        user_config_path=tmp_path / "absent.json",
    )

    tabs = result["draft"]["tabs"]
    assert json.loads(tabs["meta.json"])["links"]["connection"] == "connection-synthetic"
    assert "region_filter" in tabs["params.js"]
    assert "qlConnectionId" in tabs["sources.js"]


def _weekly_binding(aggregation="sum"):
    return {
        "dataset_id": "dataset-synthetic",
        "fields": [
            {"guid": "group", "title": "Group"},
            {"guid": "date", "title": "Day"},
            {"guid": "value", "title": "Value", "aggregation": aggregation},
        ],
        "group": {"field_guid": "group"},
        "date": {"field_guid": "date"},
        "metric": {"field_guid": "value"},
    }


def _compiled_weekly(tmp_path, binding):
    return compile_recipe("weekly_totals_table", binding, user_config_path=tmp_path / "absent.json")["draft"]


def _weekly_prepared(tmp_path, rows, binding=None):
    draft = _compiled_weekly(tmp_path, binding or _weekly_binding())
    script = "const Editor={getLoadedData:()=>({source:{status:'loaded'}}),wrapFn:x=>x};\n"
    script += "const require=()=>({getDatasetRows:()=>" + json.dumps(rows) + "});\n"
    # Execute the public emitted tab, capture the actual prepared argument passed to the renderer.
    script += draft["tabs"]["prepare.js"]
    script += "console.log(JSON.stringify(module.exports.render.args));"
    return json.loads(subprocess.check_output(["node", "-e", script], text=True))[0]


@pytest.mark.parametrize("count", [999, 1000, 1001])
def test_weekly_limit_probe_never_presents_partial_totals(tmp_path, count):
    rows = [{"Group": f"group-{i}", "Day": "2026-01-05", "Value": 2} for i in range(count)]
    prepared = _weekly_prepared(tmp_path, rows)
    if count <= 1000:
        assert prepared["state"] == "ready"
        assert prepared["grand_total"] == count * 2
    else:
        assert prepared["state"] == "incomplete"
        assert prepared["grand_total"] is None and prepared["coverage"]["complete"] is False
    draft = _compiled_weekly(tmp_path, _weekly_binding())
    assert "limit: 1001" in draft["tabs"]["sources.js"]


def test_weekly_additive_sum_uses_readback_semantics(tmp_path):
    from datalens_dev_mcp.authoring.validation import validate_drafts

    bundle = compile_recipe("weekly_totals_table", _weekly_binding(), output_dir=tmp_path,
                            user_config_path=tmp_path / "absent.json")
    plan = bundle["summary"]["source_plan"]
    assert plan["kind"] == "dataset" and plan["upstream_cost"] == "unverified"
    assert [field["field_guid"] for field in plan["queries"][0]["fields"]] == ["group", "date", "value"]
    assert "source" not in bundle["draft"]["bindings"]
    assert validate_drafts([{"artifact_path": bundle["files"]["draft.json"]}])["ok"]
    prepared = _weekly_prepared(tmp_path, [
        {"Group": "A", "Day": "2026-09-01", "Value": 10},
        {"Group": "A", "Day": "2026-09-02", "Value": 20},
    ])
    assert prepared["rows"][0]["values"] == [30]
    assert prepared["grand_total"] == 30


@pytest.mark.parametrize("aggregation", ["avg", "ratio", "count_distinct", "none", None])
def test_weekly_dataset_refuses_unproven_additive_totals(tmp_path, aggregation):
    with pytest.raises(ValueError, match="source-computed totals"):
        _compiled_weekly(tmp_path, _weekly_binding(aggregation))


@pytest.mark.parametrize("unknown", [None, "", "   "])
def test_weekly_unknown_does_not_become_zero_or_partial_total(tmp_path, unknown):
    prepared = _weekly_prepared(tmp_path, [
        {"Group": "A", "Day": "2026-09-01", "Value": unknown},
        {"Group": "A", "Day": "2026-09-02", "Value": 10},
        {"Group": "B", "Day": "2026-09-08", "Value": 0},
    ])
    assert prepared["rows"][0]["values"] == [None, None]
    assert prepared["rows"][0]["value_states"] == ["unknown", "missing"]
    assert prepared["rows"][1]["values"] == [None, 0]
    assert prepared["rows"][1]["value_states"] == ["missing", "value"]
    assert prepared["rows"][0]["total"] is None
    assert prepared["total_values"] == [None, None]
    assert prepared["grand_total"] is None


def test_weekly_declared_count_missing_combinations_zero_keeps_explicit_unknown(tmp_path):
    binding = _weekly_binding("count")
    binding["metric"]["missing_combinations"] = "zero"
    prepared = _weekly_prepared(tmp_path, [
        {"Group": "A", "Day": "2026-09-01", "Value": None},
        {"Group": "B", "Day": "2026-09-08", "Value": 0},
    ], binding)
    assert prepared["rows"][0]["values"] == [None, 0]
    assert prepared["rows"][1]["values"] == [0, 0]
    assert prepared["total_values"] == [None, 0]
    assert prepared["grand_total"] is None


@pytest.mark.parametrize("value,expected", [("High", "High"), (0, "0"), (False, "false")])
def test_dataset_parameter_scalar_and_singleton_preserve_value(tmp_path, value, expected):
    binding = _weekly_binding()
    binding["dataset_parameters"] = [{"id": "parameter-id", "param_name": "priority"}]
    source = _compiled_weekly(tmp_path, binding)["tabs"]
    for raw in (value, [value]):
        query = _run_sources(source, {"priority": raw})
        assert query["parameters"] == [{"id": "parameter-id", "value": expected}]
        assert query["where"] == []


@pytest.mark.parametrize("params", [{}, {"priority": None}, {"priority": ""}, {"priority": []}, {"priority": [""]}, {"priority": [None]}])
def test_dataset_parameter_clear_is_omitted(tmp_path, params):
    binding = _weekly_binding()
    binding["dataset_parameters"] = [{"id": "parameter-id", "param_name": "priority"}]
    source = _compiled_weekly(tmp_path, binding)["tabs"]
    assert _run_sources(source, params)["parameters"] == []


def test_dataset_parameter_rejects_multiple_values(tmp_path):
    binding = _weekly_binding()
    binding["dataset_parameters"] = [{"id": "parameter-id", "param_name": "priority"}]
    source = _compiled_weekly(tmp_path, binding)["tabs"]
    with pytest.raises(subprocess.CalledProcessError):
        _run_sources(source, {"priority": ["High", "Low"]})


@pytest.mark.parametrize("route", ["prepared_data", "source"])
def test_weekly_ratio_preserves_source_computed_totals(tmp_path, route):
    binding = _weekly_binding("avg")
    binding["metric"]["aggregation"] = "ratio"
    prepared = {
        "weeks": [{"key": "2026-W36", "label": "2026-W36"}],
        "rows": [
            {"label": "A", "values": [0.8], "total": 0.8},
            {"label": "B", "values": [0.9], "total": 0.9},
        ],
        "total_values": [26 / 30], "grand_total": 26 / 30,
    }
    if route == "prepared_data":
        binding[route] = prepared
    else:
        binding[route] = {"meta": {}, "sources_js": "module.exports = {};",
                          "prepare_js": "module.exports = " + json.dumps(prepared) + ";"}
    draft = _compiled_weekly(tmp_path, binding)
    script = "const Editor={wrapFn:x=>x};\n" + draft["tabs"]["prepare.js"]
    script += "console.log(JSON.stringify(module.exports.render.args[0]));"
    actual = json.loads(subprocess.check_output(["node", "-e", script], text=True))
    assert actual == prepared
    assert actual["grand_total"] == pytest.approx(0.8666666666666667)


def test_dataset_parameter_default_false_has_runtime_spelling(tmp_path):
    binding = _weekly_binding()
    binding["dataset_parameters"] = [{"id": "parameter-id", "param_name": "priority", "default": False}]
    source = _compiled_weekly(tmp_path, binding)["tabs"]
    params = json.loads(subprocess.check_output(["node", "-e", source["params.js"] + "\nconsole.log(JSON.stringify(module.exports));"], text=True))
    assert _run_sources(source, params)["parameters"] == [{"id": "parameter-id", "value": "false"}]


def test_weekly_binding_cannot_override_nonadditive_field(tmp_path):
    binding = _weekly_binding("avg")
    binding["metric"].update(aggregation="sum", additive=True)
    with pytest.raises(ValueError, match="source-computed totals"):
        _compiled_weekly(tmp_path, binding)


def test_dataset_parameter_multiple_defaults_are_rejected(tmp_path):
    binding = _weekly_binding()
    binding["dataset_parameters"] = [{"id": "parameter-id", "param_name": "priority", "default": [0, False]}]
    with pytest.raises(ValueError, match="one default value"):
        _compiled_weekly(tmp_path, binding)


@pytest.mark.parametrize("field_aggregation,binding_aggregation", [("sum", "count"), ("count", "sum")])
def test_weekly_rejects_conflicting_additive_aggregations(tmp_path, field_aggregation, binding_aggregation):
    binding = _weekly_binding(field_aggregation)
    binding["metric"].update(aggregation=binding_aggregation, missing_combinations="zero")
    with pytest.raises(ValueError, match="source-computed totals"):
        _compiled_weekly(tmp_path, binding)


@pytest.mark.parametrize("aggregation", ["sum", "count"])
@pytest.mark.parametrize("origin", ["field", "binding", "both"])
def test_weekly_consistent_aggregation_sources_remain_additive(tmp_path, aggregation, origin):
    binding = _weekly_binding(aggregation if origin != "binding" else None)
    if origin != "field":
        binding["metric"]["aggregation"] = aggregation
    if aggregation == "count":
        binding["metric"]["missing_combinations"] = "zero"
    prepared = _weekly_prepared(tmp_path, [
        {"Group": "A", "Day": "2026-09-01", "Value": 10},
        {"Group": "B", "Day": "2026-09-08", "Value": 20},
    ], binding)
    assert prepared["rows"][0]["values"] == [10, 0 if aggregation == "count" else None]
    assert prepared["grand_total"] == (30 if aggregation == "count" else None)


@pytest.mark.parametrize('now, expected', [
    ('2026-10-07', ['2026-04-07', '2026-10-07']),
    ('2026-11-07', ['2026-05-07', '2026-11-07']),
])
def test_calendar_month_interval_uses_fresh_host_resolution_without_hidden_end(now, expected):
    binding = _dataset_bindings()
    binding['selectors'].append({'param_name': 'period', 'field_guid': 'region', 'operation': 'BETWEEN',
                                'empty_selection': 'all', 'date_input': 'utc_calendar_date',
                                'default': ['2020-01-01', '2020-06-01']})
    source = matrix_dataset_source(binding)
    # Native calendar arithmetic belongs to the host. Independently specified
    # resolver results test the actual generated query, not a fake provider claim.
    script = 'const Editor={getId:()=>"dataset",getParams:()=>({region_filter:["north"],period:["__interval___relative_-6M___relative_+0d"]}),'
    script += 'resolveInterval:v=>{if(!v.includes("-6M"))throw Error("changed calendar unit");return ' + json.dumps(dict(zip(['from', 'to'], expected))) + ';}};'
    script += 'const require=()=>({buildSource:x=>x});' + source['sources_js']
    script += 'console.log(JSON.stringify(module.exports.source));'
    query = json.loads(subprocess.check_output(['node', '-e', script], text=True))
    assert query['where'] == [
        {'column': 'Region', 'type': 'title', 'operation': 'IN', 'values': ['north']},
        {'column': 'Region', 'type': 'title', 'operation': 'BETWEEN', 'values': expected}]
    assert query['where'][1]['values'][1] == now
    cleared = _run_sources(source, {'region_filter': ['north'], 'period': ['']})
    assert cleared['where'] == query['where'][:1]


def test_nonadditive_entity_keys_and_weights_reach_renderer_unchanged(tmp_path):
    # Project-owned Prepare code uses raw synthetic rows, with expected answers
    # stated independently below. The plugin must carry its output without
    # summing overlapping groups or substituting an unweighted total.
    raw = [
        {"claim": "c1", "issue": "i1", "order": "o1", "contract": "k1", "group": "A"},
        {"claim": "c1", "issue": "i2", "order": "o1", "contract": "k1", "group": "B"},
        {"claim": "c2", "issue": "i3", "order": "o2", "contract": "k1", "group": "A"},
        {"claim": "c2", "issue": "i4", "order": "o2", "contract": "k1", "group": "B"},
        {"claim": "c3", "issue": "i5", "order": "o2", "contract": "k1", "group": "B"},
    ]
    for key, expected in [("claim", 3), ("issue", 5), ("order", 2), ("contract", 1), ("weighted", 0.875)]:
        binding = _weekly_binding('avg')
        binding['metric']['aggregation'] = 'ratio' if key == 'weighted' else 'count_distinct'
        prepare = "const records=" + json.dumps(raw) + "; const key=" + json.dumps(key) + ";"
        prepare += """
          const groups=['A','B'];
          const weights={A:{success:1,total:2},B:{success:6,total:6}};
          const total=key==='weighted' ? groups.reduce((s,g)=>s+weights[g].success,0)/groups.reduce((s,g)=>s+weights[g].total,0)
            : new Set(records.map(r=>r[key])).size;
          module.exports={weeks:[{key:'2026-W40',label:'2026-W40'}],
            rows:groups.map(g=>{const value=key==='weighted'? weights[g].success/weights[g].total
              : new Set(records.filter(r=>r.group===g).map(r=>r[key])).size;
              return {label:g,values:[value],total:value};}),total_values:[total],grand_total:total};
        """
        binding['source'] = {'meta': {}, 'sources_js': 'module.exports={};', 'prepare_js': prepare}
        draft = _compiled_weekly(tmp_path, binding)
        script = 'const Editor={wrapFn:x=>x};' + draft['tabs']['prepare.js']
        script += 'console.log(JSON.stringify(module.exports.render.args[0]));'
        actual = json.loads(subprocess.check_output(['node', '-e', script], text=True))
        assert actual['grand_total'] == expected
        assert actual['total_values'] == [expected]
        if key == 'claim':
            assert [r['total'] for r in actual['rows']] == [2, 3]
        if key == 'weighted':
            assert [r['total'] for r in actual['rows']] == [0.5, 1.0]


def test_calendar_picker_filters_two_weeks_without_an_extra_monday_and_resets():
    from datetime import date, timedelta

    binding = _dataset_bindings()
    binding["fields"].append({"guid": "dt", "title": "Day", "type": "DIMENSION", "data_type": "date"})
    for name, operation in (("start", "GTE"), ("end", "LTE")):
        binding["selectors"].append({"param_name": name, "field_guid": "dt", "operation": operation,
                                     "empty_selection": "all"})
    source = matrix_dataset_source(binding)
    selected = {"start": ["2026-11-02T00:00:00.000Z"], "end": ["2026-11-15T23:59:59.999Z"]}
    first, last = _run_sources(source, selected)["where"]
    days = [date(2026, 11, 1) + timedelta(days=n) for n in range(16)]
    actual = [d for d in days if first["values"][0] <= d.isoformat() <= last["values"][0]]
    assert first["operation"] == "GTE" and last["operation"] == "LTE"
    assert actual == days[1:-1] and len({d.isocalendar().week for d in actual}) == 2
    one = _run_sources(source, {**selected, "start": "2026-11-15"})["where"]
    assert [i["values"] for i in one] == [["2026-11-15"], ["2026-11-15"]]
    cleared = _run_sources(source, {"start": [], "end": [""], "region_filter": "west"})["where"]
    assert [i["values"] for i in cleared] == [["west"]]
    binding["selectors"][-1].update(date_input="project_calendar_date", time_zone="Europe/Moscow")
    assert _run_sources(matrix_dataset_source(binding), selected)["where"][-1]["values"] == ["2026-11-16"]
    binding["fields"][-1]["data_type"] = "genericdatetime"
    assert _run_sources(matrix_dataset_source(binding), selected)["where"][0]["values"] == selected["start"]
