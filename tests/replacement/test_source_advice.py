"""Source diagnostics on public preflights. A warning never executes or edits SQL."""

from copy import deepcopy

import pytest
from test_enterprise_26_10 import _secured_dataset
from test_public_provider_writes import _stub
from test_sql_editor import CREATE, RAW, SAVED, prepare, starts
from test_validate_drafts import VALID_DATASET

from datalens_dev_mcp.authoring.advice import advice
from datalens_dev_mcp.authoring.validation import validate_drafts
from datalens_dev_mcp.editor.analysis import source_advice, sql_literal
from datalens_dev_mcp.editor.validation import validate_editor_draft

QUERY = """WITH a AS (SELECT k, sum(x) AS value FROM private_sample GROUP BY k)
SELECT a.k, a.value, b.value AS prior, c.value AS forecast
FROM a
LEFT JOIN b USING (k)
LEFT JOIN c USING (k)"""


def _warnings(result):
    return [item for item in result.get("warnings", []) if item["code"] == "sql_multiple_join_using"]


@pytest.mark.parametrize("edition", ["enterprise", "yacloud"])
def test_clickhouse_draft_points_to_the_changed_subquery_and_retains_source(edition):
    draft = deepcopy(VALID_DATASET)
    source = draft["dataset"]["source"]
    source["parameters"]["subsql"] = QUERY
    before = deepcopy(draft)
    result = validate_drafts([draft], installation=edition)
    assert result["ok"] and draft == before and result["provider_writes"] == 0
    warning, = _warnings(result["items"][0])
    assert warning["path"] == "drafts/0/dataset/source/parameters/subsql"
    assert "ClickHouse" in warning["message"] and "ON" in warning["message"] and "private" not in str(warning)
    source.update(source_type="PG_SUBSELECT")
    assert not advice(draft)


def test_saved_source_review_does_not_certify_execution_or_warn_about_unrelated_edits(enterprise_26_10, monkeypatch):
    site = enterprise_26_10
    row = _stub(site, "Dataset", False, monkeypatch)
    row.update(_secured_dataset())
    source, = row["dataset"]["sources"]
    source.update(source_type="CH_SUBSELECT", parameters={"subsql": QUERY, "manual": True})
    original = deepcopy(row)
    site.routes["validateDataset"] = lambda body: deepcopy(original)
    check = site.invoke("dataset_validate", dataset_id="dataset", provider=True)
    assert check["ok"] and check["validation"]["status"] == "valid" and check["proof_level"] == "provider_validation_only"
    assert check["provider_writes"] == 0 and "private" not in str(check)
    assert _warnings(check)[0]["path"] == "dataset/sources/0/parameters/subsql"
    assert row == original and not any(name in {"getDatasetData", "updateDataset"} for name, _ in site.calls)
    assert not advice({"dataset": {"sources": [{**source, "title": "Updated"}]}}, current=original)
    changed = deepcopy(source)
    changed["parameters"]["subsql"] = QUERY.replace("forecast", "target")
    assert advice({"dataset": {"sources": [changed]}}, current=original) == check["warnings"]
    assert advice({"snapshot": row})[0]["path"] == "snapshot/dataset/sources/0/parameters/subsql"


@pytest.mark.parametrize("engine", ["clickhouse", "trino"])
def test_sql_editor_identifies_the_real_engine_without_executing_or_changing_authority(installation, engine):
    site = installation("yacloud")
    query, _ = prepare(site, kind=engine, saved=False)
    plan = site.invoke("sql_query_preview", **{**CREATE, "query": QUERY})
    assert plan["ok"] and plan["change"]["query"] == QUERY and plan["executed"] is False
    assert bool(_warnings(plan)) == (engine == "clickhouse")
    query["entry"]["data"]["query"] = QUERY
    for args in ({**RAW, "query": QUERY}, SAVED):
        check = site.invoke("sql_preview", **args)
        assert check["ok"] and not check["executed"] and check["cost_estimate"] is None, check
        assert "allow_heavy" in check["required_authority"] and check["change"] == args
        assert _warnings(check) == _warnings(plan)
        assert "private" not in str(_warnings(check))
    assert not starts(site)


def test_review_counts_join_clauses_per_select_and_leaves_dynamic_sources_alone():
    def review(expression):
        return [w for w in source_advice("// series\nconst q = " + expression + ";", "tabs/sources.js")
                if w["code"] == "sql_multiple_join_using"]

    for expression in (sql_literal(QUERY), "`" + QUERY + "`", sql_literal(QUERY.replace("USING (k)", "using k"))):
        warning, = review(expression)
        first_line = next(i for i, line in enumerate(expression.splitlines(), 2) if "WITH a AS" in line)
        assert warning["path"] == f"tabs/sources.js/{first_line}"
        assert "ClickHouse" in warning["message"] and "5" in warning["message"] and "private" not in str(warning)
    for sql in (
        "WITH t AS (SELECT k FROM a JOIN b USING(k)) SELECT k FROM t JOIN c USING(k)",
        "SELECT k FROM a JOIN b USING(k) UNION ALL SELECT k FROM c JOIN d USING(k)",
        "SELECT k FROM a JOIN b USING(k, region) JOIN c ON a.k=c.k",
        "SELECT 'JOIN c USING(k)' FROM a JOIN b USING(k) /* JOIN c USING(k) */",
        "SELECT k FROM a JOIN b USING(k); SELECT k FROM c JOIN d USING(k)",
        "SELECT k FROM a JOIN b USING(k) JOIN c USING(",
    ):
        assert not review(sql_literal(sql))
    assert not review("`" + QUERY + " WHERE k = ${selected}`")
    assert not review("'SELECT k FROM a' + query")
    assert not review("tag`" + QUERY + "`")
    assert not review("['SELECT k FROM a', expr, ' JOIN c USING(k)'].join('')")
    assert not _warnings({"warnings": source_advice("const q = " + sql_literal(QUERY), "tabs/prepare.js")})


def test_query_language_and_unchanged_text_bound_the_ql_review():
    spec = {"connection_id": "db", "language": "sql", "query": QUERY, "visualization": "column",
            "roles": {"x": ["k"], "y": [{"name": "actual_value", "cast": "integer"}]}}
    draft = {"object_type": "ql_chart", "client_ref": "ql", "name": "By group", "ql": spec}
    result = validate_drafts([draft], installation="yacloud")
    assert result["ok"] and result["provider_writes"] == 0
    warning, = _warnings(result["items"][0])
    assert warning["path"] == "drafts/0/ql/query" and spec["query"] == QUERY
    assert not advice(draft, current=deepcopy(draft))
    assert not advice({"ql": {**spec, "language": "promql"}})


def test_table_overflow_review_distinguishes_incomplete_rows_from_malformed_data():
    def check(js):
        draft = {"variant": "table_node", "validation_scope": "supplied_tabs", "tabs": {"prepare.js": js}}
        result = validate_editor_draft(draft)
        assert result["ok"] and draft["tabs"]["prepare.js"] == js
        return [w for w in result["warnings"] if w["code"] == "source_row_limit_throw"]

    for code in (
        "if (rows.length > 5000) throw new Error('private');",
        "const limit = 5_000; if (data.rows.length >= limit) { throw Error('private'); }",
        "const full = resultRows.length >= 100; if (full && !next) throw Error('private');",
    ):
        warning, = check("// detail\n" + code)
        assert warning["path"] == "tabs/prepare.js/2" and "private" not in str(warning)
    long_tab = "// Проверка отбора\n" * 350 + "if (rows.length > 300) throw Error();"
    assert check(long_tab)[0]["path"] == "tabs/prepare.js/351"
    for js in (
        "if (errors.length > 0) throw Error('invalid');",
        "if (header.length > 5000) throw Error('title');",
        "if (rows.length > 1) throw Error('invalid grain');",
        "if (invalid || rows.length > 5000) throw Error('invalid');",
        "if (rows.length > 5000) module.exports = {partial:true};",
        "const limit = 5000; function f(limit) {if (rows.length > limit) throw Error();}",
        "// if (rows.length > 5000) throw Error();",
    ):
        assert not check(js)
