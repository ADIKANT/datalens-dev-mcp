"""A conservative ClickHouse partial aggregation for repeated additive fact rows."""

from __future__ import annotations

import re

from sqlglot import exp

from datalens_dev_mcp.api.sql_analysis import statements
from datalens_dev_mcp.authoring.selector_sql import require, token_levels


def _parts(node, keys):
    require(not any(value for k, value in node.args.items() if k not in keys))


def _table(node, schema):
    require(isinstance(node, exp.Table) and isinstance(node.this, exp.Identifier) and node.alias)
    _parts(node, {"this", "db", "alias"})
    _parts(node.args["alias"], {"this"})
    return schema[".".join(n.name for n in node.parts)]


def _conjuncts(node):
    if isinstance(node, exp.And):
        yield from _conjuncts(node.this)
        yield from _conjuncts(node.expression)
    else:
        yield node


def _column(col, tables):
    require(isinstance(col, exp.Column) and isinstance(col.this, exp.Identifier))
    _parts(col, {"this", "table"})
    return tables[col.table][col.name]


def _fixed(kind):
    match = re.fullmatch(r"Nullable\(([^()]+|Decimal\([\d, ]+\))\)", kind)
    if match:
        kind = match[1]
    return re.fullmatch(r"U?Int(?:8|16|32|64)|Decimal\((?:[1-9]|1[0-8]), *\d+\)", kind)


def _joins(query, fact, schema):
    tables = {fact.alias: _table(fact, schema)}
    keys = {}
    for join in query.args["joins"]:
        _parts(join, {"this", "on", "side", "kind"})
        require((join.side, join.kind) in {("LEFT", ""), ("LEFT", "ALL"), ("", "INNER"), ("", ""), ("", "ALL")})
        right = join.this
        require(right.alias not in tables)
        tables[right.alias] = _table(right, schema)
        for eq in _conjuncts(join.args["on"]):
            require(isinstance(eq, exp.EQ))
            a, b = eq.this, eq.expression
            _column(a, tables)
            _column(b, tables)
            require(a.table != b.table and right.alias in (a.table, b.table))
            for v in (a, b):
                if v.table == fact.alias:
                    keys[v.name] = v
    return tables, keys


def _clauses(query, fact, tables):
    if query.args.get("where"):
        for condition in _conjuncts(query.args["where"].this):
            require(
                isinstance(condition, (exp.EQ, exp.NEQ, exp.GTE, exp.LTE, exp.GT, exp.LT))
                and isinstance(condition.expression, exp.Literal)
            )
            _column(condition.this, tables)
            require(condition.this.table == fact.alias)
    for setting in query.args.get("settings") or []:
        require(
            isinstance(setting, exp.EQ)
            and isinstance(setting.this, exp.Column)
            and not setting.this.table
            and setting.this.name in {"join_use_nulls", "prefer_column_name_to_alias"}
            and isinstance(setting.expression, exp.Literal)
            and setting.expression.is_int
            and setting.expression.this in ("0", "1")
        )
    order = query.args.get("order")
    if order:
        _parts(order, {"expressions"})
        for item in order.expressions:
            _parts(item, {"this", "desc", "nulls_first"})
            _column(item.this, tables)
    limit = query.args.get("limit")
    if limit:
        _parts(limit, {"expression"})
        require(order and isinstance(limit.expression, exp.Literal) and limit.expression.is_int)
        require(set(query.args["group"].expressions) <= {i.this for i in order.expressions})


def partial_aggregate(sql, schema):
    """Never deduplicate the right side. Every matching row still multiplies the partial."""
    token_levels(sql)
    (query,) = statements(sql, "clickhouse")
    require(isinstance(query, exp.Select) and query.args.get("joins"))
    _parts(query, {"expressions", "from_", "joins", "where", "group", "order", "limit", "settings"})
    fact = query.args["from_"].this
    tables, keys = _joins(query, fact, schema)
    _clauses(query, fact, tables)
    group = query.args["group"]
    _parts(group, {"expressions"})
    require(group.expressions)
    for col in group.expressions:
        _column(col, tables)
        if col.table == fact.alias:
            keys[col.name] = col
    partials = []
    aliases = set()
    occupied = {v.casefold() for fields in tables.values() for v in fields}
    occupied.update(k.casefold() for k in tables)
    for item in query.selects:
        expr = item.unalias()
        if isinstance(expr, exp.Column):
            require(expr in group.expressions)
            if item.alias:
                require(item.alias.casefold() not in aliases)
                aliases.add(item.alias.casefold())
            continue
        require(isinstance(item, exp.Alias) and item.alias)
        alias = item.alias.casefold()
        require(alias not in occupied and alias not in aliases)
        aliases.add(alias)
        if isinstance(expr, exp.Sum):
            require(_fixed(_column(expr.this, tables)) and expr.this.table == fact.alias)
        else:
            require(isinstance(expr, exp.Count))
            if isinstance(expr.this, exp.Star):
                _parts(expr.this, set())
            elif expr.this:
                _column(expr.this, tables)
                require(expr.this.table == fact.alias)
        _parts(expr, {"this", "big_int"})
        name = f"dl_partial_{len(partials) + 1}"
        require(name not in occupied and name not in aliases)
        occupied.add(name)
        partials.append(exp.alias_(expr, name))
        item.set("this", exp.Sum(this=exp.column(name, table=fact.alias)))
    require(partials and keys)
    if query.args.get("order"):
        require(all(o.this in group.expressions for o in query.args["order"].expressions))
    # Move only verified fact predicates. A filtered dimension must not become
    # a fact filter or lose the unmatched bucket on a LEFT JOIN.
    inner = exp.select(*(v.copy() for v in keys.values()), *partials).from_(fact.copy(), copy=False)
    if query.args.get("where"):
        inner.set("where", query.args["where"].copy())
        query.set("where", None)
    inner = inner.group_by(*(v.copy() for v in keys.values()), copy=False)
    derived = exp.Subquery(this=inner, alias=fact.args["alias"].copy())
    query.args["from_"].set("this", derived)
    output = query.sql(dialect="clickhouse")
    require(statements(output, "clickhouse") == [query])
    return output, {"fact_keys": len(keys), "partial_measures": len(partials), "joins": len(query.args["joins"])}
