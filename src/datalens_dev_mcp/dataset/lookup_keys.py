"""Proofs for moving a grouped ClickHouse lookup outside an existing SELECT."""

from __future__ import annotations

import re

from sqlglot import exp

from datalens_dev_mcp.authoring.selector_sql import require, simple_dictionary


def sql(node) -> str:
    return node.sql(dialect="clickhouse", comments=False)


def string_cast(node):
    return isinstance(node, exp.Anonymous) and node.name == "toString" and len(node.expressions) == 1


def arms(node):
    if isinstance(node, exp.Union):
        require(
            node.args.get("distinct") is False
            and not any(v for k, v in node.args.items() if k not in ("this", "expression"))
        )
        yield from arms(node.this)
        yield from arms(node.expression)
    else:
        if isinstance(node, exp.Subquery):
            require(not any(v for k, v in node.args.items() if k != "this"))
            node = node.this
        require(isinstance(node, exp.Select))
        yield node


def _one(node):
    return isinstance(node, exp.Literal) and node.is_int and node.this == "1"


def _stable_value(node):
    # A bare any() could pick a different label once the plans diverge.
    if not (
        isinstance(node, exp.If) and isinstance(node.args.get("false"), exp.Null) and isinstance(node.this, exp.EQ)
    ):
        return False
    test, result = node.this, node.args["true"]
    key = test.this
    if isinstance(key, exp.ParameterizedAgg) and key.name == "uniqUpTo":
        return (
            len(key.expressions) == 1
            and _one(key.expressions[0])
            and _one(test.expression)
            and isinstance(result, exp.AnyValue)
            and isinstance(result.this, exp.Column)
            and key.args.get("params") == [result.this]
        )
    return (
        isinstance(key, exp.Min)
        and isinstance(test.expression, exp.Max)
        and isinstance(key.this, exp.Column)
        and key.this == test.expression.this
        and result == key
    )


def _declared(table, schema):
    if isinstance(table, exp.Subquery):
        # A derived key is known to be a string only if every non-null arm says so.
        queries = list(arms(table.this))
        outputs = queries[0].selects
        require(all(isinstance(v, exp.Alias) for v in outputs) and all(len(q.selects) == len(outputs) for q in queries))
        return {
            v.alias: "String"
            if all(string_cast(q.selects[i].unalias()) or isinstance(q.selects[i].unalias(), exp.Null) for q in queries)
            else ""
            for i, v in enumerate(outputs)
        }
    require(isinstance(table, exp.Table) and isinstance(table.this, exp.Identifier) and not table.catalog)
    return schema.get(".".join(part.name for part in table.parts), {})


def table_columns(branch, schema):
    return _declared(branch.args["from_"].this, schema)


def _type(node, types):
    if string_cast(node):
        require(isinstance(node.expressions[0], exp.Column))
        return "String"
    require(isinstance(node, exp.Column))
    value = types.get(node.name, "")
    for wrapper in ("LowCardinality", "Nullable"):
        if value.startswith(wrapper + "(") and value.endswith(")"):
            value = value[len(wrapper) + 1 : -1]
    return value


def _scale(name):
    if re.fullmatch(r"U?Int(?:8|16|32|64)", name):
        return 0
    decimal = re.fullmatch(r"Decimal\((\d{1,2}),\s*(\d{1,2})\)", name)
    require(decimal)
    precision, scale = map(int, decimal.groups())
    require(0 <= scale <= precision <= 38 and precision > 0)
    return scale


def _numeric_key(text, scale, target):
    if scale == target:
        return f"toString({text})"
    # Dropping scale must never make 1.5 match 1. The other side cannot
    # contain the lost fraction. Scaling down also avoids decimal overflow.
    short = f"toDecimal128({text}, {target})"
    return f"if({text} = {short}, toString({short}), NULL)"


def equality(join, fact, schema):
    on = join.args["on"]
    group = join.this.this
    key = next(v.this for v in group.selects if v.alias == on.expression.name)
    types = table_columns(group, schema)
    left, right = _type(on.this, fact), _type(key, types)
    lhs, rhs = sql(on.this), sql(on.expression)
    if left == right == "String":
        return lhs, rhs
    a, b = _scale(left), _scale(right)
    target = min(a, b)
    return _numeric_key(lhs, a, target), _numeric_key(rhs, b, target)


def checked_lookup(join, schema):
    """A non-filtering equality with at most one deterministic result per key."""
    require(simple_dictionary(join, allow_any=True) and join.this.alias)
    require(not any(v for k, v in join.args.items() if k not in {"this", "on", "side", "kind"}))
    source = join.this.this
    require(not any(v for k, v in source.args.items() if k not in {"expressions", "from_", "group"}))
    table = source.args["from_"].this
    require(isinstance(table, exp.Table) and isinstance(table.this, exp.Identifier))
    require(not any(v for k, v in table.args.items() if k not in {"this", "db", "alias"}))
    require(not join.this.args["alias"].args.get("columns"))
    types = table_columns(source, schema)
    key = join.args["on"].expression.name
    for value in source.selects:
        if value.alias != key:
            require(_stable_value(value.this))
            continue
        key_expression = value.this
        require(
            isinstance(key_expression, exp.Column)
            or (string_cast(key_expression) and isinstance(key_expression.expressions[0], exp.Column))
        )
        if source.args["group"].expressions[0] != key_expression:
            # GROUP BY output_alias can also bind a physical column of that name.
            require(types and key not in types)


def chain_equality(parent, child, schema):
    """A unique GROUP BY key must remain unique in the join's comparison domain."""
    group = parent.this.this
    types = table_columns(group, schema)
    values = {v.alias: v.this.args["true"].this for v in group.selects if isinstance(v.this, exp.If)}
    on = child.args["on"]
    right = child.this.this
    key = next(v.this for v in right.selects if v.alias == on.expression.name)
    require(_type(key, table_columns(right, schema)) == "String")
    # A nullable parent value never matches the child when the parent is absent.
    left = on.this
    require(all(col.name in values for col in left.find_all(exp.Column)))
    if string_cast(left):
        require(isinstance(left.expressions[0], exp.Column))
        return
    if isinstance(left, exp.If):
        require(
            isinstance(left.this, exp.EQ)
            and isinstance(left.this.this, exp.Column)
            and isinstance(left.this.expression, exp.Literal)
        )
        parts = [left.args["true"], left.args["false"]]
    else:
        parts = [left]
    require(all(isinstance(col, exp.Column) and _type(values[col.name], types) == "String" for col in parts))


def gate(expr, fact):
    """Return (local value, remote presence flag) for IF(test, fact, NULL)."""
    require(isinstance(expr, exp.Cast) and isinstance(expr.this, exp.If))
    test = expr.this.this
    value = expr.this.args["true"]
    require(isinstance(expr.this.args.get("false"), exp.Null))
    require(isinstance(value, exp.Anonymous) and len(value.expressions) == 1)
    arg = value.expressions[0]
    require(isinstance(arg, exp.Column) and arg.name in fact)
    if value.name == "toFloat64":
        _scale(_type(arg, fact))
        require(sql(expr.args["to"]) == "Nullable(Float64)")
    else:
        require(string_cast(value) and sql(expr.args["to"]) == "Nullable(String)")

    # On a miss the nullable lookup values are all NULL. Every accepted
    # comparison is then unknown, so the original IF returns NULL.
    def check(term):
        if isinstance(term, (exp.And, exp.Or)):
            check(term.this)
            check(term.expression)
        elif isinstance(term, exp.Paren):
            check(term.this)
        else:
            require(
                isinstance(term, (exp.EQ, exp.NEQ))
                and isinstance(term.this, exp.Column)
                and isinstance(term.expression, exp.Literal)
            )

    check(test)
    return (f"CAST({sql(value)} AS {sql(expr.args['to'])})", f"CAST(if({sql(test)}, '1', NULL) AS Nullable(String))")
