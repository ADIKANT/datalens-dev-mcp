"""The installed Editor catalog must work from bindings alone."""

import json
import re
import subprocess
from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path

import pytest

from datalens_dev_mcp.api.schemas import OperationRegistry
from datalens_dev_mcp.authoring.profiles import get_authoring_defaults
from datalens_dev_mcp.authoring.recipes import compile_recipe
from datalens_dev_mcp.authoring.validation import validate_drafts


def test_templates_are_discoverable_without_a_checkout():
    templates = get_authoring_defaults()["editor_templates"]
    cookbook = json.loads((Path(__file__).parents[2] / "docs/cookbook/manifest.json").read_text())
    available = {key for keys in templates.values() for key in keys}
    assert {item["slug"] for item in cookbook["recipes"]} <= available
    assert {"source-status", "kpi-mtd", "kpi-ytd", "kpi-last-month", "kpi-last-week"} <= available


def test_template_discovery_isolated_from_caller_edits_and_live_profile_changes(tmp_path):
    profile = tmp_path / "settings.json"

    def read(locale):
        profile.write_text(json.dumps({"defaults": {"locale": locale}}), encoding="utf-8")
        return get_authoring_defaults(family="category_chart", user_config_path=profile)

    first = read("ru")
    expected = deepcopy(first["recipe_contract"])
    contract = first["recipe_contract"]
    contract["bindings_schema"]["$defs"].clear()
    contract["bindings_schema"]["required"].append("caller_only")
    contract["templates"]["funnel"]["bindings"].clear()
    contract["template_layouts"]["funnel"]["view"] = "changed"
    contract["row_shapes"]["funnel"].clear()
    first["values"]["labels"].clear()
    second = read("en")
    assert second["values"]["locale"] == "en" and second["values"]["labels"]
    assert second["recipe_contract"] == expected
    draft = compile_recipe("category_chart", **expected["templates"]["funnel"], user_config_path=profile)["draft"]
    assert draft["bindings"]["view"] == "funnel"
    assert draft["visual_contract"]["locale"] == "en"


def test_compact_amounts_are_automatic_but_overridable():
    bindings = {"metric": {"label": "Amount", "unit": "млн ₽", "precision": 1},
                "prepared_data": {"value": 135.7, "previous": 125.2, "points": []}}
    render = """const Editor={generateHtml:s=>s,wrapFn:({fn,args})=>e=>fn(e,...args)};
"""
    for override, expected in [({}, "136"), ({"labels": {"compact_millions": False}}, "135,7")]:
        draft = compile_recipe("kpi_sparkline", bindings, override)["draft"]
        result = render + draft["tabs"]["prepare.js"] + """
const html=module.exports.render({width:312, height:180});
const tip=module.exports.tooltip.renderer({target:{getAttribute:()=>"kpi-value"}});
console.log(JSON.stringify([html,tip]));"""
        html, tip = json.loads(subprocess.check_output(["node"], text=True, input=result))
        assert expected in html
        assert "135,7" in tip


def test_template_compiles_from_project_fields_without_javascript():
    draft = compile_recipe("category_chart", {
        "view": "funnel", "metric": {"label": "Orders"},
        "dataset_id": "orders", "fields": [{"guid": "stage", "title": "Stage"},
                                           {"guid": "orders", "title": "Count"}],
        "row_fields": {"label": "stage", "value": "orders"},
    })["draft"]
    assert json.loads(draft["tabs"]["meta.json"])["links"] == {"dataset": "orders"}
    assert "Stage" in draft["tabs"]["sources.js"]
    assert "Count" in draft["tabs"]["sources.js"]
    assert "row_fields" in draft["bindings"]


def test_renderer_override_is_not_a_data_binding():
    with pytest.raises(ValueError, match="renderer_js"):
        compile_recipe("kpi_sparkline", {"metric": {}, "renderer_js": "module.exports = null;",
                                        "prepared_data": {"value": 2, "previous": 1, "points": []}})


def test_template_name_selects_layout_without_copying_synthetic_bindings():
    example = {"template": "funnel", "metric": {"label": "Volume"},
               "prepared_data": {"rows": [{"label": "Start", "value": 11}]}}
    draft = compile_recipe("category_chart", example)["draft"]
    assert "view" not in example
    assert draft["bindings"]["view"] == "funnel"
    assert draft["name"] == "Volume"
    assert "Заявки" not in draft["tabs"]["prepare.js"]
    with pytest.raises(ValueError, match="view"):
        compile_recipe("category_chart", {**example, "view": "bullet"})
    with pytest.raises(ValueError, match="template"):
        compile_recipe("category_chart", {**example, "template": "donut"})
    with pytest.raises(ValueError, match="source"):
        compile_recipe("category_chart", {"template": "funnel", "metric": {"label": "Orders"}})


def test_template_kpi_needs_only_its_own_data():
    draft = compile_recipe("kpi_sparkline", {
        "template": "kpi-value-only", "metric": {"label": "Cash"},
        "prepared_data": {"value": 10},
    })["draft"]
    assert draft["visual_contract"]["comparison"]["enabled"] is False
    assert draft["visual_contract"]["kpi"]["sparkline"] is False


def test_named_kpi_controls_inputs_without_changing_the_profile_or_explicit_choices(tmp_path):
    profile = tmp_path / "settings.json"
    stored = json.dumps({"defaults": {"kpi": {"sparkline": True, "max_value_size_px": 24},
                                      "comparison": {"enabled": False}}})
    profile.write_text(stored)
    templates = get_authoring_defaults(family="kpi_sparkline", user_config_path=profile)["recipe_contract"]["templates"]
    for key in ("kpi-value-only", "kpi-value-delta", "kpi-value-sparkline", "kpi-value-delta-sparkline"):
        result = compile_recipe("kpi_sparkline", **templates[key], user_config_path=profile)
        draft = result["draft"]
        assert validate_drafts([draft])["ok"]
        assert draft["visual_contract"]["kpi"]["sparkline"] is ("sparkline" in key)
        assert draft["visual_contract"]["comparison"]["enabled"] is ("delta" in key)
        if "sparkline" not in key:
            assert any(w["code"] == "kpi_template_profile_override" for w in result["warnings"])
    single = templates["kpi-value-only"]["bindings"]
    for n in (12, 25678):
        data = {**single, "prepared_data": {"value": n}}
        result = compile_recipe("kpi_sparkline", data, user_config_path=profile)
        assert 'data-id="kpi-value" style="font-size:24px' in runtime(result["draft"], width=510)["html"]
    assert profile.read_text() == stored
    with pytest.raises(ValueError, match="requires value and points"):
        compile_recipe("kpi_sparkline", single, {"kpi": {"sparkline": True}}, user_config_path=profile)
    for size in (True, 17, 25.5, 49):
        with pytest.raises(ValueError, match="max_value_size_px"):
            compile_recipe("kpi_sparkline", single, {"kpi": {"max_value_size_px": size}}, user_config_path=profile)


def test_source_slot_keeps_the_recipe_boundary():
    base = {"template": "donut", "view": "donut", "metric": {"label": "Volume"}}
    source = {"meta": {"links": {"db": "one"}}, "sources_js": "module.exports = {};"}
    for js in (
        "module.exports = {render: Editor.wrapFn({fn: () => 1})};",
        "Editor.setRawData({}); module.exports = {rows: []};",
        "module.exports = {tooltip: {}, render: () => 1};",
        "})(); module.exports = 1; (() => {",
    ):
        with pytest.raises(ValueError, match="prepare_js"):
            compile_recipe("part_to_whole", {**base, "source": {**source, "prepare_js": js}})
    for connection in ["one", "two"]:
        data = {**source, "meta": {"links": {"db": connection}},
                "prepare_js": "// Editor.wrapFn belongs to the template\nmodule.exports = {rows: []};"}
        tabs = compile_recipe("part_to_whole", {**base, "source": data})["draft"]["tabs"]
        assert connection == json.loads(tabs["meta.json"])["links"]["db"]
        if connection == "one":
            reference = tabs["prepare.js"]
        else:
            assert reference == tabs["prepare.js"]


# Only shipped, synthetic fixtures are executed. Each wrapped function crosses
# the same serialization boundary as an isolated Editor render or tooltip.
_RUNTIME = """
const vm = require('node:vm');
const output = [];
for (const item of JSON.parse(require('node:fs').readFileSync(0, 'utf8'))) {
  const {tabs, params, records, focus, width, height} = item;
  const module = {exports:{}};
  let raw;
  const Editor = {getParams:()=>params, getLoadedData:()=>({source:[]}), wrapFn:x=>x,
    generateHtml:x=>x, setRawData:r=>raw=r, resolveInterval:s=>({to:s.split('_').pop()})};
  const Dataset = {getDatasetRows:()=>records};
  const code = tabs["prepare.js"] || tabs["controls.js"];
  new vm.Script(code,{filename:item.name || "fixture.js"}).runInNewContext(
    {Editor,module,require:()=>Dataset},{timeout:2000});
  const out = module.exports;
  let state = item.state || {};
  const Chart = {getState:()=>state, setState:next=>state={...state,...next}};
  const call = (handler,event) => vm.runInNewContext("("+handler.fn.toString()+")(event,...args)",
    {Editor,Chart:item.noState ? undefined : Chart,event,
      args:JSON.parse(JSON.stringify(handler.args))},{timeout:2000});
  const result = {raw};
  if (out.render) {
    for (const id of item.clicks || []) {
      if (!out.events?.click) throw new Error("No legend action");
      call(out.events.click,{target:{getAttribute:key=>key==='data-id'?id:null}});
    }
    if (item.clicks) result.state = state;
    result.html = call(out.render,{width,height});
    const id = focus || result.html.match(/data-id="(?!legend-)([^"]+)"/)?.[1];
    if (id && out.tooltip) {
      const attrs = result.html.split('data-id="'+id+'"')[1]?.split('>')[0] || '';
      const title = attrs.match(/title="([^"]*)"/)?.[1];
      result.tip = call(out.tooltip.renderer,{target:{getAttribute:key=>key==='data-id'?id:title}});
    }
    result.model = out.render.args[0];
  } else result.native = out;
  output.push(result);
}
console.log(JSON.stringify(output));
"""


def _render_jobs(jobs):
    # A single process, but a fresh VM, serialized arguments, module and state for each chart.
    return json.loads(subprocess.check_output(
        ["node", "-e", _RUNTIME], input=json.dumps(jobs, ensure_ascii=False), text=True, encoding="utf-8",
        timeout=12 if len(jobs) == 1 else 60,
    ))


def runtime(draft, *, params=None, records=None, focus=None, width=352, height=244, clicks=None, state=None):
    job = {"tabs": draft["tabs"], "params": params or {}, "records": records or [],
           "focus": focus, "width": width, "height": height, "clicks": clicks, "state": state}
    return _render_jobs([job])[0]


def daily(start, finish, value=1):
    count = (date.fromisoformat(finish) - date.fromisoformat(start)).days + 1
    return [{"date": (date.fromisoformat(start) + timedelta(days=i)).isoformat(), "value": value}
            for i in range(count)]


def companion():
    return compile_recipe("period_series", {
        "template": "line-chart", "metric": {"label": "Amount", "additive": True},
        "date": {"aggregation": "sum"},
        "source": {"meta": {}, "params": {"region": [], "from_date": [], "to_date": []},
                   "sources_js": "module.exports = {};", "prepare_js": "module.exports = {rows: []};"},
    })["draft"]


def test_table_keeps_native_links_numeric_bars_and_clean_export():
    columns = [{"key": "item", "label": "Item", "link": {"field": "id", "template": "https://example.org/i/{value}"}},
               {"key": "delta", "label": "Net", "kind": "delta", "data_bar": True, "hint": "After returns",
                "header_link": {"url": "/reports/net", "text": "Net by day"}},
               {"key": "rate", "label": "Rate", "kind": "fraction", "data_bar": True}]
    data = {"rows": [{"item": "A", "id": "5/a?#", "delta": -12, "rate": .87},
                     {"item": "B", "id": None, "delta": 6, "rate": 0},
                     {"item": "C", "id": "..", "delta": None, "rate": None}],
            "total": {"item": "Total", "delta": -6, "rate": .83}}
    args = {"object_name": "Items", "template": "detail-table", "columns": columns, "prepared_data": data}
    draft = compile_recipe("editor_table", args)["draft"]
    assert validate_drafts([draft])["ok"]
    report = validate_drafts([draft], installation="enterprise")
    assert report["ok"] and "editor_header_link_unverified" in {w["code"] for w in report["warnings"]}
    view = runtime(draft)
    table = view["native"]
    assert [h["type"] for h in table["head"]] == ["text", "bar", "bar"]
    assert "markup" not in table["head"][0]
    net = table["head"][1]
    assert (net["id"], net["name"], net["hint"]) == ("delta", "Net", "After returns")
    assert net["markup"] == {"type": "url", "url": "/reports/net",
                             "content": {"type": "text", "content": "Net by day"}}
    assert (table["head"][1]["min"], table["head"][1]["max"]) == (-12, 6)
    assert table["head"][2]["max"] == 1
    a, b, c = (r["cells"] for r in table["rows"])
    assert a[0]["link"] == {"href": "https://example.org/i/5%2Fa%3F%23", "newWindow": True}
    assert "link" not in b[0] and "link" not in c[0]
    assert a[1]["value"] == -12 and a[1]["formattedValue"] == "−12,0"
    # The native bar extends under its label. Avoid a solid line through the digits.
    assert table["head"][1]["barHeight"] == "100%"
    assert a[1]["barColor"].startswith("rgba(") and a[1]["barColor"] == b[1]["barColor"]
    assert a[2]["formattedValue"] == "87,0%" and b[2]["value"] == 0
    assert c[1]["value"] is None and c[1]["type"] == "number"
    assert table["footer"][0]["cells"][1]["type"] == "number"
    assert view["raw"] == [["Item", "Net", "Rate"], ["A", -12, .87], ["B", 6, 0], ["C", None, None]]
    for link in ({"url": "javascript:alert(0)"}, {"url": "//example.org"}, {"url": "/\\example.org"},
                 {"url": "https://u:p@example.org/"}, {"url": "/reports", "target": "blank"}):
        columns[1]["header_link"] = link
        with pytest.raises(ValueError, match="header_link"):
            compile_recipe("editor_table", args)
    columns[1].pop("header_link")
    for url in ("javascript:{value}", "https://{value}/", "https://u:p@example.org/{value}", "https://example.org/"):
        columns[0]["link"]["template"] = url
        with pytest.raises(ValueError, match="link"):
            compile_recipe("editor_table", args)


def _check_control_values(slug, bindings, controls):
    if slug == "time-step-selector":
        expected = [{"name": "time_step", "options": ["auto", "day", "week", "month"]}]
    elif "parameter" in bindings:
        expected = [{**bindings["parameter"], "options": bindings["options"]}]
    else:
        expected = bindings["controls"]
    for spec, actual in zip(expected, controls, strict=True):
        assert actual["type"] == spec.get("type", "select"), slug
        if actual["type"] == "range-datepicker":
            assert (actual["paramFrom"], actual["paramTo"]) == (spec["name"], spec["param_to"]), slug
        else:
            assert actual["param"] == spec["name"], slug
            options = spec.get("options")
            if options is None:
                options = [r[spec["field"]] for r in bindings["prepared_data"]["rows"]]
            assert [row["value"] for row in actual["content"]] == options, slug
            if slug in {"search-selector", "static-selector"}:
                assert actual["searchable"] is (slug == "search-selector")


def test_all_packaged_templates_compile_validate_and_run(tmp_path):
    registry = OperationRegistry.load("yacloud")
    peer = companion()
    records = [{"Дата": row["date"], "Сумма": 2.7} for row in daily("2024-01-01", "2026-01-04")]
    catalog = get_authoring_defaults()["editor_templates"]
    jobs = []
    expected = []
    for family, names in catalog.items():
        contract = get_authoring_defaults(family=family)["recipe_contract"]
        assert names == contract["bindings_schema"]["properties"]["template"]["enum"]
        for slug in names:
            sample = contract["templates"][slug]
            result = compile_recipe(family, **sample, output_dir=tmp_path / slug, user_config_path=tmp_path / "absent")
            assert result["summary"]["renderer_reused"] and result["summary"]["template"] == slug
            draft = result["draft"]
            controls = draft["variant"] == "control_node"
            artifact = {"artifact_path": result["files"]["draft.json"]}
            check = validate_drafts([artifact, peer] if controls else [artifact], registry=registry)
            assert check["ok"], (slug, check["items"])
            issues = {w["code"] for w in check["items"][0]["warnings"]}
            assert contract.get("render_check")
            assert contract["render_check"] in [w["message"] for w in check["items"][0]["warnings"]
                                                if w["code"] == "visual_review_required"]
            assert not issues.intersection({
                "widget_copy_separator", "js_function_comment_missing", "editor_text_contrast_review",
                "editor_svg_fit_review", "editor_hit_target_review", "editor_interaction_review",
                "mark_contrast_low", "indicator_contrast_low", "table_bar_contrast_low",
            }), (slug, issues)
            params = {"dashboard_id": ["example"]} if family == "tab_navigation" else {}
            jobs.append({"name": slug, "tabs": draft["tabs"], "params": params,
                         "focus": {"interactive_table": "sort-0", "diverging_bars": "rank-0"}.get(family),
                         "records": records if "dataset_id" in sample["bindings"] else [],
                         "width": 352, "height": 244})
            expected.append((family, slug, draft["variant"], sample["bindings"]))
    for (family, slug, variant, bindings), view in zip(expected, _render_jobs(jobs), strict=True):
        if variant == "control_node":
            _check_control_values(slug, bindings, view["native"]["controls"])
        elif variant == "table_node":
            columns = bindings["columns"]
            keys = [column["key"] for column in columns]
            rows = [[row[key] for key in keys] for row in bindings["prepared_data"]["rows"]]
            assert [column["id"] for column in view["native"]["head"]] == keys, slug
            assert [[cell["value"] for cell in row["cells"]] for row in view["native"]["rows"]] == rows, slug
            assert view["raw"] == [[column["label"] for column in columns], *rows], slug
        else:
            assert view["html"] and not re.search(r"NaN|undefined|Infinity|\[object Object\]", view["html"]), slug
            assert 'role="status"' not in view["html"], slug
            if family == "tab_navigation":
                assert view["html"].count('href="https://example.org/example?tab=') == 2
                assert "raw" not in view
            else:
                assert view["raw"], slug
            if family not in {"source_status", "tab_navigation"}:
                assert view.get("tip"), slug


def test_one_source_review_per_submitted_tab_keeps_the_warning_and_exact_path(monkeypatch):
    from datalens_dev_mcp.authoring import advice
    from datalens_dev_mcp.editor.validation import validate_editor_draft

    result = compile_recipe("category_chart", {
        "template": "funnel", "metric": {"label": "Count"},
        "source": {"meta": {}, "sources_js": "const key = Editor.getId('source'); module.exports = {};",
                   "prepare_js": "module.exports = {rows: []};"},
    })
    draft = result["draft"]
    standalone = validate_editor_draft(draft)["warnings"]
    assert standalone == result["warnings"]
    assert "js_connector_comment_missing" in {w["code"] for w in standalone}
    checked = []
    inspect = advice.source_advice

    def record(text, path):
        checked.append(path)
        return inspect(text, path)

    monkeypatch.setattr(advice, "source_advice", record)
    item, = validate_drafts([draft])["items"]
    assert item["status"] == "valid"
    assert item["warnings"] == [{**w, "path": "drafts/0/" + w["path"]} for w in standalone]
    assert sorted(checked) == sorted("drafts/0/tabs/" + name for name, text in draft["tabs"].items()
                                     if name.endswith(".js") and text)


def test_changed_compiled_tabs_or_variant_are_rejected():
    draft = compile_recipe("category_chart", {
        "template": "funnel", "metric": {"label": "Count"},
        "prepared_data": {"rows": [{"label": "Orders", "value": 1}]},
    })["draft"]
    for mutation in ("prepare.js", "activities.js", "variant", "meta.json", "params.js"):
        edited = deepcopy(draft)
        if mutation == "variant":
            edited["variant"] = "table_node"
        else:
            edited["tabs"][mutation] = "{}" if mutation.endswith(".json") else "module.exports = {x: []};"
            if mutation == "meta.json":
                edited["tabs"][mutation] = '{"links":{"new":"unbound"}}'
        report = validate_drafts([edited])
        assert not report["ok"]
        assert any(e["code"] == "recipe_payload_drift" for e in report["items"][0]["errors"]), report["items"][0]["errors"]


def test_linked_selector_requires_matching_parameters():
    selector = compile_recipe("selector", {"template": "time-step-selector", "consumers": ["period_series"]})["draft"]
    control = runtime(selector)["native"]["controls"][0]
    assert [option["value"] for option in control["content"]] == ["auto", "day", "week", "month"]
    assert control["param"] == "time_step"
    invalid = compile_recipe("period_series", {
        "template": "line-chart", "metric": {"label": "Count"}, "prepared_data": {"rows": []},
    })["draft"]
    assert not validate_drafts([selector, invalid])["ok"]
    assert validate_drafts([selector, companion()])["ok"]
    dynamic = compile_recipe("selector_group", {
        "template": "dynamic-selector", "object_name": "Region",
        "controls": [{"type": "select", "name": "region", "label": "Region", "field": "id", "title_field": "label"}],
        "consumers": ["period_series"],
        "prepared_data": {"rows": [{"id": str(i), "label": f"Row {i}"} for i in range(205)]}
    })["draft"]
    selected = runtime(dynamic, params={"region": ["204"]})["native"]["controls"][0]
    assert selected["content"][0] == {"title": "Row 204", "value": "204"}
    assert len(selected["content"]) == 200 and "Неполный список" in selected["label"]
    group = get_authoring_defaults(family="selector_group")["recipe_contract"]["templates"]["selector-group"]
    draft = compile_recipe("selector_group", **group)["draft"]
    missing = companion()["bindings"]
    del missing["source"]["params"]["to_date"]
    failed = validate_drafts([draft, compile_recipe("period_series", missing)["draft"]])
    assert not failed["ok"] and "to_date" in str(failed["items"][0]["errors"])



@pytest.mark.parametrize(("slug", "cutoff", "current", "prior"), [
    ("day", "2024-01-01", 1, 1),
    ("mtd", "2024-02-29", 29, 31),
    ("mtd", "2024-03-30", 30, 29),
    ("ytd", "2024-02-29", 60, 59),
    ("qtd", "2024-04-10", 10, 10),
    ("wtd", "2025-12-31", 3, 3),
    ("last-week", "2026-01-06", 7, 7),
    ("last-month", "2024-03-13", 29, 31),
])
def test_calendar_windows_follow_shared_date_and_compare_complete_days(slug, cutoff, current, prior):
    draft = compile_recipe("kpi_sparkline", {
        "template": "kpi-" + slug, "metric": {"label": "Total", "additive": True},
        "dataset_id": "days", "fields": [{"guid": "d", "title": "D"}, {"guid": "n", "title": "N"}],
        "row_fields": {"date": "d", "value": "n"}, "source_limit": 1600,
    })["draft"]
    records = [{"D": row["date"], "N": row["value"]} for row in daily("2023-01-01", "2026-03-01")]
    visible = runtime(draft, records=records, params={"as_of": [cutoff]})
    link = runtime(draft, records=records, params={"as_of": ["__interval_2022-01-01_" + cutoff]})
    assert visible["model"] == link["model"]
    data = visible["model"]
    assert (data["value"], data["previous"]) == (current, prior)
    assert data["current_period"] in visible["html"] and data["previous_period"] in visible["tip"]
    if slug in {"last-week", "wtd"}:
        assert "№01 2026" in data["current_period"]
    if slug == "last-week":
        assert "№52 2025" in data["previous_period"]


def test_calendar_missing_prior_does_not_turn_into_zero_or_a_growth_rate():
    bindings = {"template": "kpi-mtd", "metric": {"label": "Volume", "additive": True}}
    facts = daily("2026-04-01", "2026-04-03")
    facts[1]["value"] = 0
    result = runtime(compile_recipe("kpi_sparkline", {**bindings, "prepared_data": {"rows": facts}})["draft"])
    assert result["model"]["value"] == 2 and result["model"]["previous"] is None
    assert "Нет базы сравнения" in result["tip"]
    del facts[1]
    missing = runtime(compile_recipe("kpi_sparkline", {**bindings, "prepared_data": {"rows": facts}})["draft"])
    assert missing["model"]["state"] == "incomplete" and "Неполные данные" in missing["html"]


def test_shared_step_preserves_year_boundary_sums_and_iso_week_numbers():
    draft = compile_recipe("period_series", {
        "template": "area-chart", "date": {"aggregation": "sum"},
        "metric": {"label": "Volume", "additive": True},
        "prepared_data": {"rows": daily("2025-12-29", "2026-01-06")},
    })["draft"]
    days, weeks, months = [runtime(draft, params={"time_step": [step]}) for step in ["day", "week", "month"]]
    assert len(days["model"]["categories"]) == 9
    assert weeks["model"]["series"][0]["values"] == [7, 2]
    assert months["model"]["series"][0]["values"] == [3, 6]
    assert weeks["model"]["series"][0]["area"]
    assert "№01 2026" in weeks["tip"] and "29.12.25" in weeks["tip"] and "04.01.26" in weeks["tip"]
    cumulative = compile_recipe("period_series", {
        "template": "cumulative-line", "metric": {"label": "Total", "additive": True},
        "prepared_data": {"rows": [{"date": "2025-01-01", "value": 1}, {"date": "2025-01-02", "value": 0},
                                   {"date": "2025-01-03", "value": 3}]},
    })["draft"]
    assert runtime(cumulative)["model"]["series"][0]["values"] == [1, 1, 4]


@pytest.mark.parametrize("metric", [{"label": "Rate"}, {"unit": "%", "additive": True},
                                     {"aggregation": "avg", "additive": True}, {"additive": False}])
def test_reject_unknown_or_unreliable_resumming(metric):
    with pytest.raises(ValueError, match="additive"):
        compile_recipe("period_series", {"template": "line-chart", "metric": metric,
                                         "date": {"aggregation": "sum"}, "prepared_data": {"rows": []}})
    with pytest.raises(ValueError, match="additive"):
        compile_recipe("kpi_sparkline", {"template": "kpi-ytd", "metric": metric, "prepared_data": {"rows": []}})


def test_near_crossings_keep_each_actual_on_narrow_combo_and_show_signed_plan():
    rows = [{"date": f"2026-{i+1:02d}-01", "value": 1010.4 + 10*i, "target": 1011.6 + i * 10 - i % 2 * 4}
            for i in range(12)]
    draft = compile_recipe("period_series", {
        "template": "combo-time-series", "metric": {"label": "Amount", "unit": "млн ₽", "direction": "higher_is_better"},
        "prepared_data": {"rows": rows},
    })["draft"]
    for w in (310, 725, 1280):
        view = runtime(draft, focus="combo-bucket-0", width=w, height=302)
        labels = re.findall(r'<text[^>]*font-weight="600"[^>]*>([^<]+)</text>', view["html"])
        assert all(f"{1010+i*10:,}".replace(",", " ") in labels for i in range(12)), labels
        assert "1 010,4 млн ₽" in view["tip"]
        assert "Факт минус план −1,2 млн ₽" in view["tip"] and "--g-color-text-danger" in view["tip"]
    above = runtime(draft, focus="combo-bucket-1")
    assert "Факт минус план +2,8 млн ₽" in above["tip"] and "--g-color-text-positive" in above["tip"]
    assert above["raw"][1][-1] == 1010.4



def test_source_status_keeps_cutoff_separate_and_never_invents_load_time():
    rows = [
        {"source": "Sales <raw>", "kind": "load", "through": "2026-02-20",
         "updated_at": "2026-02-21T10:00:00Z", "internal": "unused"},
        {"source": "Plan", "kind": "file", "updated_at": "2026-02-20 09:31", "zone": "UTC"},
        {"source": "Catalog", "kind": "load", "updated_at": "2026-02-20 11:59"},
        {"source": "Prices", "through": "2026-01-01", "updated_at": "2026-01-02 06:44Z"},
        {"source": "Summary", "kind": "model", "updated_at": "2026-02-30T03:04Z"},
    ]
    view = runtime(compile_recipe("source_status", {
        "template": "source-status", "object_name": "Data freshness", "prepared_data": {"rows": rows}
    })["draft"])
    html = view["html"]
    assert "Sales &lt;raw&gt;" in html and "Данные по 2026-02-20" in html
    assert "2026-02-21 10:00:00Z" in html and "Файл изменен" in html and "2026-02-20 09:31 UTC" in html
    assert html.count("Нет времени обновления") == 3
    assert "11:59" not in html and "06:44" not in html and "03:04" not in html
    assert "unused" not in str(view["raw"])


def test_table_groups_repeated_dimensions_and_exports_all_facts():
    columns = [{"key": "a", "label": "Group"}, {"key": "b", "label": "Part"},
               {"key": "v", "label": "Cost", "kind": "delta", "direction": "lower_is_better"}]
    rows = [{"a": "G", "b": "One", "v": -1.5}, {"a": "G", "b": "Two", "v": 2.5}]
    bindings = {"template": "detail-table", "columns": columns, "object_name": "Details",
                "prepared_data": {"rows": rows}}
    view = runtime(compile_recipe("editor_table", bindings)["draft"])
    assert [c["group"] for c in view["native"]["head"]] == [True, False, False]
    a, b = [entry["cells"][2] for entry in view["native"]["rows"]]
    assert a["value"] == -1.5 and a["formattedValue"] == "−1,5" and "positive" in a["css"]["color"]
    assert b["formattedValue"] == "+2,5" and "danger" in b["css"]["color"]
    assert view["raw"][1:] == [["G", "One", -1.5], ["G", "Two", 2.5]]
    columns[0]["group"] = False
    assert not runtime(compile_recipe("editor_table", bindings)["draft"])["native"]["head"][0]["group"]


def test_heatmap_dataset_mapping_keeps_zeros_and_missing_cells():
    draft = compile_recipe("heatmap", {
        "template": "matrix-heatmap", "metric": {"label": "Output per day", "unit": "kg"},
        "dataset_id": "matrix", "fields": [{"guid": k, "title": k.upper()} for k in "rcv"],
        "row_fields": {"row": "r", "column": "c", "value": "v"},
    })["draft"]
    view = runtime(draft, records=[{"R": "Mon", "C": "Jan", "V": "0"}, {"R": "Tue", "C": "Feb", "V": "10"}])
    assert view["raw"][1:] == [["Mon", 0, None], ["Tue", None, 10]]
    assert "Output per day, 0–10 kg" in view["html"]
    assert "Чем насыщеннее цвет, тем выше значение" in view["html"]
    assert "Нет наблюдений" in view["html"]


def test_known_data_roles_are_required_and_transforms_are_for_data():
    base = {"metric": {"label": "Amount"}, "template": "bullet-actual-target",
            "fields": [{"guid": k, "title": k.upper()} for k in "abcd"], "dataset_id": "example"}
    for roles in ({"label": "a", "value": "b"}, {"label": "a", "value": "b", "target": "c", "other": "d"}):
        with pytest.raises(ValueError, match="row_fields"):
            compile_recipe("category_chart", {**base, "row_fields": roles})
    bindings = {"metric": {"label": "Amount"}, "template": "bullet-actual-target",
                "direct_source": {"kind": "api", "connection_id": "demo", "path": "/read"}}
    with pytest.raises(ValueError, match="prepare_js"):
        compile_recipe("category_chart", bindings)
    bindings["direct_source"]["prepare_js"] = "module.exports = {rows: []};"
    assert "apiConnectionId" in compile_recipe("category_chart", bindings)["draft"]["tabs"]["sources.js"]
    bindings["direct_source"]["prepare_js"] = "module.exports = Editor.generateHtml('data');"
    with pytest.raises(ValueError, match="prepare_js"):
        compile_recipe("category_chart", bindings)



def test_installed_guide_uses_public_template_names_and_compact_artifact(tmp_path):
    from datalens_dev_mcp.server import dl_authoring_defaults, dl_compile_recipe

    guide = (Path(__file__).parents[2] / "skills/datalens-editor/references/templates.md").read_text(encoding="utf-8")
    catalog = dl_authoring_defaults()["editor_templates"]
    for names in catalog.values():
        assert all(f"`{name}`" in guide for name in names)
    arguments = json.loads(guide.split("```json")[1].split("```")[0])
    compiled = dl_compile_recipe(**arguments, project_root=str(tmp_path), output_dir=str(tmp_path / "draft"))
    assert "tabs" not in compiled and "draft" not in compiled
    assert compiled["summary"]["template"] == "bullet-actual-target"
    assert compiled["summary"]["network_calls"] == compiled["summary"]["datalens_writes"] == 0
    for installation in ("yacloud", "enterprise"):
        report = validate_drafts([compiled["draft_reference"]], installation=installation)
        assert report["ok"], report["items"][0]["errors"]


def test_installed_metric_examples_render_the_claimed_shares_links_and_days(tmp_path):
    from datalens_dev_mcp.server import call_tool

    guide = Path(__file__).parents[2] / "skills/datalens-editor/references/metric-examples.md"
    body = guide.read_text(encoding="utf-8")
    from test_source_runtime_contracts import _run_sources

    drafts = []
    for i, sample in enumerate(body.split("```json\n")[1:]):
        args = json.loads(sample.split("```")[0])
        result = call_tool("dl_compile_recipe", dict(args, project_root=str(tmp_path),
                                                    output_dir=str(tmp_path / str(i))))
        assert not result["isError"], result["structuredContent"]
        ref = result["structuredContent"]["draft_reference"]
        assert not call_tool("dl_editor_validate", {"drafts": [ref]})["isError"]
        drafts.append(json.loads(Path(ref["artifact_path"]).read_text(encoding="utf-8")))
    contribution, table = runtime(drafts[0]), runtime(drafts[1])
    groups = drafts[2]
    assert "25,0%" in contribution["html"] and "50,0%" in contribution["html"]
    assert table["native"]["rows"][0]["cells"][0]["link"]["href"].endswith("/x%2Fy")
    assert table["native"]["head"][0]["markup"] == {
        "type": "url", "url": "https://example.org/catalog", "target": "_blank",
        "content": {"type": "text", "content": "Товар"},
    }
    assert "link" not in table["native"]["rows"][1]["cells"][0]
    assert table["raw"][1:] == [["Группа 1", -12], ["Группа 2", 6]]
    records = [{"Группа": k, "Объем": v} for k, v in zip("ABCD", (0, None, 2, 7))]
    for selection in ([], ["A", "B", "C"], ["missing"], []):
        query = _run_sources(groups["tabs"], {"group_filter": selection})
        assert query["limit"] == 4
        where = query["where"]
        assert where == ([{"column": "Группа", "type": "title", "operation": "IN", "values": selection}]
                         if selection else [])
        rows = [r for r in records if not where or r["Группа"] in where[0]["values"]]
        view = runtime(groups, records=rows)
        if len(rows) == 3:
            assert view["raw"][1:] == [["A", 0], ["B", None], ["C", 2]]
        else:
            assert "raw" not in view
            if rows:
                assert view["native"]["head"][0]["id"] == "notice"
            else:
                assert not view["native"]["rows"]
    adapter = body.split("```js\n")[1].split("```")[0]
    program = adapter + """
const check = require("node:assert/strict");
check.deepEqual(monthValues('[[2,4],[0,"12"]]', 29).slice(0,4), [null,0,null,12]);
check.equal(monthValues([[29],[7]], 29)[28], 7);
for(const value of [[[29],[7]], [[1,1],[1,2]], [[1,2],[1]], [[1],[false]], [[0],[1]], {}]) {
  check.throws(()=>monthValues(value, 28));
}
"""
    subprocess.run(["node", "-e", program], check=True)


def test_status_mapping_keeps_status_text_and_neutral_unknowns():
    sample = get_authoring_defaults(family="editor_table")["recipe_contract"]["templates"]["status-table"]
    sample["bindings"]["prepared_data"]["rows"].append({"region": "R", "state": "New", "total": 1})
    table = runtime(compile_recipe("editor_table", **sample)["draft"])["native"]
    cells = [row["cells"][1] for row in table["rows"]]
    assert "warning" in cells[0]["css"]["color"] and cells[0]["value"] == "В работе"
    assert "positive" in cells[1]["css"]["color"] and "danger" in cells[2]["css"]["color"]
    assert "color" not in cells[3]["css"] and cells[3]["value"] == "New"



def test_named_series_ignores_style_flags_from_the_data_transform():
    data = {"categories": ["2026-01-01", "2026-01-02"], "stacked": True, "banner": "Unused banner",
            "series": [{"name": "Fees", "type": "bar", "showPointLabels": False, "color": "#FF00FF",
                        "values": [10, 11]}]}
    draft = compile_recipe("period_series", {
        "template": "area-chart", "metric": {"label": "Fees"}, "prepared_data": data,
    })["draft"]
    result = runtime(draft)
    item = result["model"]["series"][0]
    assert item["type"] == "line" and item["area"]
    assert not result["model"].get("stacked") and "showPointLabels" not in item
    assert "#FF00FF" not in result["html"] and "Unused banner" not in result["html"]
    assert "<polygon" in result["html"] and ">11</text>" in result["html"]


def test_reusing_a_layout_never_reformats_the_packaged_renderer_or_reuses_the_data(tmp_path, monkeypatch):
    from datalens_dev_mcp.assets.recipes import renderer_source
    from datalens_dev_mcp.editor import formatting

    def make(metric, value):
        return compile_recipe("period_series", {
            "template": "line-chart", "metric": {"label": metric},
            "prepared_data": {"rows": [{"date": "2026-01-01", "value": value}]},
        }, output_dir=tmp_path / metric)

    first = make("Orders", 271)
    actual = formatting.jsbeautifier.beautify
    renderer = renderer_source("period_series_renderer.js")
    packaged = formatting.format_editor_source(renderer)
    work = []

    def count(source, *args, **kwargs):
        if source.startswith((renderer, packaged)) or "function prepareTime(" in source:
            work.append(len(source))
        return actual(source, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(formatting.jsbeautifier, "beautify", count)
        second = make("Quantity", 912)
        assert validate_drafts([{"artifact_path": second["files"]["draft.json"]}])["ok"]
    assert runtime(first["draft"])["model"]["series"][0]["values"] == [271]
    assert runtime(second["draft"])["model"]["series"][0]["values"] == [912]
    assert "Orders" not in second["draft"]["tabs"]["prepare.js"]
    assert not work, f"Reformatted an unchanged renderer during subsequent compile/validate: {work}"
    assert formatting.format_editor_payload(second["draft"], second["draft"]["object_type"]) == second["draft"]


def test_full_contract_is_delivered_once_and_example_is_usable_from_the_response(tmp_path):
    from datalens_dev_mcp.server import call_tool

    result = call_tool("dl_authoring_defaults", {"family": "period_series", "project_root": str(tmp_path)})
    info = result["structuredContent"]["recipe_contract"]
    example = info["templates"]["combo-time-series"]
    chart = call_tool("dl_compile_recipe", {"recipe_id": "period_series", **example, "output_dir": str(tmp_path)})
    ref = chart["structuredContent"]["draft_reference"]
    assert call_tool("dl_editor_validate", {"drafts": [ref]})["structuredContent"]["ok"]
    summary = json.loads(result["content"][0]["text"])
    assert summary.get("payload_location") == "structuredContent"
    assert "combo-time-series" in summary["editor_templates"]["period_series"]
    assert "bindings_schema" not in result["content"][0]["text"]
    assert "prepared_data" not in result["content"][0]["text"]
    # Unrelated families still deliver the original result in both channels.
    native = call_tool("dl_authoring_defaults", {"family": "categorical_bar"})
    assert "recipe_contract" in native["structuredContent"]
    assert json.loads(native["content"][0]["text"]) == native["structuredContent"]


def test_change_sign_follows_arithmetic_and_color_follows_metric_direction():
    rows = [
        {"label": "First", "value": 90, "target": 100, "previous": 75},
        {"label": "Next", "value": 105, "target": 100, "previous": 150},
        {"label": "New", "value": 20, "target": 20, "previous": 0},
    ]
    for direction, gain, loss in (("higher_is_better", "positive", "danger"),
                                  ("lower_is_better", "danger", "positive")):
        chart = compile_recipe("category_chart", {
            "template": "bullet-actual-target", "prepared_data": {"rows": rows},
            "metric": {"label": "Amount", "direction": direction, "unit": "т", "precision": 0},
        })["draft"]
        for index, expected in enumerate((
            (("−10 т", loss), ("+20,0%", gain)),
            (("+5 т", gain), ("−30,0%", loss)),
            (("0 т", "primary"), ("Нулевая база", "inherit")),
        )):
            result = runtime(chart, focus=f"datum-{index}")
            tip = result["tip"]
            assert result["raw"][1:] == [["First", 90, 100, 75], ["Next", 105, 100, 150], ["New", 20, 20, 0]]
            for label, (value, role) in zip(("К плану", "Изменение"), expected, strict=True):
                line = tip.split(f">{label}</span>")[1].split("</strong>")[0]
                assert line.endswith(">" + value) and role in line, (direction, index, line)
            assert "Infinity" not in tip and "NaN" not in tip


def test_funnel_keeps_input_order_and_uses_first_stage_for_every_share():
    def funnel(values):
        rows = [{"label": label, "value": value} for label, value in zip(("Open", "Check", "Close"), values)]
        draft = compile_recipe("category_chart", {
            "template": "funnel", "metric": {"label": "Count"}, "prepared_data": {"rows": rows},
        })["draft"]
        return runtime(draft, focus="datum-2")

    normal = funnel([80, 40, 10])
    assert [r["label"] for r in normal["model"]["rows"]] == ["Open", "Check", "Close"]
    assert [r["share"] for r in normal["model"]["rows"]] == ["100,0%", "50,0%", "12,5%"]
    assert "От первой ступени" in normal["tip"] and "12,5%" in normal["tip"]
    empty = funnel([0, 0, 0])
    assert all(r["share"] == "–" for r in empty["model"]["rows"])
    assert "0,0%" not in empty["tip"]


def test_installed_shared_control_example_through_public_tools(tmp_path):
    from datalens_dev_mcp.server import call_tool

    guide = Path(__file__).parents[2] / "skills/datalens-editor/references/templates.md"
    section = guide.read_text(encoding="utf-8").split("## One selector for two charts")[1]
    inputs = json.loads(section.split("```json")[1].split("```")[0])

    def compile_example(args):
        response = call_tool("dl_compile_recipe", {
            **args, "project_root": str(tmp_path), "output_dir": str(tmp_path / "all"),
        })["structuredContent"]
        assert response["ok"], response
        return response["draft_reference"]

    refs = [compile_example(item) for item in inputs]
    check = call_tool("dl_editor_validate", {"drafts": refs})["structuredContent"]
    assert check["ok"] and check["provider_writes"] == 0
    selector, first, second = [json.loads(Path(ref["artifact_path"]).read_bytes()) for ref in refs]
    assert runtime(selector)["native"]["controls"][0]["param"] == "grain"
    for params, expected in [
        ({}, [[7, 2], [11, 8]]),
        ({"grain": ["day"]}, [[4, 3, 2], [5, 6, 8]]),
        ({"grain": ["month"]}, [[9], [19]]),
        ({"grain": ["week"]}, [[7, 2], [11, 8]]),
    ]:
        actual = [runtime(chart, params=params)["model"]["series"][0]["values"] for chart in (first, second)]
        assert actual == expected, params
    inputs[-1]["bindings"]["date"]["default_step"] = "auto"
    original = refs.copy()
    refs[-1] = compile_example(inputs[-1])
    failed = call_tool("dl_editor_validate", {"drafts": refs})["structuredContent"]
    assert not failed["ok"] and failed["provider_writes"] == 0
    assert call_tool("dl_editor_validate", {"drafts": original})["structuredContent"]["ok"]
    assert any(issue["code"] == "selector_default_mismatch" and issue["path"].endswith("consumers/1")
               for issue in failed["items"][0]["errors"])


def test_picker_display_labels_leave_values_and_custom_captions_alone():
    steps = ["auto", "day", "week", "month", "quarter", "year"]
    picker = compile_recipe("selector", {"template": "time-step-selector", "options": steps,
                                         "consumers": ["sales", "volume"]})["draft"]
    control = runtime(picker)["native"]["controls"][0]
    assert [o["title"] for o in control["content"]] == ["Авто", "День", "Неделя", "Месяц", "Квартал", "Год"]
    assert [o["value"] for o in control["content"]] == steps
    assert picker["placement"]["consumers"] == ["sales", "volume"]
    days = {"template": "static-selector", "parameter": {"name": "day", "label": "Day", "default": "2024-02-29"},
            "options": ["2024-02-29", {"title": "Closing", "value": "2024-03-01"}], "consumers": ["sales"]}
    selector = compile_recipe("selector", days)["draft"]
    assert runtime(selector)["native"]["controls"][0]["content"] == [
        {"title": "29.02.2024", "value": "2024-02-29"}, {"title": "Closing", "value": "2024-03-01"}]
    english = compile_recipe("selector", days, presentation={"locale": "en"})["draft"]
    assert runtime(english)["native"]["controls"][0]["content"][0]["title"] == "2024-02-29"


def _bound(template, roles, **kwargs):
    types = {"date": "date", "value": "float", "target": "float"}
    return {"template": template, "dataset_id": "example", "metric": {"label": "Sales", "additive": True},
            "row_fields": {role: "id-" + role for role in roles},
            "fields": [{"title": role, "guid": "id-" + role,
                        "data_type": types.get(role, "string")} for role in roles], **kwargs}


def test_combo_preserves_measure_identity_when_the_heading_describes_the_question():
    spec = _bound("combo-time-series", ["date", "value", "target"])
    rows = [{"date": f"2025-{month:02}-01", "value": 1_000_000_000 + 10 * month, "target": 1_200_000_000 + month}
            for month in reversed(range(1, 13))]
    style = {"visible_title": {"text": "Where does the plan fall short?"},
             "color_plan": {"measures": {"id-value": "#228877", "id-target": "#883355"}}}
    draft = compile_recipe("period_series", spec, presentation=style)["draft"]
    result = runtime(draft, records=rows, width=560, height=322, focus="combo-bucket-11")
    actual, target = result["model"]["series"]
    assert (actual["name"], actual["color"], actual["role"]) == ("Sales", "#228877", "actual")
    assert (target["name"], target["color"], target["role"]) == ("План", "#883355", "target")
    assert actual["values"] == [r["value"] for r in reversed(rows)]
    assert target["values"] == [r["target"] for r in reversed(rows)]
    assert "1 000 000 120" in result["tip"] and "1 200 000 012" in result["tip"]
    assert int(re.search(r'<svg viewBox="0 0 (\d+)', result["html"])[1]) <= 560
    assert len(set(re.findall(r'data-id="combo-bucket-\d+"', result["html"]))) == 12

    def bar_labels(view):
        return re.findall(r'<text[^>]*font-weight="600"[^>]*>([^<]+)</text>', view["html"])

    assert "млрд" in result["html"] and "1" in bar_labels(result)
    # Full numbers remain available on request and still respect horizontal space.
    exact = compile_recipe("period_series", spec, presentation={
        **style, "labels": {"abbreviation": "none"}})["draft"]
    assert not bar_labels(runtime(exact, records=rows, width=560, height=322))
    assert "1 000 000 120" in bar_labels(runtime(exact, records=rows, width=1680, height=322))
    assert len(result["raw"]) > 12
    one = compile_recipe("period_series", {**spec, "date": {"series_label": "Net", "target_label": "Budget"}},
                         presentation={"labels": {"visible": False}})["draft"]
    assert [v["name"] for v in runtime(one, records=rows[:1])["model"]["series"]] == ["Net", "Budget"]
    assert not runtime(one, records=[])["model"]["series"]


def test_picker_warns_about_incompatible_calendar_interpretation_and_default():
    picker = compile_recipe("selector_group", {"template": "date-range-selector", "object_name": "Interval",
        "controls": [{"name": "start", "type": "range-datepicker", "param_to": "end", "label": "Period",
                      "default": ["2025-01-01"], "default_to": "2025-01-15"}],
        "consumers": ["period_series"], "prepared_data": {"rows": []}})["draft"]
    filters = [{"param_name": p, "operation": op, "field_guid": "id-date", "empty_selection": "all",
                "date_input": "project_calendar_date", "time_zone": "Europe/Moscow"}
               for p, op in (("start", "GTE"), ("end", "LTE"))]

    def codes():
        consumer = compile_recipe("period_series", _bound("line-chart", ["date", "value"], selectors=filters))["draft"]
        batch = validate_drafts([picker, consumer])
        assert batch["ok"], batch
        return {w["code"] for w in batch["items"][0]["warnings"]}

    expected = {"selector_range_default_mismatch", "selector_calendar_boundary_review"}
    assert expected <= codes()
    for field, value in zip(filters, ["2025-01-01", "2025-01-15"], strict=True):
        field.pop("time_zone")
        field.update(date_input="utc_calendar_date", default=[value])
    assert expected.isdisjoint(codes())


def test_ranked_dataset_rows_are_stable_across_filters_and_keep_the_source_override():
    grouped = _bound("grouped-bar", ["label", "value", "series"])
    rows = [{"label": label, "series": part, "value": amount} for label, part, amount in
            [("C", "y", 4), ("B", "y", 7), ("A", "x", 4), ("B", "x", 5), ("C", "x", 0)]]

    def model(spec, data=rows):
        draft = compile_recipe("category_chart", spec)["draft"]
        return runtime(draft, records=data)["model"]

    for template in ("grouped-bar", "stacked-100"):
        data = model({**grouped, "template": template})
        assert [(r["label"], r["series"]) for r in data["rows"]] == [
            ("B", "x"), ("B", "y"), ("A", "x"), ("C", "x"), ("C", "y")]
        assert [s["label"] for s in data["legend"]] == ["x", "y"]
        assert data["rows"] == model({**grouped, "template": template}, rows[::-1])["rows"]
        if template == "stacked-100":
            assert data["rows"][0]["percent"] == pytest.approx(5 / 12 * 100)
    assert [r["label"] for r in model({**grouped, "category_order": "source"})["rows"]] == list("CBABC")
    grouped["metric"].pop("additive")
    ranking = compile_recipe("category_chart", grouped)
    assert "category_order_review" in {w["code"] for w in ranking["warnings"]}
    assert [r["label"] for r in model(grouped)["rows"]] == list("ABBCC")
    grouped["metric"]["additive"] = False
    with pytest.raises(ValueError, match="additive"):
        model({**grouped, "category_order": "value_desc"})
    plain = _bound("horizontal-bar", ["label", "value"])
    unique = [{"label": k, "value": v} for k, v in [("Z", 2), ("A", 4), ("F", 0), ("C", None)]]
    assert [r["label"] for r in model(plain, unique)["rows"]] == list("AZFC")
    assert [r["label"] for r in model(_bound("bullet-actual-target", ["label", "value", "target"]),
                                      [{**r, "target": 5} for r in unique])["rows"]] == list("AZFC")
    assert [r["label"] for r in model({**plain, "sort": [{"field_guid": "id-label", "direction": "asc"}]},
                                      unique)["rows"]] == list("ZAFC")
    assert [r["label"] for r in model({**plain, "template": "funnel"}, unique[:3])["rows"]] == list("ZAF")


def test_static_examples_keep_meaning_and_readable_labels_at_widget_size():
    from datalens_dev_mcp.authoring.template_bindings import family_examples

    def example(recipe, name):
        return family_examples(recipe)[name]["bindings"]

    args = example("heatmap", "matrix-heatmap")
    heatmap = compile_recipe("heatmap", args, presentation={"visible_title": {"text": "Daily checks"}})["draft"]
    cells = runtime(heatmap)["html"]
    assert "Daily checks" not in cells and args["metric"]["label"] in cells
    assert heatmap["placement"]["source_kind"] == "prepared"
    flow = compile_recipe("sankey", {"template": "sankey", "metric": {"label": "Count"},
        "prepared_data": {"rows": [{"source": "A & B", "target": "Federal outlets", "value": 6_849_000}]}})["draft"]
    flow_view = runtime(flow, width=480)
    assert "A &amp; B" in flow_view["html"]
    assert re.search(r'white-space:nowrap[^>]*>6 849 000</span>', flow_view["html"])
    assert "6 849 000" in flow_view["tip"]
    columns = example("editor_table", "status-table")
    small = compile_recipe("editor_table", columns)["draft"]
    head = runtime(small)["native"]["head"]
    assert 300 <= sum(item["width"] for item in head) <= 370
    columns["columns"][0]["width"] = 200
    assert runtime(compile_recipe("editor_table", columns)["draft"])["native"]["head"][0]["width"] == 200
    numbers = example("comparison_matrix", "comparison-matrix")
    matrix = compile_recipe("comparison_matrix", numbers)["draft"]
    header = runtime(matrix, width=610)["html"].split('role="columnheader"')[2].split("</div>")[0]
    assert "Предыдущий" in header and int(re.search(r'height:(\d+)px', header)[1]) >= 44


def test_noncalendar_kpi_reserves_trend_space_and_names_the_comparison_base():
    args = {"template": "kpi-value-delta-sparkline", "metric": {"label": "Orders", "precision": 0},
            "prepared_data": {"value": 1015, "previous": 1000, "points": [
                {"date": "2025-01-01", "value": 7}, {"date": "2025-01-02", "value": 9}]}}
    result = compile_recipe("kpi_sparkline", args)
    assert result["draft"]["placement"]["suggested_height"] == 8
    assert "comparison_context_missing" in {w["code"] for w in result["warnings"]}
    assert "База сравнения" in runtime(result["draft"])["html"]
    args["prepared_data"]["previous_period"] = "План за год"
    result = compile_recipe("kpi_sparkline", args, presentation={"geometry": {"height": 6}})
    assert result["draft"]["placement"]["suggested_height"] == 6
    assert "comparison_context_missing" not in {w["code"] for w in result["warnings"]}
    view = runtime(result["draft"], width=270, height=104, focus="kpi-previous")
    assert "План за год" in view["tip"] and "Предыдущий" not in view["tip"]
    html = view["html"]
    assert "План за год" in html and "+1,5%" in html
    assert int(re.search(r'<svg width="\d+" height="(\d+)"', html)[1]) >= 18
    compact = compile_recipe("kpi_sparkline", args, presentation={"labels": {"percent_precision": 2}})["draft"]
    assert "+1,50%" in runtime(compact)["html"]
