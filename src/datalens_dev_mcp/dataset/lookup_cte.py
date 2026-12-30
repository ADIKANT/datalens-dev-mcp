"""Grouped CTEs inside a field-renaming SELECT, including composite native keys."""

from collections import Counter

from sqlglot import TokenType as T
from sqlglot import exp

from datalens_dev_mcp.authoring.selector_sql import Unsupported, require, token_levels
from datalens_dev_mcp.dataset.lookup_keys import sql, string_cast, table_columns
from datalens_dev_mcp.dataset.lookup_sql import (
    Lookup,
    Projection,
    _apply,
    _branches,
    _only,
    _string,
    retained_key_joins,
)


def _stable(value):
    if isinstance(value, exp.ArgMin):
        # Equal winning tuples must also imply equal labels.
        return (
            string_cast(value.this)
            and isinstance(value.this.expressions[0], exp.Column)
            and isinstance(value.expression, exp.Struct)
            and value.this.expressions[0] in value.expression.expressions
            and all(isinstance(t, exp.Column) for t in value.expression.expressions)
        )
    if not isinstance(value, exp.If) or not isinstance(value.this, exp.EQ):
        return False
    check = value.this.this
    result = value.args["true"]
    return (
        isinstance(check, exp.AnonymousAggFunc)
        and check.name == "uniqExact"
        and value.this.expression == exp.Literal.number(1)
        and _string(value.args["false"])
        and isinstance(result, exp.Min)
        and check.expressions == [result.this]
        and isinstance(result.this, exp.Trim)
    )


def _string_key(node, physical):
    if isinstance(node, exp.Upper):
        require(isinstance(node.this, exp.Trim))
        node = node.this.this
    if string_cast(node):
        require(isinstance(node.expressions[0], exp.Column))
    else:
        require(isinstance(node, exp.Column) and physical.get(node.name) in {"String", "Nullable(String)"})


def _keys(cte, join, schema):
    physical = table_columns(cte, schema)
    group = cte.args["group"]
    require(
        physical
        and group.expressions
        and all(isinstance(v, exp.Column) for v in group.expressions)
        and not any(v for k, v in group.args.items() if k != "expressions")
    )
    keys = {v.name for v in group.expressions}
    require(keys.isdisjoint(physical) and keys <= {v.alias for v in cte.selects})
    for value in cte.selects:
        if value.alias in keys:
            _string_key(value.this, physical)
        else:
            require(_stable(value.this))
    condition = join.args["on"]
    pairs = list(condition.flatten()) if isinstance(condition, exp.And) else [condition]
    require(len(keys) == len(pairs))
    for pair in pairs:
        require(
            isinstance(pair, exp.EQ)
            and isinstance(pair.expression, exp.Column)
            and pair.expression.table == join.this.alias
            and pair.expression.name in keys
        )
        keys.remove(pair.expression.name)
        _string_key(pair.this, {})
    return pairs


def _clean(node):
    return f"ifNull(trim(toString({sql(node)})), '')"


def _value(expr, alias, base):
    require(
        isinstance(expr, exp.Coalesce)
        and expr.expressions == [exp.Literal.string("")]
        and isinstance(expr.this, exp.Trim)
        and string_cast(expr.this.this)
    )
    require(
        all(
            isinstance(
                n,
                (
                    exp.Coalesce,
                    exp.Nullif,
                    exp.Trim,
                    exp.Identifier,
                    exp.Column,
                    exp.Literal,
                    exp.EQ,
                    exp.Or,
                    exp.Upper,
                    exp.In,
                    exp.If,
                ),
            )
            or (isinstance(n, exp.Anonymous) and n.name in {"toString", "multiIf"})
            for n in expr.walk()
        )
    )
    arg = expr.this.this.expressions[0]
    guard = None
    if isinstance(arg, exp.Column):
        require(arg.table == alias)
        return "''", _clean(arg), guard
    if isinstance(arg, exp.Anonymous) and arg.name == "multiIf":
        *steps, arg = arg.expressions
        require(
            steps
            and len(steps) % 2 == 0
            and all(_string(n) for n in steps[1::2])
            and all(v.table == base for n in steps for v in n.find_all(exp.Column))
        )
        guard = "multiIf(" + "".join(f"{sql(n)}, 0, " for n in steps[::2]) + "1)"
    require(
        isinstance(arg, exp.Coalesce)
        and isinstance(arg.this, exp.Nullif)
        and arg.this.expression == exp.Literal.string("")
        and isinstance(arg.this.this, exp.Column)
        and arg.this.this.table == alias
    )
    (default,) = arg.expressions
    require(_string(default) or (isinstance(default, exp.Column) and default.table == base))
    local = expr.transform(lambda n: default.copy() if n == arg else n)
    # Preserve the distinction between an empty label and one that becomes
    # empty only after trimming (the latter does not use the fallback).
    remote = f"trim(toString({sql(arg.this)}))"
    return sql(local), remote, guard


def _definitions(node, tokens, source):
    require(not node.args["with_"].args.get("recursive"))
    defs = {}
    constants = []
    for cte in node.args["with_"].expressions:
        require(cte.alias not in defs)
        if cte.args.get("scalar"):
            val = cte.this
            require(
                isinstance(val, exp.Literal)
                or (
                    isinstance(val, exp.Anonymous)
                    and val.name in {"toUInt32", "toInt32"}
                    and all(isinstance(v, exp.Literal) for v in val.expressions)
                )
            )
            constants.append(f"{sql(val)} AS {sql(cte.args['alias'].this)}")
        else:
            start = cte.args["alias"].this.meta["start"]
            i = next(i for i, t in enumerate(tokens) if t.start == start)
            left, right = tokens[i + 2 : i + 4]
            require(left.token_type == T.L_PAREN and right.token_type == T.R_PAREN)
            statement = source[left.end + 1 : right.start].strip()
            require(isinstance(cte.this, exp.Select) and _only(statement) == cte.this)
            defs[cte.alias] = cte.this, statement
    return defs, "WITH " + ", ".join(constants) + "\n" if constants else ""


def _root_with(child, clause, detached, source, tokens, start):
    # Any other reference, even in another CTE or UNION arm, keeps the definition.
    names = Counter(
        v.name.casefold() for tree in (child, clause) for v in tree.find_all(exp.Identifier, exp.Var)
        if not (isinstance(v.parent, exp.Table) and v.parent.db and v.parent.this is v)
    )
    marker = tokens[0]
    require(marker.token_type == T.WITH)
    edges = [marker.end + 1, *(t.end + 1 for t in tokens if t.token_type == T.COMMA), start + 1]
    require(len(edges) == len(clause.expressions) + 1)
    keep, fragments = [], []
    for idx, item in enumerate(clause.expressions):
        if item.alias in detached and names[item.alias.casefold()] == 1:
            continue
        # Keep the original literal syntax, quoting and whitespace of other entries.
        fragments.append(source[edges[idx] : edges[idx + 1] - 1])
        keep.append(item)
    if not keep:
        return ""
    clause.set("expressions", keep)
    child.set("with_", clause)
    return source[marker.start : marker.end + 1] + " " + ",".join(fragments).strip() + "\n"


def _lookup(branch, join, definitions, constants, schema, rename, key):
    alias, base = join.this.alias, branch.node.args["from_"].this.alias
    require(base and alias and isinstance(join.this, exp.Table) and not join.this.db and not join.kind)
    require(join.this.name in definitions and not join.this.args["alias"].args.get("columns"))
    require(not any(v for k, v in join.args.items() if k not in {"this", "on", "side"}))
    cte, statement = definitions[join.this.name]
    require(cte.args["from_"].this.db and all(isinstance(v, exp.Alias) for v in cte.selects))
    require(len({v.alias for v in cte.selects}) == len(cte.selects))
    require(not any(v for k, v in cte.args.items() if k not in {"expressions", "group", "from_", "where"}))
    require(
        isinstance(cte.args["from_"].this, exp.Table)
        and all(
            isinstance(
                v,
                (
                    exp.Select,
                    exp.From,
                    exp.Table,
                    exp.Where,
                    exp.Group,
                    exp.Alias,
                    exp.Column,
                    exp.Identifier,
                    exp.If,
                    exp.EQ,
                    exp.LTE,
                    exp.Literal,
                    exp.Trim,
                    exp.Min,
                    exp.Upper,
                    exp.ArgMin,
                    exp.Struct,
                ),
            )
            or string_cast(v)
            or (isinstance(v, exp.AnonymousAggFunc) and v.name == "uniqExact")
            for v in cte.walk()
        )
    )
    pairs = _keys(cte, join, schema)
    require(all(v.table == base for pair in pairs for v in pair.this.find_all(exp.Column)))
    rest = branch.node.copy()
    rest.set("expressions", [])
    rest.set("joins", [j for j in rest.args["joins"] if j.this.alias != alias])
    require(not any(c.table == alias for c in rest.find_all(exp.Column)))
    fields = {v.alias for v in cte.selects}
    require(all(c.table or c.name not in fields | set(branch.fields) for c in branch.node.find_all(exp.Column)))
    labels, local, remote, guards = [], {}, [], set()
    for name, expr in branch.fields.items():
        names = {c.name for c in expr.find_all(exp.Column) if c.table == alias}
        if not names:
            continue
        require(name in rename and names <= fields and names.isdisjoint(p.expression.name for p in pairs))
        value, label, guard = _value(expr.this, alias, base)
        local[name] = value
        guards.add(guard)
        labels.append(rename[name])
        remote.append(f"CAST({label} AS Nullable(String)) AS {sql(exp.to_identifier(rename[name], quoted=True))}")
    require(labels and len(guards) == 1)
    guard = guards.pop()
    keys = [key] + [key + "_" + str(n) for n in range(2, len(pairs) + 1)]
    inputs = []
    for name, pair in zip(keys, pairs, strict=True):
        left = sql(pair.this)
        if guard:
            left = f"if({guard}, {left}, NULL)"
        inputs.append(f"CAST({left} AS Nullable(String)) AS {name}")
        remote.append(f"CAST({sql(pair.expression)} AS Nullable(String)) AS {name}")
    text = "SELECT " + ",\n".join(remote) + f"\nFROM ({constants}{statement}) AS {sql(join.this.args['alias'].this)}"
    require([v.alias for v in _only(text).selects] == labels + keys)
    return Lookup(key, text, labels, [], tuple(keys[1:])), local, inputs


def nested_lookups(source, tree, schema):
    """Factor lookups of the leading SELECT. All other UNION arms keep their original values."""
    require(not any(v for k, v in tree.args.items() if k not in {"expressions", "from_"}))
    nested = tree.args["from_"].this
    require(isinstance(nested, exp.Subquery) and nested.this.args.get("with_"))
    require(nested.alias and not nested.args["alias"].args.get("columns"))
    require(all(isinstance(e, exp.Alias) and not e.find(exp.Star) for e in tree.selects))
    require(len({e.alias for e in tree.selects}) == len(tree.selects))
    levels = token_levels(source)
    (origin,) = [t for t in levels[0] if t.token_type == T.FROM]
    (end,) = [t.start for t in levels[0] if t.start > origin.start and t.token_type == T.R_PAREN]
    start = next(t.start for t in levels[1] if t.start > origin.start and t.token_type == T.SELECT)
    inner = source[start:end]
    definitions, constants = _definitions(nested.this, levels[1], source)
    body = nested.this.copy()
    body.set("with_", None)
    require(_only(inner) == body)
    branches = _branches(inner, body)
    first = branches[0]
    rename = {v.this.name: v.alias for v in tree.selects if isinstance(v, exp.Alias) and isinstance(v.this, exp.Column)}
    # An outer calculation or WHERE that reuses a raw label would see only the fallback.
    used = Counter(col.name for item in tree.selects for col in item.find_all(exp.Column))
    unqualified = {v.name for e in tree.selects for v in e.find_all(exp.Column) if not v.table}
    rename = {k: v for k, v in rename.items() if used[k] == 1 and (v == k or v not in unqualified)}
    seen = {v.name.casefold() for v in tree.find_all(exp.Identifier)}
    lookups = []
    for alias, join in first.joins.items():
        try:
            lookup, local, keys = _lookup(
                first, join, definitions, constants, schema, rename, f"dl_lookup_{len(lookups) + 1}"
            )
        except Unsupported:
            continue
        require(seen.isdisjoint(lookup.keys) and not first.changes.keys() & local.keys())
        first.changes.update(local)
        first.drop.add(alias)
        first.keys.extend(keys)
        for branch in branches[1:]:
            branch.keys.extend(f"CAST(NULL AS Nullable(String)) AS {k}" for k in lookup.keys)
        lookups.append(lookup)
    require(lookups)
    # Use qualified columns to avoid alias self-reference in the outer SELECT.
    outer = ",\n".join(f"{sql(nested.args['alias'].this)}.{k} AS {k}" for lookup in lookups for k in lookup.keys)
    projected, child = _apply(inner, branches)
    detached = {first.joins[name].this.name for name in first.drop}
    prefix = [t for t in levels[1] if origin.start < t.start < start]
    clause = _root_with(child, nested.this.args["with_"].copy(), detached, source, prefix, start)
    begin = prefix[0].start
    text = source[: origin.start] + ",\n" + outer + "\n" + source[origin.start : begin] + clause + projected + source[end:]
    expected = tree.copy()
    expected.args["from_"].this.set("this", child)
    for item in _only("SELECT " + outer).selects:
        expected.append("expressions", item.copy())
    parsed = _only(text)
    require(parsed == expected)
    columns = tuple(v.alias_or_name for v in parsed.selects)
    defaults = {name: name for lookup in lookups for name in lookup.labels}
    return Projection(text, lookups, len(first.drop), defaults, retained_key_joins([expected]), columns)
