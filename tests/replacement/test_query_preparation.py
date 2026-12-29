"""The same physical join can be many-to-many. Preserve its multiplicity."""

import json
import sqlite3
from copy import deepcopy

import pytest
from test_selector_projection import _draft, _sql

from datalens_dev_mcp.authoring.artifacts import resolve_artifact
from datalens_dev_mcp.authoring.validation import validate_drafts

SOURCE = """SELECT f.day, d.area, sum(f.units) AS total, count() AS hits, count(f.units) AS known
FROM demo.facts AS f
LEFT JOIN demo.labels AS d ON f.id = d.code AND f.ver = d.ver
WHERE f.day >= 1
GROUP BY f.day, d.area ORDER BY f.day, d.area"""
TYPES = {
    "demo.facts": {"day": "Int32", "units": "Nullable(Int32)", "id": "UInt32", "ver": "UInt32"},
    "demo.labels": {"area": "String", "code": "UInt32", "ver": "UInt32"},
}


def prepared(folder, source, schema=TYPES):
    draft = _draft("options", 1)
    draft["tabs"]["sources.js"] = (
        source + "\nmodule.exports = {rows: {qlConnectionId: Editor.getId('source'),data: {sql_query: query}}};"
    )
    original = deepcopy(draft)
    result = validate_drafts(
        [draft],
        installation="enterprise",
        prepare_queries=True,
        output_dir=str(folder),
        clickhouse_columns={"synthetic": schema},
    )
    assert result["ok"] and not result["provider_writes"] and draft == original
    (item,) = result["items"]
    ref = item.get("trial_reference") or item.get("draft_reference")
    if ref:
        candidate = resolve_artifact(ref)
        assert validate_drafts([candidate], installation="enterprise")["ok"]
        return item, _sql(candidate)
    return item, _sql(draft)


def literal(sql):
    return "const query = " + json.dumps(sql) + ";"


def test_group_before_a_nonunique_composite_left_join(tmp_path):
    item, sql = prepared(tmp_path, literal(SOURCE))
    assert "trial_reference" in item and "draft_reference" not in item
    assert item["query_preparation"]["reason"] == "measure_fact_grain"
    assert item["query_preparation"]["fact_keys"] == 3
    assert sql.index("GROUP BY") < sql.index("LEFT JOIN")
    with sqlite3.connect(":memory:") as db:
        db.executescript("""
        ATTACH DATABASE ':memory:' AS demo;
        CREATE TABLE demo.facts (day, units, id, ver);
        CREATE TABLE demo.labels (area, code, ver);
        INSERT INTO demo.facts VALUES (0, 95, 1, 1), (1, 2, 1, 1), (1, 5, 1, 1),
            (1, 3, 1, 2), (1, NULL, 1, 2), (1, NULL, 4, 1), (2, 11, 2, 1);
        INSERT INTO demo.labels VALUES ('A', 1, 1), ('A', 1, 1), ('B', 1, 1), ('C', 1, 2);
        """)
        expected = [
            (1, None, None, 1, 0),
            (1, "A", 14, 4, 4),
            (1, "B", 7, 2, 2),
            (1, "C", 3, 2, 1),
            (2, None, 11, 1, 1),
        ]
        assert db.execute(SOURCE).fetchall() == db.execute(sql).fetchall() == expected


@pytest.mark.parametrize(
    "old,new",
    [
        ("LEFT JOIN", "FULL OUTER JOIN"),
        ("LEFT JOIN", "LEFT ANY JOIN"),
        ("sum(f.units)", "avg(f.units)"),
        ("AS total", "AS AREA"),
        ("AS total", "AS HITS"),
        ("sum(f.units)", "sum(d.code)"),
        ("count(f.units)", "count(DISTINCT f.units)"),
        ("f.day >= 1", "f.day >= 1 OR d.area = 'A'"),
        ("ORDER BY f.day, d.area", "ORDER BY f.day LIMIT 1"),
        ("f.day >= 1", "rand() > 5"),
    ],
)
def test_retain_unsupported_sql(tmp_path, old, new):
    query = SOURCE.replace(old, new)
    item, actual = prepared(tmp_path, literal(query))
    assert actual == query and "draft_reference" not in item


def test_no_reassociation_of_floats(tmp_path):
    schema = deepcopy(TYPES)
    schema["demo.facts"]["units"] = "Float64"
    assert prepared(tmp_path, literal(SOURCE), schema)[1] == SOURCE


def calendar_program(*, predicate="", fields=("Order Week", "Order Day of Week", "stamp")):
    spec = {"fields": {key: ["events", key] for key in fields}, "panel": [{"fields": fields}]}
    return (
        "const cfg = "
        + json.dumps(spec)
        + ";\n"
        + """
const items = cfg.panel.flatMap(x => x.fields);
const queries = items.map(name => {
    const [table, field] = cfg.fields[name];
    const date = 'YYYYMMDDToDate(toUInt32(order_date))';
    const expr = name.startsWith('Order ') ?
        (name.endsWith('Week') ? 'toISOWeek(' : 'toDayOfWeek(') + date + ')' : '\x60' + field + '\x60';
    return "(SELECT '" + name + "' AS dim, toString(" + expr + ") AS val FROM demo." +
        table + " WHERE isNotNull(" + expr + ")__FILTER__ GROUP BY val ORDER BY val LIMIT 20)";
});
module.exports = {rows: {qlConnectionId: Editor.getId('source'), data: {
    sql_query: 'SELECT dim, val FROM (' + queries.join(' UNION ALL ') + ') LIMIT ' + (items.length * 20)
}}};""".replace("__FILTER__", predicate)
    )


def _prepare_program(site, path, source, kind="Date"):
    d = _draft("options", 1)
    d["tabs"]["sources.js"] = source
    original = deepcopy(d)
    schema = {"synthetic": {"demo.events": {"order_date": "UInt32", "stamp": kind}}}
    result = site.invoke(
        "editor_validate", drafts=[d], prepare_queries=True, clickhouse_columns=schema, output_dir=str(path)
    )
    assert result["ok"] and d == original and not site.calls
    (item,) = result["items"]
    return resolve_artifact(item["draft_reference"]) if "draft_reference" in item else d


def test_weekday_discriminator_and_bounded_calendar_scan(enterprise_26_10, tmp_path):
    prepared = _prepare_program(enterprise_26_10, tmp_path, calendar_program())
    sql = _sql(prepared)
    assert sql.count("FROM demo.events") == 1
    assert sql.count("arraySlice(") == 3 and sql.endswith("LIMIT 60")
    assert "toISOWeek(x)" in sql and "toDayOfWeek(x)" in sql
    assert "arraySort(arrayDistinct(" in sql and "isNotNull(\x60stamp\x60)" in sql
    assert _prepare_program(enterprise_26_10, tmp_path, prepared["tabs"]["sources.js"]) == prepared


@pytest.mark.parametrize("predicate,kind", [(" AND live=1", "Date"), ("", "String")])
def test_dynamic_filters_and_unbounded_sets_keep_each_branch(enterprise_26_10, tmp_path, predicate, kind):
    updated = _prepare_program(enterprise_26_10, tmp_path, calendar_program(predicate=predicate), kind)
    sql = _sql(updated)
    assert sql.count("FROM demo.events") == 3 and sql.count("UNION ALL") == 2
    assert "toDayOfWeek(YYYYMMDDToDate" in sql
    if predicate:
        assert sql.count(predicate) == 3


def test_weekday_condition_matches_chart_and_ignores_unrelated_panels(enterprise_26_10, tmp_path):
    unrelated = calendar_program(fields=("stamp", "Order Week"))
    assert _prepare_program(enterprise_26_10, tmp_path, unrelated)["tabs"]["sources.js"] == unrelated
    source = """const cfg = {"fields": {"Ship Day of Week": []},
        "controls": {"dates": [{"fields": ["Ship Day of Week"]}]}};
    function data(key) {
        const expr = (key.endsWith('Week') ? 'toISOWeek(' : 'toDayOfWeek(') + 'dt)';
        return {qlConnectionId: Editor.getId('source'), data: {sql_query: 'SELECT ' + expr + ' FROM demo.events'}};
    }
    const result = {};
    result.rows = data(cfg.controls.dates[0].fields[0]);
    module.exports = result;"""
    assert _sql(_prepare_program(enterprise_26_10, tmp_path, source)) == "SELECT toDayOfWeek(dt) FROM demo.events"
    other = source.replace("data(cfg.controls.dates[0].fields[0])", "data('Accounting Day of Week')")
    assert _sql(_prepare_program(enterprise_26_10, tmp_path, other)) == "SELECT toISOWeek(dt) FROM demo.events"


def lookup_source(usage="bucket", aggregate="min", extra="", ending=""):
    expr = "ifNull(trim(toString(r.pick)),'')"
    right = (
        "names AS (\n SELECT toString(code) AS ref," + aggregate + "(toString(region)) AS pick\n"
        " FROM demo.names GROUP BY ref)"
    )
    join = "names AS r ON toString(f.id)=r.ref"
    block = {"base": "demo.facts AS f", "fields": {"region": expr}, "joins": [["names", "r", join]]}
    spec = {"fields": ["region"], "plan": ["", {"names": right}, [block]]}
    label = "if(region=unhex('41'),region,'') AS bucket" if usage == "bucket" else "\x60region\x60 AS bucket"
    query = (
        "SELECT "
        + label
        + ", sum(units) AS total\nFROM (\nWITH 1 AS param,\n"
        + right
        + "\nSELECT f.units AS units, "
        + expr
        + " AS \x60region\x60"
        + extra
        + "\nFROM demo.facts AS f LEFT JOIN "
        + join
        + "\nWHERE f.id>0\n)\nWHERE units>0"
        + ending
        + "\nGROUP BY bucket\nLIMIT 40 SETTINGS join_use_nulls=1, prefer_column_name_to_alias=1"
    )
    head = "const spec = " + json.dumps(spec) + ";\n"
    return head + literal(query), query


def test_one_label_test_keeps_its_scope_and_missing_values(enterprise_26_10, tmp_path):
    source, original = lookup_source()
    d = _draft("sets", 1)
    d["tabs"]["sources.js"] = (
        source + "\nmodule.exports = {rows: {qlConnectionId: Editor.getId('source'),data: {sql_query: query}}};"
    )
    schema = {**TYPES, "demo.names": {"code": "UInt32", "region": "Nullable(String)"}}

    def applied(source):
        copy = deepcopy(d)
        copy["tabs"]["sources.js"] = source + d["tabs"]["sources.js"][d["tabs"]["sources.js"].index("\nmodule.") :]
        result = enterprise_26_10.invoke(
            "editor_validate",
            drafts=[copy],
            output_dir=str(tmp_path),
            prepare_queries=True,
            clickhouse_columns={"synthetic": schema},
        )
        assert result["ok"] and not enterprise_26_10.calls
        (item,) = result["items"]
        return _sql(resolve_artifact(item["draft_reference"]) if "draft_reference" in item else copy)

    actual = applied(source)
    assert "LEFT JOIN" not in actual and "IN (SELECT r.ref FROM names AS r" in actual
    assert "isNotNull(toString(f.id))" in actual and "isNotNull(r.ref)" in actual
    assert "SELECT region AS bucket" in actual and actual.count("unhex('41')") == 2
    assert actual.endswith(original[original.index("\n)\nWHERE") :])
    filtered, _ = lookup_source(usage="all", ending=" AND (region=unhex('42'))")
    assert "IN (SELECT r.ref" in applied(filtered)
    for options in (
        {"usage": "all"},
        {"aggregate": "any"},
        {"extra": ", r.pick AS raw"},
        {"extra": ", pick AS raw"},
        {"ending": " AND notEmpty(COLUMNS('^reg'))"},
        {"extra": ", `r` . `ref` AS other_key"},
        {"usage": "all", "ending": " OR units<3 AND (region=unhex('41'))"},
        {"usage": "all", "ending": " AND 0 BETWEEN 0 AND (region=unhex('41'))"},
        {"ending": " AND notEmpty(region)"},
    ):
        src, baseline = lookup_source(**options)
        assert applied(src) == baseline
    for field in ("pick", "region"):
        gate = "WHERE f.id>0 AND notEmpty(" + field + ")"
        assert applied(source.replace("WHERE f.id>0", gate)) == original.replace("WHERE f.id>0", gate)
    src, baseline = lookup_source(extra=", param AS raw")
    assert applied(src.replace("WITH 1 AS", "WITH pick AS")) == baseline.replace("WITH 1 AS", "WITH pick AS")
    schema["demo.names"]["ref"] = "String"
    assert applied(source) == original


def test_count_star_and_chained_right_key(tmp_path):
    query = SOURCE.replace("count()", "count(*)").replace(
        "WHERE f.day", "INNER JOIN demo.labels AS b ON d.code=b.code WHERE f.day"
    )
    report, text = prepared(tmp_path, literal(query))
    assert report["query_preparation"]["joins"] == 2
    assert "d.code = b.code" in text and "count(*)" in text.lower()
