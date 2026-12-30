"""Inspect generated ClickHouse candidates without modifying the selected draft."""

from __future__ import annotations

import re
from collections import Counter
from copy import deepcopy

from sqlglot import exp
from sqlglot.errors import SqlglotError

from datalens_dev_mcp.dataset.lookup_keys import string_cast, table_columns
from datalens_dev_mcp.dataset.lookup_sql import _only, _string


def _group_columns(query, schema):
    """No empty aggregate, grouping sets, joins or ambiguity about input types."""
    source, group = query.args.get("from_"), query.args.get("group")
    if (
        not source or not isinstance(source.this, exp.Table) or not source.this.db
        or not group or not group.expressions or any(v for k, v in group.args.items() if k != "expressions")
        or any(v for k, v in query.args.items() if k not in {"expressions", "from_", "where", "group", "with_"})
        or not all(isinstance(e, exp.Alias) for e in query.selects)
    ):
        return {}
    physical = table_columns(query, schema)
    names = {e.alias: e.this for e in query.selects}
    if not physical or not all(names) or len(names) != len(query.selects):
        return {}
    for key in group.expressions:
        if not isinstance(key, exp.Column) or key.table:
            return {}
        column = names.get(key.name, key)
        if isinstance(column, exp.Upper):
            column = column.this
        if isinstance(column, exp.Trim):
            column = column.this
        if string_cast(column):
            column = column.expressions[0]
        if not isinstance(column, exp.Column) or column.table or column.name not in physical:
            return {}
    return physical


def _label_edits(statement, tree, schema):
    """For each group, exactly one distinct non-null string iff min and max are equal.

    All-NULL groups keep the fallback through if(NULL, ...). A different
    aggregate, count needed elsewhere or unverified type keeps its own SQL.
    """
    scalars = {c.alias for c in tree.find_all(exp.CTE) if c.args.get("scalar")}
    for query in tree.find_all(exp.Select):
        physical = _group_columns(query, schema)
        if not physical or not scalars.isdisjoint(physical):
            continue
        outputs = {e.alias for e in query.selects}
        for field in query.selects:
            value = field.this
            if not isinstance(value, exp.If) or not isinstance(value.this, exp.EQ):
                continue
            test, result = value.this, value.args["true"]
            check = test.this
            if not (
                isinstance(check, exp.AnonymousAggFunc) and check.name == "uniqExact"
                and test.expression == exp.Literal.number(1) and _string(value.args.get("false"))
                and isinstance(result, exp.Min) and result == exp.Min(this=result.this.copy())
                and check.expressions == [result.this]
            ):
                continue
            term = result.this
            column = term.this if isinstance(term, exp.Trim) and term == exp.Trim(this=term.this.copy()) else term
            if string_cast(column):
                column = column.expressions[0]
            if (not isinstance(column, exp.Column) or column.table or column.name in outputs - {field.alias}
                    or physical.get(column.name) not in {"String", "Nullable(String)"}):
                continue
            # Keep quoting and syntax as written. Reparse and prove the full edit below.
            pos = check.expressions[0].find(exp.Identifier).meta["start"]
            start, end = statement.rfind("uniqExact", 0, pos), test.expression.meta["end"] + 1
            match = re.fullmatch(r"uniqExact\s*\((.+)\)\s*=\s*1", statement[start:end], re.DOTALL)
            if not match:
                continue
            test.set("this", result.copy())
            test.set("expression", exp.Max(this=term.copy()))
            yield start, end, f"min({match[1]})=max({match[1]})"


def _review_root(tree, charts):
    """Count declarations, not executed queries. CTE names are not physical tables."""
    tables = Counter(tuple(part.name for part in t.parts) for t in tree.find_all(exp.Table)
                     if t.db and isinstance(t.this, exp.Identifier))
    repeated = sum(n > 1 for n in tables.values())
    if repeated and tree.find(exp.Group) and tree.find(exp.Join):
        return {
            "repeated_tables": repeated,
            "charts": len(charts),
            "tables_with_totals": sum(
                (d["wizard"].get("table") or {}).get("totals") is True for d, _ in charts
            ),
        }


def review_queries(candidate, schema, charts, report):
    """Review a checked source. Only a projection with type evidence can get a trial."""
    native = "snapshot" in candidate
    ds = (candidate["snapshot"] if native else candidate)["dataset"]
    changes = {}
    count = 0
    for i, source in enumerate(ds["sources"]):
        text = source["parameters"]["subsql"]
        if not isinstance(text, str):
            continue
        inspect = not i and len(charts) > 1 and "join" in text.lower()
        physical = schema.get(source.get("connection_id") or ds.get("connection_id"))
        trial = physical and "uniqExact" in text
        if not (inspect or trial):
            continue
        try:
            tree = _only(text)
            if inspect and (review := _review_root(tree, charts)):
                report["shared_query"] = review
            if trial and (edits := sorted(_label_edits(text, tree, physical), reverse=True)):
                for start, end, edit in edits:
                    text = text[:start] + edit + text[end:]
                if _only(text) == tree:
                    changes[i] = text
                    count += len(edits)
        except (ValueError, KeyError, IndexError, AttributeError, TypeError, RecursionError, OverflowError, SqlglotError):
            continue
    if not changes:
        return None
    alternative = deepcopy(candidate)
    sources = (alternative["snapshot"] if native else alternative)["dataset"]["sources"]
    for i, sql in changes.items():
        sources[i]["parameters"]["subsql"] = sql
    report["single_label_checks"] = count
    return alternative
