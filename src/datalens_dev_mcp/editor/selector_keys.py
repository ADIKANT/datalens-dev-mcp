"""A comparison draft for a dated fact and a grouped, event-level lookup."""
from __future__ import annotations

import re

from sqlglot import exp

from datalens_dev_mcp.api.sql_analysis import statements
from datalens_dev_mcp.authoring.selector_sql import require, simple_dictionary
from datalens_dev_mcp.editor.selector_projection import _encode, _literal, _object, _properties
from datalens_dev_mcp.editor.selector_sql import _HEADER, _SLOT, _TAIL, _branches

_DATE = r"(?:\{\{[a-zA-Z_]\w*\}\}|toDate\('\d{4}-\d\d-\d\d'\))"
_END = rf"toYYYYMMDD\((?:{_DATE}|subtractYears\({_DATE},\s*1\))\)"
_TEXT = {"String", "Nullable(String)"}


def _physical(node, tables):
    require(isinstance(node, exp.Table) and set(node.args) == {"db", "this"})
    require(all(isinstance(p, exp.Identifier) and not p.quoted for p in node.parts))
    name = f"{node.db}.{node.name}"
    require(re.fullmatch(r"[a-zA-Z_]\w*\.[a-zA-Z_]\w*", name))
    return name, tables[name]


def _label(body, value, schema):
    require(isinstance(value, exp.If) and isinstance(value.this, exp.EQ))
    check, label = value.this.this, value.args["true"]
    require(
        isinstance(check, exp.AnonymousAggFunc) and check.name == "uniqExact"
        and value.this.expression == exp.Literal.number(1)
        and isinstance(label, exp.AnyValue) and isinstance(label.this, exp.Column)
        and not label.this.table and check.expressions == [label.this]
        and isinstance(value.args["false"], exp.Null) and schema.get(label.this.name) in _TEXT
    )
    # Only this comparison needs the distinction 0 / 1 / more than 1.
    # Keep the state bounded even if a JS dictionary pass skips the new WHERE.
    position = check.expressions[0].this.meta["start"]
    call = re.search(r"\buniqExact\s*\(\s*$", body[:position])
    require(call)
    return call.start()


def _restrict(body, source, tables):
    # Only the first direct equality. A key reached through an earlier join
    # needs a different proof, even if it shares a name with a fact column.
    first, *others = source.args["joins"]
    names = simple_dictionary(first)
    require(names and not any(v for k, v in first.args.items() if k not in {"side", "this", "on"}))
    dictionary = first.this.this
    require(not any(v for k, v in dictionary.args.items() if k not in {"expressions", "from_", "group"}))
    fact, left = _physical(source.args["from_"].this, tables)
    table = dictionary.args["from_"].this
    lookup, right = _physical(table, tables)
    condition = source.args["where"].this
    require(isinstance(condition, exp.Between) and isinstance(condition.this, exp.Column) and not condition.this.table)
    day = condition.this.name
    # Skip ordinary dimension lookups in other arms of this option set.
    # The date column is only a hint. Never transfer the date filter:
    # the matching label may have been recorded outside the interval.
    if day not in right:
        return None
    key, field = dictionary.expressions
    eq = first.args["on"]
    require(
        key.alias == eq.expression.name and key.alias not in right and key.this == eq.this
        and isinstance(eq.this, exp.Anonymous) and eq.this.name == "toString"
        and field.alias in {c.name for f in source.expressions for c in f.find_all(exp.Column)}
    )
    column, = eq.this.expressions
    require(isinstance(column, exp.Column) and not column.table and re.fullmatch(r"[\w ]+", column.name))
    span = column.this.meta
    require(body[span["start"]:span["end"] + 1] == f"`{column.name}`")
    require(left.get(column.name) in _TEXT and right.get(column.name) in _TEXT)
    aggregate = _label(body, field.this, right)
    require(day != column.name and day in left and left[day] == right[day] and re.fullmatch(r"[\w ]+", day))
    native = re.fullmatch(r"Nullable\((.+)\)", left[day])
    require(re.fullmatch(r"U?Int(?:32|64)|Decimal\(\d+, *0\)", native[1] if native else left[day]))
    require(not source.args.get("prewhere"))
    output = {key.alias, field.alias}
    require(output.isdisjoint(left))
    for join in others:
        exposed = simple_dictionary(join)
        require(exposed and output.isdisjoint(exposed))
        names.update(exposed)
    aliases = {f.alias for f in source.expressions}
    if clause := source.args.get("with_"):
        require(all(f.args.get("scalar") and not f.find(exp.Select) for f in clause.expressions))
        aliases.update(f.alias for f in clause.expressions)
    require(aliases.isdisjoint(output) and (names | aliases).isdisjoint({day, column.name}) and fact != lookup)
    start = condition.this.this.meta["start"]
    predicate = re.match(rf"`{re.escape(day)}` BETWEEN {_END} AND {_END}(?=\s*\)\s*(?:UNION ALL|$))", body[start:])
    require(predicate)
    # Retain every lookup row for a selected key, including conflicting
    # labels. The original outer join still handles unmatched facts.
    col = f"toString(`{column.name}`)"
    pos = table.this.meta["end"] + 1
    require(body[pos:].lstrip().startswith("GROUP BY "))
    text = f" WHERE {col} IN (SELECT {col} FROM {fact} WHERE {predicate[0]})"
    return pos, text, aggregate, (fact, lookup, day, column.name)


def selector_trial(source, tables):
    """Use only a previously checked, fully consumed indexed selector."""
    config = _properties(_object(source, b"lookup"))
    require("directory" not in config)
    node, query = _literal(config["sql"])
    start, stop = _HEADER.match(query).end(), _TAIL.search(query).start()
    body = query[start:stop]
    parsed, = statements(_SLOT.sub(r"__\1__", body), "clickhouse")
    edits = []
    for branch in _branches(parsed):
        relation = branch.args["from_"].this.this
        if not isinstance(relation, exp.Select) or not relation.args.get("joins"):
            continue
        on = relation.args["joins"][0].args.get("on")
        if not isinstance(on, exp.EQ) or not isinstance(on.this, exp.Anonymous):
            continue
        if edit := _restrict(body, relation, tables):
            edits.append(edit)
    require(len({identity for _, _, _, identity in edits}) == 1)
    for pos, change, aggregate, _ in sorted(edits, reverse=True):
        body = body[:pos] + change + body[pos:]
        body = body[:aggregate] + "uniqUpTo(1)" + body[aggregate + len("uniqExact"):]
    require(len(statements(_SLOT.sub(r"__\1__", body), "clickhouse")) == 1)
    return (node.start_byte, node.end_byte, _encode(node, query[:start] + body + query[stop:])), len(edits)
