"""ClickHouse list contracts shared by Dataset and Editor authoring."""

from collections import defaultdict

from sqlglot import Dialect, exp
from sqlglot import TokenType as T


class Unsupported(ValueError):
    """No equivalence proof for this option source."""


def require(condition) -> None:
    if not condition:
        raise Unsupported


OPEN = {T.L_PAREN, T.L_BRACKET}
CLOSE = {T.R_PAREN, T.R_BRACKET}


def columns(expression):
    return {part.name for part in expression.find_all(exp.Column)}


def simple_dictionary(join, *, allow_any=False):
    # A right side grouped by the *same* key as the equality can supply
    # at most one matching row. Never drop a many-side or a filtering join.
    if (
        join.side != "LEFT"
        or (join.kind and not (allow_any and join.kind == "ANY"))
        or not isinstance(join.this, exp.Subquery)
        or not isinstance(join.this.this, exp.Select)
        or not isinstance(join.args.get("on"), exp.EQ)
    ):
        return None
    right = join.this.this
    group = right.args.get("group")
    if not group or len(group.expressions) != 1 or any(v for k, v in group.args.items() if k != "expressions"):
        return None
    key = join.args["on"].expression
    if not isinstance(key, exp.Column) or key.table not in ("", join.this.alias):
        return None
    outputs = right.expressions
    if (
        not all(isinstance(x, exp.Alias) for x in outputs)
        or right.find(exp.Explode, exp.Star)
        or right.args.get("joins")
    ):
        return None
    named = {x.alias: x.this for x in outputs}
    if len(named) != len(outputs) or key.name not in named or not set(named).isdisjoint(columns(join.args["on"].this)):
        return None
    by = group.expressions[0]
    if by != named[key.name] and not (isinstance(by, exp.Column) and not by.table and by.name == key.name):
        return None
    return {*named, join.this.alias}


def token_levels(masked, max_level=2):
    levels = defaultdict(list)
    depth = 0
    for t in Dialect.get_or_raise("clickhouse").tokenize(masked):
        require(not t.comments and t.token_type != T.SEMICOLON)
        if t.token_type in CLOSE:
            depth -= 1
        require(0 <= depth < 256)
        if depth <= max_level:
            levels[depth].append(t)
        if t.token_type in OPEN:
            depth += 1
    require(depth == 0)
    return levels
