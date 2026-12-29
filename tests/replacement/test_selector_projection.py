"""Tagged ClickHouse option lists. The original source is always the comparison arm."""

import json
import subprocess
from copy import deepcopy

from datalens_dev_mcp.authoring.artifacts import resolve_artifact
from datalens_dev_mcp.authoring.validation import validate_drafts
from datalens_dev_mcp.editor.formatting import format_editor_source


def _option(index):
    return (f"arrayMap(v -> tuple(toUInt16({index}), v), "
            f"groupUniqArrayIf(201)(q{index}, notEmpty(q{index}) AND "
            f"({{{{needle}}}}='' OR positionCaseInsensitiveUTF8(q{index},{{{{needle}}}})>0)))")


def _query():
    return f"""SELECT tupleElement(pick,1) AS idx, tupleElement(pick,2) AS label FROM (
SELECT arrayJoin(arrayConcat({_option(1)}, {_option(10)})) AS pick FROM (
SELECT ifNull(category, '') AS q1, ifNull(town_name, '') AS q10
FROM events
LEFT JOIN (SELECT shop AS link, any(town) AS town_id FROM shops GROUP BY shop) AS a ON shop_id=link
LEFT JOIN (SELECT id AS ref, any(name) AS town_name FROM towns GROUP BY id) AS b ON town_id=ref
WHERE day>={{{{day}}}} AND active=1
)
UNION ALL
SELECT arrayJoin(arrayConcat({_option(10)})) AS pick FROM (
SELECT toString(city) AS q10 FROM orders WHERE day>={{{{day}}}}
)
) GROUP BY idx,label ORDER BY idx,label LIMIT 201 BY idx
LIMIT 10000 SETTINGS join_use_nulls=1, prefer_column_name_to_alias=1"""


def _draft(ref, *indices, query=None, split=False):
    query = query or _query()
    literal = json.dumps([query[:39], query[39:]]) + ".join('')" if split else json.dumps(query)
    spec = {"fields": [{"key": ref, "tags": [{"index": i} for i in indices]}]}
    source = ('// Сохранить название и параметры\nconst lookup = {"sql": ' + literal + "};\n"
              "const query = lookup.sql.replaceAll('{{day}}', '1').replaceAll('{{needle}}', \"''\");\n"
              "module.exports = {rows: {qlConnectionId: Editor.getId('source'), data: {sql_query: query}}};")
    controls = ("const spec = " + json.dumps(spec) + ";\n"
                "const rows = Editor.getLoadedData().rows;\n"
                "module.exports = {controls: spec.fields.map(f => ({type: 'select', param: f.key,"
                "content: rows.filter(r => f.tags.some(t => t.index === r.idx))}))};")
    return {"object_type": "control_node", "variant": "control_node", "name": ref, "client_ref": ref,
            "tabs": {"sources.js": source, "controls.js": controls, "params.js": "module.exports = {};",
                     "meta.json": json.dumps({"links": {"source": "synthetic"}})}}


def _sql(draft):
    # Execute only this synthetic, test-owned program in Node.
    text = ("const Editor = {getId: () => 'source'};\n" + draft["tabs"]["sources.js"]
            + "\nprocess.stdout.write(module.exports.rows.data.sql_query);")
    return subprocess.check_output(["node", "-e", text], text=True)


def _dated_options():
    branch = f"""SELECT arrayJoin(arrayConcat({_option(1)})) AS pick FROM (
SELECT ifNull(tag, '') AS q1
FROM demo.events
LEFT JOIN (SELECT toString(`Event`) AS link,
 if(uniqExact(`Label`)=1,any(`Label`),NULL) AS tag FROM demo.labels GROUP BY link) AS names ON toString(`Event`)=link
WHERE `Day` BETWEEN toYYYYMMDD({{{{day}}}}) AND toYYYYMMDD({{{{day}}}})
)"""
    older = branch.replace("{{day}}", "subtractYears({{day}},1)")
    return ("SELECT tupleElement(pick,1) AS idx, tupleElement(pick,2) AS label FROM (\n"
            + branch + "\nUNION ALL\n" + older
            + "\n) GROUP BY idx,label ORDER BY idx,label LIMIT 201 BY idx LIMIT 10000")


def test_selector_key_set_is_a_separate_trial(enterprise_26_10, tmp_path):
    draft = _draft("tags", 1, query=_dated_options(), split=True)
    tabs = draft["tabs"]
    tabs["sources.js"] = tabs["sources.js"].replace("'1'", json.dumps("toDate('2026-08-09')"))
    cols = {"Day": "UInt32", "Event": "Nullable(String)"}
    schema = {"synthetic": {"demo.events": cols, "demo.labels": {**cols, "Label": "String"}}}
    before = deepcopy(draft)
    check = enterprise_26_10.invoke("editor_validate", drafts=[draft], prepare_queries=True,
                                   clickhouse_columns=schema, output_dir=str(tmp_path))
    assert check["ok"] and check["provider_writes"] == 0 and before == draft
    (item,) = check["items"]
    assert "draft_reference" not in item
    trial = resolve_artifact(item["trial_reference"])
    assert item["query_preparation"]["status"] == "trial"
    assert item["query_preparation"]["filtered_key_sets"] == 2
    expected = _sql(before).replace("uniqExact(", "uniqUpTo(1)(")
    for day in ("toDate('2026-08-09')", "subtractYears(toDate('2026-08-09'),1)"):
        scope = f"`Day` BETWEEN toYYYYMMDD({day}) AND toYYYYMMDD({day})"
        expected = expected.replace("FROM demo.labels GROUP BY",
                                    "FROM demo.labels WHERE toString(`Event`) IN "
                                    f"(SELECT toString(`Event`) FROM demo.events WHERE {scope}) GROUP BY", 1)
    assert _sql(trial) == expected
    assert trial["tabs"]["controls.js"] == tabs["controls.js"]
    assert validate_drafts([trial], installation="enterprise")["ok"]
    again = validate_drafts([trial], installation="enterprise", prepare_queries=True,
                            clickhouse_columns=schema, output_dir=str(tmp_path))
    assert again["ok"] and "trial_reference" not in again["items"][0]


def test_key_set_preserves_unproven_sources_and_normal_selection(tmp_path):
    query = _dated_options()
    cols = {"Day": "UInt32", "Event": "String"}
    right = {**cols, "Label": "Nullable(String)"}
    for text, labels, prepare in [
        (query, right, False),
        (query, {**right, "link": "String"}, True),
        (query, {**right, "Event": "UUID"}, True),
        (query, {"Label": "String", "Event": "String"}, True),
        (query.replace(" ON toString(`Event`)", " ON toString(`Other`)"), right, True),
        (query.replace("WHERE `Day`", "WHERE rand() > 0 AND `Day`"), right, True),
        (query.replace("{{day}}", "today()"), right, True),
        (query.replace("SELECT ifNull(tag", "WITH 1 AS `Day` SELECT ifNull(tag"), right, True),
        (query.replace("GROUP BY link", "WHERE active=1 GROUP BY link"), right, True),
        (query.replace("uniqExact", "count"), right, True),
        (query.replace("=1,any", "=2,any"), right, True),
    ]:
        draft = _draft("tags", 1, query=text)
        result = validate_drafts([draft], installation="enterprise", prepare_queries=prepare,
                                 project_selectors=True, output_dir=str(tmp_path),
                                 clickhouse_columns={"synthetic": {"demo.events": cols, "demo.labels": labels}})
        assert result["ok"]
        (item,) = result["items"]
        assert "trial_reference" not in item and "draft_reference" not in item


def test_independent_lists_share_no_full_option_request(enterprise_26_10, tmp_path):
    batch = [_draft("cities", 10, split=True), _draft("categories", 1)]
    original = deepcopy(batch)
    assert _sql(batch[0]) == _sql(batch[1])
    result = enterprise_26_10.invoke("editor_validate", drafts=batch, project_selectors=True, output_dir=str(tmp_path))
    assert result["ok"] and result["provider_writes"] == 0
    projected = [resolve_artifact(item["draft_reference"]) for item in result["items"]]
    assert batch == original
    for item in result["items"]:
        sql = item["selector_projection"]["queries"]["sql"]
        assert (sql["matching_templates_before"], sql["matching_templates_after"]) == (2, 1)
    for before, after in zip(batch, projected, strict=True):
        expected = deepcopy(before)
        expected["tabs"]["sources.js"] = after["tabs"]["sources.js"]
        assert after == expected
        assert after["tabs"]["sources.js"].startswith("// Сохранить")
        assert format_editor_source(after["tabs"]["sources.js"]) == after["tabs"]["sources.js"]
    city, category = map(_sql, projected)
    assert "q1," not in city and "category" not in city and "q10" in city
    assert "FROM shops" in city and "FROM towns" in city and "FROM orders" in city
    assert "q10" not in category and "JOIN" not in category and "orders" not in category
    assert "category" in category and "day>=1 AND active=1" in category and "LIMIT 201 BY idx" in category
    assert validate_drafts(projected, installation="enterprise")["ok"]


def _prepare(folder, *drafts):
    response = validate_drafts(drafts, installation="enterprise", project_selectors=True, output_dir=str(folder))
    assert response["ok"] and response["provider_writes"] == 0
    return response["items"]


def test_keep_rows_consumed_outside_declared_tags(tmp_path):
    extra = _draft("fallback", 1)
    implicit = _draft("custom", 1)
    mutable = _draft("mutable", 1)
    ordinary = _draft("ordinary", 1)
    tagged = "f.tags.some(t => t.index === r.idx)"
    extra["tabs"]["controls.js"] = extra["tabs"]["controls.js"].replace(tagged, tagged + " || r.idx === 10")
    implicit["tabs"]["controls.js"] = (implicit["tabs"]["controls.js"]
        .replace("Editor.getLoadedData().rows", "(Editor.getLoadedData() || {}).rows || []")
        .replace(tagged, "r.label !== ''"))
    ordinary["tabs"]["controls.js"] = (ordinary["tabs"]["controls.js"]
        .replace(tagged, "f.tags.some((tag) => r.idx === tag.index)") + "\n// A previous version used r.idx === 10")
    mutable["tabs"]["controls.js"] = mutable["tabs"]["controls.js"].replace(
        "f => (", "f => (f.tags.push({index: 10}), "
    )
    projected, *others = _prepare(tmp_path, ordinary, extra, implicit, mutable)
    # A row tagged 10 can supply a valid option to any of the last three controls.
    assert all("draft_reference" not in item for item in others)
    assert projected["selector_projection"]["queries"]["sql"]["retained"] == [1]
    assert "FROM orders" not in resolve_artifact(projected["draft_reference"])["tabs"]["sources.js"]


def test_event_lookup_only_uses_the_declared_tag_index(tmp_path):
    program = """
const feed = Editor.getLoadedData().rows;
const choices = new Map();
for (const row of feed) {
    if (row.event !== 'row') continue;
    const id = String(row.data[0]);
    const value = row.data[1];
    if (!choices.has(id)) choices.set(id, new Set());
    choices.get(id).add(value);
}
module.exports = {controls: spec.fields.map(field => {
    const enabled = field.tags || [];
    const options = [];
    for (const tag of enabled) {
        const labels = choices.get(String(tag.index));
        if (labels) options.push(...labels);
    }
    return {type: 'select', param: field.key, content: options};
})};"""

    def event(ref, code):
        draft = _draft(ref, 1)
        draft["tabs"]["controls.js"] = draft["tabs"]["controls.js"].splitlines()[0] + code
        return draft

    # Tag 1 can address row 10 by arithmetic. Unknown readers may use any row.
    original, *others = _prepare(
        tmp_path, event("ordinary", program), event("offset", program.replace("tag.index", "tag.index + 9")),
        event("opaque", program.replace("module.exports", "consume(feed); module.exports")),
        event("other", program + "\nconsume(choices);"),
        event("early", program.replace("const enabled", "consume(field); const enabled")),
        event("alias", program.replace("const options", "consume(enabled); const options")),
        event("key", program.replace("row.data[0]", "row.data[0] + 9")),
    )
    assert original["selector_projection"]["queries"]["sql"]["retained"] == [1]
    assert all("draft_reference" not in item for item in others)


def test_directory_and_search_skip_only_provably_empty_inner_arm(tmp_path):
    # The second arm has brands only. The outer predicate must reject empty strings.
    source = _query()
    first = source.index("SELECT ifNull")
    end = source.index("\n)\nUNION")
    query = source[:first] + """SELECT ifNull(toString(category), '') AS q1, ifNull(toString(brand), '') AS q10
FROM (WITH 1 AS allowed
SELECT toString(name) AS category, toString(code) AS brand FROM current WHERE active=allowed
UNION ALL SELECT '' AS category, toString(item) AS brand FROM archive)""" + source[end:]
    def example(ref, index, query):
        draft = _draft(ref, index, query=query)
        directory = json.dumps(query.replace("FROM current", "FROM catalogue"))
        draft["tabs"]["sources.js"] = (draft["tabs"]["sources.js"]
            .replace('{"sql":', '{"directory": ' + directory + ', "sql":')
            .replace("lookup.sql.", "(Editor.getParams().word ? lookup.sql : lookup.directory)."))
        return draft
    categories, brands, other = _prepare(
        tmp_path, example("categories", 1, query), example("brands", 10, query),
        example("other", 1, query.replace("notEmpty(q1) AND", "notEmpty(q1) OR")))
    def get_source(item):
        return resolve_artifact(item["draft_reference"])["tabs"]["sources.js"]

    assert set(categories["selector_projection"]["queries"]) == {"sql", "directory"}
    assert "archive" not in get_source(categories) and "active=allowed" in get_source(categories)
    assert get_source(brands).count("FROM archive") == get_source(other).count("FROM archive") == 2
    assert "FROM current" in get_source(categories) and "FROM catalogue" in get_source(categories)


def test_projection_retains_filter_links_and_nonunique_relations(tmp_path):
    filtered = _draft("filtered", 1, query=_query().replace("active=1", "active=1 AND town_name!='x'"))
    raw = _draft("multiply", 1, query=_query().replace("any(town)", "town").replace(" GROUP BY shop", ""))
    one, two = _prepare(tmp_path, filtered, raw)
    p, q = (_sql(resolve_artifact(x["draft_reference"])) for x in (one, two))
    assert "FROM shops" in p and "FROM towns" in p and "town_name!='x'" in p
    assert "FROM shops" in q and "FROM towns" not in q


def test_unchanged_by_default_and_ineligible_queries_are_never_rewritten(tmp_path):
    group = _draft("all", 1, 10)
    ordinary = validate_drafts([group], installation="enterprise")["items"][0]
    assert "selector_projection" not in ordinary and "draft_reference" not in ordinary
    capture = _draft("foreign", 1)
    capture["tabs"]["controls.js"] = "module.exports = {controls: []};"
    switch = _draft("dynamic", 1)
    switch["tabs"]["controls.js"] = switch["tabs"]["controls.js"].replace('"index": 1', '"index": Math.floor(1)')
    dependent = _draft("dependent", 1, query=_query().replace("active=1", "active=1 AND q10!='unknown'"))
    rows = _draft("explode", 1, query=_query().replace("ifNull(town_name, '')", "arrayJoin([town_name])"))
    restricted = _draft("tight", 1, query=_query().replace("LIMIT 10000", "LIMIT 201"))
    absent = _draft("absent", 3)
    results = _prepare(tmp_path, group, capture, restricted, dependent, switch, rows, absent)
    assert all(v["selector_projection"]["status"] == "unchanged" and "draft_reference" not in v for v in results)
    assert not list(tmp_path.iterdir())


def test_projection_reuses_private_receipts_and_reports_an_absent_tag(tmp_path):
    draft = _draft("choices", 1, 7)
    entry, = _prepare(tmp_path, draft)
    assert entry["selector_projection"]["queries"]["sql"]["unavailable"] == [7]
    assert any(w["code"] == "selector_indices_unavailable" for w in entry["warnings"])
    ref = entry["draft_reference"]
    frozen = deepcopy(ref)
    item, = _prepare(tmp_path, ref)
    assert item["selector_projection"]["reason"] == "all_fields_used"
    assert ref == frozen and "draft_reference" not in item
    tampered = {**ref, "artifact_sha256": "0" * 64}
    result = validate_drafts([tampered], project_selectors=True, output_dir=str(tmp_path))
    assert not result["ok"] and "draft_reference" not in result["items"][0]
    assert result["items"][0]["errors"][0]["code"] == "artifact_unreadable"


def test_identical_consumers_keep_independent_instances_and_parameters(tmp_path):
    first, second = _prepare(tmp_path, _draft("left", 1), _draft("right", 1))
    assert first["selector_projection"]["queries"]["sql"]["matching_templates_after"] == 2
    left, right = [resolve_artifact(item["draft_reference"]) for item in (first, second)]
    assert _sql(left) == _sql(right)
    assert left["tabs"]["controls.js"] != right["tabs"]["controls.js"]
    assert left["client_ref"] == "left" and right["client_ref"] == "right"


def test_mutable_specs_and_dynamic_sql_are_not_rewritten(tmp_path):
    controls = _draft("control", 1)
    controls["tabs"]["controls.js"] += "\nspec.fields.push({tags: [{index: 10}]});"
    replace = _draft("replace", 1)
    replace["tabs"]["sources.js"] += "\nlookup.sql = 'SELECT 1';"
    overwrite = _draft("overwrite", 1)
    overwrite["tabs"]["controls.js"] += "\nObject.assign(spec, {fields: []});"
    indirect = _draft("indirect", 1)
    indirect["tabs"]["controls.js"] += "\nconst keys = spec['fields'];"
    items = _prepare(tmp_path, controls, replace, overwrite, indirect)
    assert all(item["selector_projection"]["reason"] == "unsupported_contract" for item in items)
    assert not list(tmp_path.iterdir())
