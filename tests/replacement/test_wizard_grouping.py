"""Closed grouping choices must preserve grain and never guess an unlisted source."""

from copy import deepcopy

import pytest
from sqlglot import exp, parse_one
from test_wizard_projection import draft

from datalens_dev_mcp.authoring.artifacts import resolve_artifact
from datalens_dev_mcp.authoring.validation import validate_drafts


def example():
    entry = draft()
    spec = entry["dataset"]
    spec["parameters"].append({"guid": "mode", "name": "mode", "type": "string", "default": "area"})
    spec["fields"].append(
        {
            "guid": "display",
            "title": "Display",
            "kind": "dimension",
            "cast": "string",
            "formula": "CASE [mode] WHEN 'area' THEN STR([Area]) WHEN 'owner' THEN STR([Owner]) ELSE 'All' END",
        }
    )
    return entry


def prepare(path, original, values=None):
    previous = deepcopy(original)
    result = validate_drafts(
        [original],
        installation="enterprise",
        prepare_queries=True,
        output_dir=str(path),
        wizard_groupings={"mode": values or ["area", "owner", "none"]},
    )
    assert original == previous and result["ok"] and not result["provider_writes"]
    (item,) = result["items"]
    candidate = resolve_artifact(item["draft_reference"])
    assert validate_drafts([candidate], installation="enterprise")["ok"]
    return item, candidate["dataset"]


def test_one_lookup_for_the_chosen_label(tmp_path):
    item, ds = prepare(tmp_path, example())
    assert item["query_preparation"]["dynamic_groupings"] == 1
    assert ds["parameters"][-1]["value_constraint"] == {"type": "regex", "pattern": "^(area|owner|none)$"}
    assert ds["parameters"][-1]["template_enabled"]
    assert len(ds["relations"]) == 3 and not any(r["required"] for r in ds["relations"])
    fields = {f["guid"]: f for f in ds["fields"]}
    assert "Area" not in fields["display"]["formula"]
    assert "Owner" not in fields["display"]["formula"]
    assert "IFNULL(" in fields["display"]["formula"]
    assert fields["a"]["formula"] != fields["b"]["formula"]
    assert fields["caption"]["formula"] == 'IFNULL([Area], "N/A")'
    root, _, _, lookup = [s["parameters"]["subsql"] for s in ds["sources"]]
    assert "{{mode}}" in root and "{{mode}}" in lookup and "{{start_day}}" in root
    assert all(table in lookup for table in ("demo.areas", "demo.owners"))
    assert "'All'" in root


@pytest.mark.parametrize("name", ["NULL", "true"])
def test_reserved_identifier_keeps_its_column_in_both_branches(tmp_path, name):
    doc = example()
    ds = doc["dataset"]
    ds["fields"][1]["source"] = name
    params = ds["source"]["parameters"]
    params["subsql"] = params["subsql"].replace("AS area,", f"AS `{name}`,")
    item, prepared = prepare(tmp_path, doc)
    assert item["query_preparation"]["dynamic_groupings"] == 1
    root, _, _, lookup = [s["parameters"]["subsql"].replace("{{mode}}", "area") for s in prepared["sources"]]
    # A literal here would silently change the result on matched or missing keys.
    master = parse_one(root, read="clickhouse")
    choices = parse_one(lookup, read="clickhouse")
    (arm,) = [cte.this for cte in choices.ctes if cte.alias.endswith("_src_area")]
    (label,) = [col.this for col in arm.selects if col.alias == "dl_choice_1"]
    (fallback,) = [cte.this for cte in master.ctes if cte.alias.endswith("_area") and cte.this.name == name]
    for node in (label, fallback):
        assert isinstance(node, exp.Column) and node.name == name and node.this.quoted


@pytest.mark.parametrize("issue", ["domain", "duplicate", "nested", "shadow", "unlisted", "template", "collision"])
def test_no_dynamic_join_without_a_total_unambiguous_binding(tmp_path, issue):
    doc = example()
    ds = doc["dataset"]
    values = ["area", "owner", "none"]
    if issue == "domain":
        values[0] = "other"
    if issue == "duplicate":
        values.append("none")
    if issue == "nested":
        ds["fields"][-1]["formula"] = ds["fields"][-1]["formula"].replace("[Owner]", "[Caption]")
    if issue == "shadow":
        ds["fields"][-1]["formula"] = ds["fields"][-1]["formula"].replace("'owner'", "'area'")
    if issue == "unlisted":
        values.remove("owner")
    if issue == "template":
        values[-1] = "{{next}}"
    if issue == "collision":
        ds["fields"][-1]["guid"] = "dl_choice_1"
    item, result = prepare(tmp_path, doc, values)
    assert item["query_preparation"]["dynamic_groupings"] == 0
    assert "shared_root" not in item["selector_projection"]
    assert not any(w["code"] == "wizard_shared_source_cost" for w in item["warnings"])
    assert result["parameters"] == ds["parameters"]
    assert result["fields"][4] == ds["fields"][4]
    assert len(result["relations"]) == 2


def bundle(site):
    from test_wizard_projection import native
    from test_wizard_roundtrip import _data

    dataset = native()
    ds = dataset["snapshot"]["dataset"]
    ds["template_enabled"] = True
    sql = ds["sources"][0]["parameters"]
    sql["subsql"] = sql["subsql"].replace("f.units AS units", "f.units AS units, f.day AS date_column")
    ds["sources"][0]["raw_schema"].append({"name": "date_column", "native_type": {"name": "date"}, "user_type": "date"})
    schema = ds["result_schema"]
    schema.append(
        {
            "guid": "dates",
            "title": "Date",
            "initial_data_type": "date",
            "source": "date_column",
            "cast": "date",
            "data_type": "date",
            "type": "DIMENSION",
            "aggregation": "none",
            "calc_mode": "direct",
            "avatar_id": "base",
            "hidden": False,
        }
    )
    for name, value in (("mode", "area"), ("step", "day"), ("unused", "keep"), ("in_sql", "2024-01-01")):
        template = name == "in_sql"
        kind = "date" if template else "string"
        schema.append(
            {
                "guid": name,
                "title": "start_day" if template else name,
                "cast": kind,
                "data_type": kind,
                "initial_data_type": kind,
                "type": "DIMENSION",
                "calc_mode": "parameter",
                "valid": True,
                "hidden": False,
                "default_value": value,
                "template_enabled": template,
            }
        )
    start = (
        "CASE [step] WHEN 'month' THEN DATETRUNC([Date], 'month') "
        "WHEN 'week' THEN DATETRUNC([Date], 'week') ELSE [Date] END"
    )
    edge = (
        "CASE [step] WHEN 'week' THEN DATEADD(DATEADD([First], 'day', 7), 'day', -1) "
        "WHEN 'month' THEN DATEADD(DATEADD([First], 'month', 1), 'day', -1) ELSE [Date] END"
    )
    group = "CASE [mode] WHEN 'area' THEN [Area] ELSE STR([Owner]) END"
    fields = [
        {"guid": guid, "title": title, "formula": formula, "data_type": kind, "type": "DIMENSION"}
        for guid, title, formula, kind in (
            ("begin", "First", start, "date"),
            ("end", "Last", edge, "date"),
            ("label", "Label", group, "string"),
        )
    ]
    chart = {
        "name": "Weekly",
        "client_ref": "chart",
        "object_type": "wizard_chart",
        "dataset_fields": schema,
        "wizard": {
            "dataset_id": "template",
            "visualization": "line",
            "roles": {"x": ["end"], "y": ["units"], "colors": ["label"]},
            "local_fields": fields,
        },
    }
    chart["wizard"]["expected_sources"] = _data(site, chart)["sources"]
    return dataset, chart


def project(site, folder, docs, **domains):
    original = deepcopy(docs)
    result = site.invoke(
        "editor_validate",
        drafts=list(docs),
        output_dir=str(folder),
        prepare_queries=True,
        wizard_groupings={"mode": ["area", "owner"], "step": ["day", "week", "month"], **domains},
    )
    assert result["ok"], [item["errors"] for item in result["items"]]
    assert not site.calls and docs == original
    return result["items"]


def two_imports():
    from test_wizard_projection import native

    left = native()
    right = native()
    right["client_ref"] = "other"
    # The same original schema and titles lead to different lookup bindings.
    sql = right["snapshot"]["dataset"]["sources"][0]["parameters"]
    sql["subsql"] = sql["subsql"].replace(" AS area,", " AS owner,").replace(" AS owner\n", " AS area\n")

    def table(ref, source):
        return {
            "object_type": "wizard_chart",
            "client_ref": ref,
            "name": "Summary",
            "dataset_fields": deepcopy(source["snapshot"]["dataset"]["result_schema"]),
            "wizard": {
                "dataset_id": {"$object_ref": source["client_ref"]},
                "visualization": "flat_table",
                "roles": {"columns": ["a", "units"]},
            },
        }

    return [left, table("second", right), table("first", left), right, table("another", left)]


def test_project_each_import_with_only_its_referenced_charts(enterprise_26_10, tmp_path):
    from test_wizard_roundtrip import _data

    from datalens_dev_mcp.dashboard.composition import bind_object_references

    site = enterprise_26_10
    docs = two_imports()
    before = deepcopy(docs)
    result = site.invoke("editor_validate", drafts=docs, output_dir=str(tmp_path), prepare_queries=True)
    assert result["ok"] and docs == before and not result["provider_writes"]
    items = {item["client_ref"]: item for item in result["items"]}
    assert items["copy"]["query_preparation"]["matched_charts"] == 2
    assert items["other"]["query_preparation"]["matched_charts"] == 1
    refs = [item["draft_reference"] for item in result["items"]]
    assert site.invoke("editor_validate", drafts=refs)["ok"]
    prepared = {ref: resolve_artifact(item["draft_reference"]) for ref, item in items.items()}
    ids = {"copy": "verified-a", "other": "verified-b"}
    fields = {ref: prepared[ref]["snapshot"]["dataset"]["result_schema"] for ref in ids}
    assert fields["copy"] != fields["other"]
    for chart, source in (("first", "copy"), ("another", "copy"), ("second", "other")):
        assert prepared[chart]["dataset_fields"] == fields[source]
        bound = bind_object_references(prepared[chart], ids)
        assert _data(site, bound)["sources"]["datasetsIds"] == [ids[source]]
    assert not site.calls


def test_shared_sql_review_can_keep_the_original_query(enterprise_26_10, tmp_path):
    dataset, _, first, _, second = two_imports()
    first["wizard"]["table"] = {"totals": True, "pagination": True, "page_size": 50}
    params = dataset["snapshot"]["dataset"]["sources"][0]["parameters"]
    # Full joins cannot be made optional. Two charts still share this source.
    params["subsql"] = params["subsql"].replace("demo.owners", "demo.sales").replace("LEFT JOIN", "FULL JOIN")
    site = enterprise_26_10

    def inspect(*docs):
        result = site.invoke("editor_validate", drafts=list(docs), output_dir=str(tmp_path), prepare_queries=True)
        assert result["ok"] and not result["provider_writes"] and not site.calls
        assert all("draft_reference" not in item and "trial_reference" not in item for item in result["items"])
        return result["items"][0]

    single = inspect(dataset, first)
    assert "shared_query" not in single["selector_projection"]
    shared = inspect(dataset, first, second)
    assert shared["selector_projection"]["shared_query"] == {
        "repeated_tables": 1, "charts": 2, "tables_with_totals": 1
    }
    assert "wizard_repeated_table" in {warning["code"] for warning in shared["warnings"]}
    params["subsql"] = params["subsql"].replace("FROM demo.sales GROUP", "FROM other.sales GROUP")
    assert "shared_query" not in inspect(dataset, first, second)["selector_projection"]


def test_dashboard_review_is_scoped_to_the_default_views_and_visible_lists(enterprise_26_10, tmp_path):
    site = enterprise_26_10
    docs = two_imports()
    docs[2]["wizard"]["table"] = {"totals": True}
    docs[1]["wizard"]["table"] = {"totals": True}
    group = {"kind": "selector_group", "item_id": "selectors", "at": [0, 0, 36], "show_on_tabs": "all",
             "members": [
                 {"item_id": "area", "title": "Area", "dataset_id": {"$object_ref": "copy"},
                  "field": {"guid": "a", "title": "Area", "type": "DIMENSION", "data_type": "string"}},
                 {"item_id": "pick", "title": "Choice", "param_name": "mode", "options": ["A", "B"]},
             ]}
    views = [{"title": "Other", "chart_id": {"$object_ref": "second"}, "order": 1},
             {"title": "Main", "chart_id": {"$object_ref": "first"}, "main": True}]
    dashboard = {"object_type": "dashboard", "client_ref": "page", "name": "Sales", "dashboard": {
        "tabs": [
            {"title": "Summary", "tab_id": "summary", "items": [
                group,
                {"kind": "chart_group", "charts": views, "at": [0, 4, 12, 6]},
                {"kind": "chart", "title": "Side", "chart_id": {"$object_ref": "another"}, "at": [12, 4, 12, 6]},
                # A saved ID equal to a client_ref must not join the batch by accident.
                {"kind": "chart", "title": "Saved", "chart_id": "first", "at": [24, 4, 12, 6]},
            ]},
            {"title": "Detail", "tab_id": "detail", "items": [
                {"kind": "chart_group", "charts": [dict(views[0], order=2), dict(views[1], main=False, order=1)],
                 "at": [0, 4, 36, 6]},
            ]},
        ],
    }}
    docs.append(dashboard)
    before = deepcopy(docs)
    assert "query_preparation" not in site.invoke("editor_validate", drafts=docs)["items"][-1]

    def inspect():
        report = site.invoke("editor_validate", drafts=docs, output_dir=str(tmp_path), prepare_queries=True)
        assert report["ok"] and not report["provider_writes"] and not site.calls, report["items"][-1]["errors"]
        page = report["items"][-1]
        assert "draft_reference" not in page
        assert [w["code"] for w in page["warnings"]].count("wizard_shared_tab") == 1
        return page["query_preparation"]["tab_workload"]

    summary, detail = inspect()
    assert docs == before
    assert (summary["default_views"], summary["alternate_views"], summary["unresolved_views"]) == (3, 1, 1)
    assert summary["shared_datasets"] == [
        {"dataset_index": 0, "wizard_views": 2, "tables_with_totals": 1, "dataset_lists": 1}
    ]
    assert detail["shared_datasets"] == [
        {"dataset_index": 0, "wizard_views": 1, "tables_with_totals": 1, "dataset_lists": 1}
    ]
    group["show_on_tabs"] = "current"
    summary, detail = inspect()
    assert summary["dataset_lists"] == 1 and detail["dataset_lists"] == 0 and not detail["shared_datasets"]
    # A saved Dataset can be counted by exact identity without matching it to a draft.
    for chart in (docs[2], docs[4]):
        chart["wizard"]["dataset_id"] = "private-source"
    group["members"][0]["dataset_id"] = "private-source"
    group["show_on_tabs"] = ["detail"]
    summary, detail = inspect()
    assert summary["dataset_lists"] == 0 and summary["wizard_views"] == 2
    assert detail["dataset_lists"] == 1 and detail["wizard_views"] == 1
    assert detail["shared_datasets"] == [
        {"dataset_index": None, "first_chart_index": 2, "wizard_views": 1, "tables_with_totals": 1, "dataset_lists": 1}
    ]
    assert "private-source" not in str((summary, detail))


@pytest.mark.parametrize("issue", ["external_id", "not_a_dataset", "incomplete_schema"])
def test_never_prepare_a_partial_group_of_consumers(enterprise_26_10, tmp_path, issue):
    docs = two_imports()
    if issue == "external_id":
        docs[-1]["wizard"]["dataset_id"] = docs[0]["snapshot"]["id"]
    elif issue == "not_a_dataset":
        docs[-1]["wizard"]["dataset_id"] = {"$object_ref": "first"}
    else:
        docs[-1]["dataset_fields"].pop()
    result = enterprise_26_10.invoke("editor_validate", drafts=docs, output_dir=str(tmp_path), prepare_queries=True)
    assert result["ok"] and not enterprise_26_10.calls
    items = {item["client_ref"]: item for item in result["items"]}
    assert items["copy"]["query_preparation"]["matched_charts"] == 0
    assert all("draft_reference" not in items[ref] for ref in ("first", "another"))
    # Only an explicit Dataset reference isolates a mismatch to one import.
    assert ("draft_reference" in items["second"]) == (issue == "incomplete_schema")


def test_time_pair_is_scoped_to_one_chart_and_rechecked_on_the_wire(enterprise_26_10, tmp_path):
    from test_wizard_roundtrip import _data

    site = enterprise_26_10
    docs = bundle(site)
    dataset, chart = project(site, tmp_path, docs)
    assert dataset["query_preparation"] == {"dynamic_groupings": 1, "time_groupings": 1, "matched_charts": 1}
    assert chart["query_preparation"] == {"dynamic_fields": 1, "date_boundaries": 2, "parameter_updates_removed": 1}
    result = resolve_artifact(chart["draft_reference"])
    ds = resolve_artifact(dataset["draft_reference"])["snapshot"]["dataset"]
    assert result["dataset_fields"] == ds["result_schema"]
    root = ds["sources"][0]["parameters"]["subsql"]
    assert "{{step}}" in root and "INTERVAL 1 week" in root and "toIntervalMonth(1)" in root
    assert _data(site, result)["sources"] == result["wizard"]["expected_sources"]
    updates = [x["field"] for x in result["wizard"]["expected_sources"]["updates"]]
    assert {v["guid"] for v in updates} == {"mode", "step", "in_sql", "begin", "end", "label"}
    assert [f["guid"] for f in result["wizard"]["local_fields"]] == ["begin", "end", "label"]
    assert all(f["formula"].startswith("[dl_input_") for f in updates if f["guid"] in {"begin", "end"})
    assert result["wizard"]["roles"] == docs[1]["wizard"]["roles"]


def test_an_inactive_grouping_stays_constant_before_aggregation(enterprise_26_10, tmp_path):
    from test_wizard_roundtrip import _data

    site = enterprise_26_10
    dataset, chart = bundle(site)
    table = chart["wizard"]
    label = table["local_fields"][-1]
    label["formula"] = "CASE [mode] WHEN 'area' THEN [Area] WHEN 'owner' THEN STR([Owner]) ELSE 'All' END"
    table.pop("expected_sources")
    table["expected_sources"] = _data(site, chart)["sources"]
    root, item = project(site, tmp_path / "inactive", (dataset, chart), mode=["none", "owner", "area"])
    prepared = resolve_artifact(item["draft_reference"])
    result = prepared["wizard"]["local_fields"][-1]
    assert result["formula"].startswith("CASE [mode] WHEN 'none' THEN 'All' ELSE IFNULL([dl_input_")
    assert result["formula"].endswith(") END")
    assert _data(site, prepared)["sources"] == prepared["wizard"]["expected_sources"]
    assert root["query_preparation"]["dynamic_groupings"] == 1

    # A literal fallback outside the closed domain is unreachable.
    _, reachable = project(site, tmp_path / "all_active", (dataset, chart))
    selected = resolve_artifact(reachable["draft_reference"])["wizard"]["local_fields"][-1]
    assert selected["formula"].startswith("IFNULL(")
    assert "All" not in selected["formula"]


def test_multiple_disabled_choices_keep_their_own_labels(enterprise_26_10, tmp_path):
    from test_wizard_roundtrip import _data

    site = enterprise_26_10
    dataset, chart = bundle(site)
    table = chart["wizard"]
    table["local_fields"][-1]["formula"] = (
        "CASE [mode] WHEN 'skip' THEN 'Summary' WHEN 'owner' THEN STR([Owner]) ELSE 'All' END"
    )
    table.pop("expected_sources")
    table["expected_sources"] = _data(site, chart)["sources"]
    _, item = project(site, tmp_path, (dataset, chart), mode=["skip", "owner", "area", "off"])
    prepared = resolve_artifact(item["draft_reference"])
    formula = prepared["wizard"]["local_fields"][-1]["formula"]
    assert formula.startswith(
        "CASE [mode] WHEN 'skip' THEN 'Summary' WHEN 'area' THEN 'All' WHEN 'off' THEN 'All' ELSE IFNULL("
    )
    assert _data(site, prepared)["sources"] == prepared["wizard"]["expected_sources"]


def test_remaining_key_filter_is_reported_and_never_narrowed(tmp_path):
    from test_wizard_projection import SQL

    condition = "WHERE code IN (SELECT area_id FROM demo.sales WHERE day >= toDate('{{start_day}}'))"
    spec = draft(SQL.replace("demo.areas GROUP", f"demo.areas {condition} GROUP"))
    entries = []
    static_source = draft(SQL.replace("demo.areas GROUP", "demo.areas WHERE code IN ('a', 'b') GROUP"))
    for label, source in (("keyset", spec), ("plain", draft()), ("static", static_source)):
        result = validate_drafts(
            [source], installation="enterprise", prepare_queries=True, output_dir=str(tmp_path / label)
        )
        assert result["ok"] and not result["provider_writes"]
        (item,) = result["items"]
        entries.append(item)
        assert sum(w["code"] == "wizard_lookup_key_filter" for w in item["warnings"]) == int(label == "keyset")
    flagged, plain, static = entries
    assert flagged["selector_projection"]["retained_key_joins"] == 1
    assert all("retained_key_joins" not in row["selector_projection"] for row in (plain, static))
    candidate = resolve_artifact(flagged["draft_reference"])["dataset"]
    assert len(candidate["relations"]) == 1
    root = candidate["sources"][0]["parameters"]["subsql"]
    assert condition in root and "demo.owners" not in root


def test_grouping_reports_cost_for_consumers_that_do_not_use_it(enterprise_26_10, tmp_path):
    site = enterprise_26_10
    dataset, chart = bundle(site)
    ordinary = deepcopy(chart)
    ordinary["client_ref"] += "_other"
    spec = ordinary["wizard"]
    spec.pop("expected_sources")
    spec["local_fields"] = []
    spec["roles"] = {"x": ["dates"], "y": ["units"]}
    base = site.invoke("editor_validate", drafts=[dataset], output_dir=str(tmp_path / "base"), project_selectors=True)
    (lean,) = base["items"]
    candidate, changed, other = project(site, tmp_path, (dataset, chart, ordinary))

    def size(item):
        ds = resolve_artifact(item["draft_reference"])["snapshot"]["dataset"]
        return len(ds["sources"][0]["parameters"]["subsql"].encode("utf-8"))

    assert size(lean) < size(candidate)
    assert candidate["selector_projection"]["shared_root"] == {
        "lookup_only_bytes": size(lean),
        "prepared_bytes": size(candidate),
        "charts_without_grouping_rewrite": 1,
    }
    assert changed["query_preparation"]["date_boundaries"] == 2
    assert other["query_preparation"]["dynamic_fields"] == 0
    assert candidate["selector_projection"]["grouping_consumers"] == {"mode": ["chart"], "step": ["chart"]}
    for item, n in ((candidate, 1), (lean, 0), (changed, 0), (other, 0)):
        assert sum(w["code"] == "wizard_shared_source_cost" for w in item["warnings"]) == n


def test_consumers_include_private_calculations_and_exclude_source_parameters(enterprise_26_10, tmp_path):
    site = enterprise_26_10
    dataset, chart = bundle(site)
    detail = deepcopy(chart)
    detail["client_ref"] = "detail"
    spec = detail["wizard"]
    spec.pop("expected_sources")
    spec["local_fields"] = [
        {"guid": "helper", "title": "Helper", "type": "DIMENSION", "data_type": "string",
         "formula": """IF([mode] = 'owner', [Owner], "[step]")"""},
    ]
    spec["roles"] = {"x": ["dates"], "y": ["units"]}
    plain = deepcopy(detail)
    plain["client_ref"] = "plain"
    plain["wizard"]["local_fields"] = []
    root, *_ = project(site, tmp_path, (dataset, chart, detail, plain), in_sql=["2024-01-01", "2024-01-02"])
    assert root["selector_projection"]["grouping_consumers"] == {"mode": ["chart", "detail"], "step": ["chart"]}


def test_two_scoped_breakdowns_can_be_compared_on_the_same_dataset(enterprise_26_10, tmp_path):
    from test_wizard_roundtrip import _data

    site = enterprise_26_10
    dataset, chart = bundle(site)
    fields = chart["dataset_fields"]
    mode = next(f for f in fields if f["guid"] == "mode")
    fields.append(dict(mode, guid="split", title="split", default_value="owner"))
    table = chart["wizard"]
    table.pop("expected_sources")
    table.update(visualization="flat_table", table={"page_size": 10, "pagination": True, "totals": True})
    label = table["local_fields"][-1]
    split = dict(label, guid="second", title="Second", formula=label["formula"].replace("[mode]", "[split]"))
    table["local_fields"].extend([
        split,
        {"guid": "base", "title": "Base", "type": "MEASURE", "data_type": "integer",
         "formula": "SUM([Units] EXCLUDE [Label])"},
    ])
    table["roles"] = {"columns": ["end", "label", "second", "base"]}
    table["expected_sources"] = _data(site, chart)["sources"]
    fields = dataset["snapshot"]["dataset"]["result_schema"]
    assert fields == chart["dataset_fields"]
    root, item = project(site, tmp_path / "active", (dataset, chart), split=["owner", "area"])
    main = resolve_artifact(item["draft_reference"])
    trial = resolve_artifact(item["trial_reference"])
    assert main["dataset_fields"] == trial["dataset_fields"] == resolve_artifact(root["draft_reference"])["snapshot"]["dataset"]["result_schema"]
    assert main["wizard"]["local_fields"][2:4] != [label, split]
    assert trial["wizard"]["local_fields"] == main["wizard"]["local_fields"][:2] + table["local_fields"][2:]
    assert trial["wizard"]["local_fields"][:2] != table["local_fields"][:2]
    assert trial["wizard"]["roles"] == table["roles"] and trial["wizard"]["table"] == table["table"]
    for doc in (main, trial):
        assert _data(site, doc)["sources"] == doc["wizard"]["expected_sources"]
    table.pop("expected_sources")
    table["roles"]["columns"].remove("second")
    _, single = project(site, tmp_path / "hidden", (dataset, chart), split=["owner", "area"])
    assert "trial_reference" not in single
    table["roles"]["columns"].append("second")
    split["formula"] = label["formula"]
    _, duplicate = project(site, tmp_path / "repeated", (dataset, chart), split=["owner", "area"])
    assert "trial_reference" not in duplicate


@pytest.mark.parametrize("scope", [
    "SUM([Units] TOTAL)", "SUM([Units] EXCLUDE [Label])", "lag ([Units], 1)", "RSUM([Units])", "MSUM([Units], 2)",
])
def test_grouped_scope_can_fetch_more_than_the_page(enterprise_26_10, tmp_path, scope):
    site = enterprise_26_10
    dataset, chart = bundle(site)
    table = chart["wizard"]
    table.pop("expected_sources")
    table.update(visualization="flat_table", table={"page_size": 10, "pagination": True, "totals": False})
    table["local_fields"].extend([
        {"guid": "base", "title": "Base", "type": "MEASURE", "data_type": "integer", "formula": scope},
        {"guid": "ratio", "title": "Ratio", "type": "MEASURE", "data_type": "float",
         "formula": "FDIV_SAFE([Units], [Base])"},
    ])
    table["roles"] = {"columns": ["label", "ratio"]}
    _, flagged = project(site, tmp_path / "active", (dataset, chart))
    (issue,) = [w for w in flagged["warnings"] if w["code"] == "wizard_grouping_result_size"]
    assert issue["path"] == "drafts/1/wizard/roles"
    result = resolve_artifact(flagged["draft_reference"])["wizard"]
    assert result["table"] == table["table"] and result["roles"] == table["roles"]
    assert result["local_fields"][-2:] == table["local_fields"][-2:] and "filters" not in result

    # A hidden unused calculation must not warn. A measure used only for sorting still participates.
    table["roles"] = {"columns": ["label", "units"]}
    _, unused = project(site, tmp_path / "unused", (dataset, chart))
    assert not any(w["code"] == "wizard_grouping_result_size" for w in unused["warnings"])
    table["sort"] = [{"field_guid": "ratio", "direction": "desc"}]
    _, ordered = project(site, tmp_path / "ordered", (dataset, chart))
    assert any(w["code"] == "wizard_grouping_result_size" for w in ordered["warnings"])
    table["roles"] = {"columns": ["dates", "ratio"]}
    _, fixed = project(site, tmp_path / "fixed", (dataset, chart))
    assert not any(w["code"] == "wizard_grouping_result_size" for w in fixed["warnings"])


def test_hidden_rank_filter_may_fetch_all_groups_before_the_top_ten(enterprise_26_10, tmp_path):
    dataset, chart = bundle(enterprise_26_10)
    spec = chart["wizard"]
    spec.pop("expected_sources")
    spec.update(visualization="bar", roles={"x": ["units"], "y": ["label"], "labels": ["units"]})
    rank = {"guid": "rank", "title": "Position", "type": "MEASURE", "data_type": "integer",
            "formula": 'RANK_UNIQUE([Units], "desc")'}
    spec["local_fields"].append(rank)
    _, unused = project(enterprise_26_10, tmp_path / "unused", (dataset, chart))
    assert not any(w["code"] == "wizard_grouping_result_size" for w in unused["warnings"])

    spec["filters"] = [{"field_guid": "rank", "operation": "LT", "values": ["11"]}]
    _, item = project(enterprise_26_10, tmp_path / "filtered", (dataset, chart))
    assert sum(w["code"] == "wizard_grouping_result_size" for w in item["warnings"]) == 1
    result = resolve_artifact(item["draft_reference"])["wizard"]
    assert result["filters"] == spec["filters"] and result["local_fields"][-1] == rank
    assert result["roles"] == spec["roles"]


def test_scope_words_in_data_are_not_aggregation_modifiers(enterprise_26_10, tmp_path):
    dataset, chart = bundle(enterprise_26_10)
    spec = chart["wizard"]
    spec.pop("expected_sources")
    spec["local_fields"].append(
        {"guid": "n", "title": "Count", "type": "MEASURE", "data_type": "integer",
         "formula": "SUM(IF([Area] = 'TOTAL RANK_UNIQUE( RSUM( LAG(', 1, 0)) /* EXCLUDE [Owner] */"}
    )
    spec["roles"]["y"] = ["n"]
    _, item = project(enterprise_26_10, tmp_path, (dataset, chart))
    assert item["query_preparation"]["dynamic_fields"] == 1
    assert not any(w["code"] == "wizard_grouping_result_size" for w in item["warnings"])


def test_unmatched_interval_and_dependencies_in_hidden_local_fields(enterprise_26_10, tmp_path):
    from test_wizard_roundtrip import _data

    site = enterprise_26_10
    docs = bundle(site)
    spec = docs[1]["wizard"]
    spec.pop("expected_sources")
    end = spec["local_fields"][1]
    end["formula"] = end["formula"].replace("7)", "6)")
    spec["local_fields"].append(
        {
            "title": "Hidden",
            "guid": "hidden",
            "type": "DIMENSION",
            "data_type": "string",
            "formula": "IF([unused] = 'keep', [Area], [Owner])",
        }
    )
    spec["expected_sources"] = _data(site, docs[1])["sources"]
    dataset, chart = project(site, tmp_path, docs)
    assert dataset["query_preparation"]["time_groupings"] == 0
    assert chart["query_preparation"]["parameter_updates_removed"] == 0
    assert resolve_artifact(chart["draft_reference"])["wizard"]["local_fields"][1] == end
