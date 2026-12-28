"""Project optional one-row lookups. Preserve the original fact SQL and its predicates."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from sqlglot import TokenType as T
from sqlglot import exp

from datalens_dev_mcp.api.sql_analysis import statements
from datalens_dev_mcp.authoring.selector_sql import Unsupported, columns, require, token_levels
from datalens_dev_mcp.dataset.lookup_keys import (
    arms,
    chain_equality,
    checked_lookup,
    equality,
    gate,
    sql,
    string_cast,
    table_columns,
)


@dataclass
class Lookup:
    key: str
    query: str
    labels: list[str]
    flags: list[str]
    extra_keys: tuple[str, ...] = ()

    @property
    def keys(self):
        return (self.key, *self.extra_keys)


@dataclass
class Projection:
    query: str
    lookups: list[Lookup]
    removed: int
    defaults: dict[str, str]
    retained_key_joins: int
    columns: tuple[str, ...]


def retained_key_joins(nodes):
    """Count surviving joins with IN subqueries on the right. Do not infer a safe date range."""
    return sum(
        any(test.args.get("query") is not None for test in join.this.find_all(exp.In))
        for node in nodes
        for join in node.find_all(exp.Join)
    )


@dataclass
class _Choice:
    joins: set[str]
    left: str
    right: str
    source: str
    local: dict[str, str] = field(default_factory=dict)
    remote: dict[str, str] = field(default_factory=dict)
    flags: set[str] = field(default_factory=set)


def _only(statement):
    (query,) = statements(statement, "clickhouse")
    return query


class _Branch:
    """Token ranges for a single flat SELECT, possibly inside parentheses."""

    def __init__(self, source, levels, start, end, node):
        self.node = node
        self.start, self.end = start, end
        self.joins = {j.this.alias: j for j in node.args.get("joins") or []}
        require(node.args["from_"].this.alias_or_name not in self.joins)
        require(
            not any(
                v
                for k, v in node.args.items()
                if k not in {"expressions", "from_", "joins", "with_", "where", "prewhere"}
            )
        )
        require(all(isinstance(e, exp.Alias) and not e.find(exp.Star) for e in node.selects))
        self.fields = {e.alias: e for e in node.selects}
        require(len(self.fields) == len(node.selects) and len(self.joins) == len(node.args.get("joins") or []))
        outer = [t for t in levels[0] if start <= t.start < end]
        if outer[0].token_type == T.L_PAREN:
            require(len(outer) == 2 and outer[-1].token_type == T.R_PAREN)
            stop = outer[-1].start
            tokens = [t for t in levels[1] if start <= t.start < stop]
        else:
            tokens, stop = outer, end
        (select,) = [t for t in tokens if t.token_type == T.SELECT]
        (origin,) = [t for t in tokens if t.token_type == T.FROM and t.start > select.start]
        self.fields_end = origin.start
        commas = [t.start for t in tokens if select.end < t.start < origin.start and t.token_type == T.COMMA]
        require(len(commas) == len(self.fields) - 1)
        self.ranges = dict(
            zip(
                self.fields,
                zip([select.end + 1] + [i + 1 for i in commas], [*commas, origin.start], strict=True),
                strict=True,
            )
        )
        offsets = [i for i, t in enumerate(tokens) if t.start > origin.start and t.token_type == T.JOIN]
        require(len(offsets) == len(self.joins))
        spans = [i - (2 if tokens[i - 1].token_type == T.ANY else 1) for i in offsets]
        require(all(tokens[i].token_type == T.LEFT for i in spans))
        last = next((t.start for t in tokens if t.start > origin.start and t.token_type in {T.WHERE, T.PREWHERE}), stop)
        starts = [tokens[i].start for i in spans]
        self.bounds = dict(
            zip(self.joins, zip(starts, [*starts[1:], last] if starts else [], strict=True), strict=True)
        )
        self.tables = {}
        self.text = {}
        for name, offset in zip(self.joins, offsets, strict=True):
            require(name and self.joins[name].side == "LEFT")
            on = next(t for t in tokens[offset + 1 :] if t.token_type == T.ON)
            a, b = self.bounds[name]
            require(a < on.start < b)
            self.tables[name] = source[tokens[offset].end + 1 : on.start].strip()
            self.text[name] = source[a:b].strip()
        self.drop = set()
        self.changes = {}
        self.keys = []

    def edits(self):
        expected = self.node.copy()
        for name in self.drop:
            yield (*self.bounds[name], "")
        if self.drop:
            expected.set("joins", [j for j in expected.args["joins"] if j.this.alias not in self.drop] or None)
        for expr in expected.selects:
            if expr.alias in self.changes:
                text = f"{self.changes[expr.alias]} AS {sql(expr.args['alias'])}"
                yield (*self.ranges[expr.alias], " " + text + "\n")
                expr.set("this", _only("SELECT " + text).selects[0].this.copy())
        if self.keys:
            text = ",\n".join(self.keys)
            yield (self.fields_end, self.fields_end, ",\n" + text + "\n")
            for e in _only("SELECT " + text).selects:
                expected.append("expressions", e.copy())
        self.expected = expected


def _string(node):
    return isinstance(node, exp.Literal) and node.is_string


def _label(expr, names):
    """Evaluate a missing lookup locally, including fallback to the original fact code."""
    require(isinstance(expr, exp.Cast) and sql(expr.args["to"]) == "Nullable(String)")
    label = expr.this
    guard = None
    otherwise = None
    if isinstance(label, exp.Anonymous) and label.name == "multiIf":
        guard, label, otherwise = label.expressions
        require(
            isinstance(guard, exp.In)
            and isinstance(guard.this, exp.Column)
            and guard.expressions
            and all(_string(v) for v in guard.expressions)
            and names.isdisjoint(columns(guard))
            and isinstance(otherwise, (exp.Column, exp.Null))
            and names.isdisjoint(columns(otherwise))
        )
    require(isinstance(label, exp.Coalesce) and len(label.expressions) == 1 and _string(label.expressions[0]))
    blank = sql(label.expressions[0])
    test = label.this
    require(
        isinstance(test, exp.Nullif)
        and _string(test.expression)
        and not test.expression.this
        and string_cast(test.this)
    )
    arg = test.this.expressions[0]

    def clean(node):
        return f"ifNull(nullIf(toString({sql(node)}), ''), {blank})"

    if isinstance(arg, exp.Coalesce):
        (fallback,) = arg.expressions
        require(
            (
                isinstance(fallback, exp.Column)
                or (string_cast(fallback) and isinstance(fallback.expressions[0], exp.Column))
            )
            and names.isdisjoint(columns(fallback))
        )
        arg = arg.this
        local = clean(fallback)
        remote = f"if(isNull({sql(arg)}), NULL, {clean(arg)})"
    else:
        local = blank
        remote = clean(arg)
    require(isinstance(arg, exp.Column) and arg.name in names)
    if guard is not None:
        local = f"if({sql(guard)}, {local}, {sql(otherwise)})"
    return (
        f"CAST({local} AS Nullable(String))",
        f"CAST({remote} AS Nullable(String))",
        sql(guard) if guard is not None else None,
    )


def _choice(branch, name, parent, values, fact, schema):
    first = parent or name
    used = {first, name}
    for key in used:
        checked_lookup(branch.joins[key], schema)
    left, right = equality(branch.joins[first], fact, schema)
    source = branch.tables[first]
    if parent:
        chain_equality(branch.joins[parent], branch.joins[name], schema)
        source += "\n" + branch.text[name]
    require("{{" not in source)
    move = _Choice(used, left, right, source)
    names = set.union(*(values[alias] for alias in used))
    keys = {branch.joins[k].args["on"].expression.name for k in used}
    guards = set()
    for col, expr in branch.fields.items():
        refs = columns(expr)
        if not refs & values[name]:
            continue
        # A non-nullable key can yield a type default instead of NULL on
        # an unmatched LEFT JOIN. Only the nullable values may be lifted.
        require(not refs & (set.union(*values.values()) - names) and refs.isdisjoint(keys))
        require((refs - names) <= fact.keys())
        value = expr.this
        if isinstance(value, exp.Cast) and isinstance(value.this, exp.If):
            require(columns(value.this.this) <= names)
            local, remote = gate(value, fact)
            move.flags.add(col)
            guards.add(None)
        else:
            local, remote, guard = _label(value, names)
            guards.add(guard)
        move.local[col], move.remote[col] = local, remote
    require(move.remote and len(guards) == 1)
    if guard := guards.pop():
        move.left = f"if({guard}, {left}, NULL)"
    return move


def _choices(branch, schema):
    """Keep predicates and the whole dependency chain of every retained join."""
    node = branch.node
    if not branch.joins:
        return {}
    # The generated source is a separate statement. Never resolve an
    # outer CTE or scalar alias against a similarly named physical column.
    scope = node.args.get("with_")
    captured = {v.alias for v in scope.expressions} if scope else set()
    fact = table_columns(node, schema)
    values = {}
    for name, j in branch.joins.items():
        require(
            isinstance(j.this, exp.Subquery)
            and isinstance(j.this.this, exp.Select)
            and all(v.alias for v in j.this.this.selects)
            and j.args.get("on")
        )
        values[name] = {v.alias for v in j.this.this.selects}
    refs = set.union(*values.values())
    require(sum(map(len, values.values())) == len(refs))
    rest = node.copy()
    rest.set("joins", None)
    rest.set("expressions", [])
    outside = {v.name for v in rest.find_all(exp.Identifier)}
    # Source SQL may use SELECT aliases elsewhere, even before their declaration.
    expressions = [*node.selects, *(j.args["on"] for j in branch.joins.values())]
    observed = outside | {v.name for e in expressions for v in e.find_all(exp.Column) if not v.table}
    blocked = set()
    children = defaultdict(set)
    parents = defaultdict(set)
    for name, labels in values.items():
        table = branch.joins[name].this
        if (
            any(v.name in captured for v in table.find_all(exp.Identifier))
            or not labels.isdisjoint(outside | set(fact) | set(branch.fields))
            or any(not labels.isdisjoint(columns(j.this)) for other, j in branch.joins.items() if other != name)
        ):
            blocked.add(name)
        for child, j in branch.joins.items():
            if child != name and columns(j.args["on"]) & labels:
                children[name].add(child)
                parents[child].add(name)
        for expr in expressions:
            for col in expr.find_all(exp.Column):
                if col.name == name or (col.name in labels and col.table != name and (col.table or not fact)):
                    blocked.add(name)
                if col.name in labels and isinstance(expr, exp.Alias) and expr.alias in observed:
                    blocked.add(name)
    choices = {}
    for name, j in branch.joins.items():
        if name in blocked or children[name] or len(parents[name]) > 1:
            continue
        parent = next(iter(parents[name]), None)
        if parent and (parent in blocked or parents[parent]):
            continue
        try:
            choices[name] = _choice(branch, name, parent, values, fact, schema)
        except Unsupported:
            continue
    # A parent may be lifted into several independent leaves only when
    # there is no other consumer of it in the original SELECT.
    for parent, kids in children.items():
        if not kids:
            continue
        uses = {col for col, e in branch.fields.items() if columns(e) & values[parent]}
        if not kids <= choices.keys() or any(sum(col in choices[k].remote for k in kids) != 1 for col in uses):
            for k in kids:
                choices.pop(k, None)
    return choices


def _append_lookup(branches, selected, key):
    labels = sorted(set.union(*(set(c.remote) - c.flags for c in selected.values())))
    flags = sorted(set.union(*(c.flags for c in selected.values())))
    require(not set(labels) & set(flags))
    # A flag can only guard a field that is NULL in every inactive arm.
    for i, b in enumerate(branches):
        for name in flags:
            if i not in selected or name not in selected[i].flags:
                expr = b.fields[name].this
                require(isinstance(expr, exp.Cast) and isinstance(expr.this, exp.Null))
    # Emit identical lookup tables once. Distinct key spaces receive a
    # constant prefix on both sides, never a sentinel for a NULL key.
    variants = {}
    matches = {}
    for i, c in selected.items():
        outputs = ",\n".join(
            f"{c.remote.get(name, 'CAST(NULL AS Nullable(String))')} AS {sql(branches[i].fields[name].args['alias'])}"
            for name in labels + flags
        )
        variant = (c.right, outputs, c.source)
        matches[i] = variants.setdefault(variant, len(variants))

    def expression(text, index):
        if index is not None and len(variants) > 1:
            text = f"concat('{index}|', {text})"
        return f"CAST({text} AS Nullable(String)) AS {key}"

    queries = [
        f"SELECT {expression(right, index)},\n{outputs}\nFROM {source}"
        for (right, outputs, source), index in variants.items()
    ]
    statement = "\nUNION ALL\n".join(queries)
    require(all([v.alias for v in part.selects] == [key, *labels, *flags] for part in arms(_only(statement))))
    for i, branch in enumerate(branches):
        if i in selected:
            c = selected[i]
            require(not set(c.local) & branch.changes.keys())
            branch.drop.update(c.joins)
            branch.changes.update(c.local)
            branch.keys.append(expression(c.left, matches[i]))
        else:
            branch.keys.append(expression("NULL", None))
    return Lookup(key, statement, labels, flags)


def _branches(source, tree):
    nodes = list(arms(tree))
    levels = token_levels(source)
    marks = [
        (t.start, levels[0][i + 1].end + 1)
        for i, t in enumerate(levels[0])
        if t.token_type == T.UNION and levels[0][i + 1].token_type == T.ALL
    ]
    require(len(nodes) == len(marks) + 1)
    branches = [
        _Branch(source, levels, marks[i - 1][1] if i else 0, marks[i][0] if i < len(marks) else len(source), node)
        for i, node in enumerate(nodes)
    ]
    require(all(list(b.fields) == list(branches[0].fields) for b in branches))
    return branches


def _apply(source, branches):
    edits = [e for b in branches for e in b.edits()]
    # At the end of a SELECT a final replacement and an insertion can touch.
    for start, end, replacement in sorted(edits, reverse=True):
        source = source[:start] + replacement + source[end:]
    parsed = _only(source)
    require(list(arms(parsed)) == [b.expected for b in branches])
    return source, parsed


def split_lookups(source, schema):
    """Only verified edits in the top SELECTs. Reparse and compare every retained expression."""
    tree = _only(source)
    if isinstance(tree, exp.Select) and not tree.args.get("joins"):
        from datalens_dev_mcp.dataset.lookup_cte import nested_lookups

        return nested_lookups(source, tree, schema)
    branches = _branches(source, tree)
    groups = defaultdict(dict)
    for i, b in enumerate(branches):
        for name, choice in _choices(b, schema).items():
            groups[name][i] = choice
    used = {v.name.casefold() for v in tree.find_all(exp.Identifier)}
    seen = set()
    lookups = []
    for selected in groups.values():
        key = f"dl_lookup_{len(lookups) + 1}"
        require(key not in used)
        fields = set.union(*(set(v.remote) for v in selected.values()))
        require(seen.isdisjoint(fields))
        seen.update(fields)
        lookups.append(_append_lookup(branches, selected, key))
    require(lookups)
    source, parsed = _apply(source, branches)
    actual = list(arms(parsed))
    # Share hidden fallback fields only when their complete, ordered
    # expressions agree across all UNION arms.
    positions = {name: i for i, name in enumerate(branches[0].fields)}
    same = {}
    defaults = {}
    for lookup in lookups:
        for name in lookup.labels:
            signature = tuple(part.selects[positions[name]].this for part in actual)
            defaults[name] = same.setdefault(signature, name)
    columns = tuple(v.alias_or_name for v in actual[0].selects)
    return Projection(source, lookups, sum(len(b.drop) for b in branches), defaults, retained_key_joins(actual), columns)
