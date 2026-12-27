"""Narrow an indexed ClickHouse option set, preserving the original SQL spelling.

This is deliberately a projection of a specific list contract, not a general
SQL optimizer. Work on the inner UNION ALL only. In particular, do not round
trip runtime placeholders, quoted identifiers or LIMIT BY through a generator.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from sqlglot import Dialect, exp
from sqlglot import TokenType as T
from sqlglot.errors import SqlglotError

from datalens_dev_mcp.api.sql_analysis import statements


class Unsupported(ValueError):
    """No equivalence proof for this option source."""


def require(condition) -> None:
    if not condition:
        raise Unsupported


_HEADER = re.compile(
    r"\s*SELECT\s+tupleElement\(\s*pick\s*,\s*1\s*\)\s+AS\s+idx\s*,\s*"
    r"tupleElement\(\s*pick\s*,\s*2\s*\)\s+AS\s+label\s+FROM\s*\(", re.IGNORECASE)
_TAIL = re.compile(
    r"\)\s*GROUP\s+BY\s+idx\s*,\s*label\s+ORDER\s+BY\s+idx\s*,\s*label\s+"
    r"LIMIT\s+(\d{1,6})\s+BY\s+idx(?:\s+LIMIT\s+(\d{1,9}))?"
    r"(?:\s+SETTINGS\s+\w+\s*=\s*\d+(?:\s*,\s*\w+\s*=\s*\d+)*)?\s*\Z", re.IGNORECASE)
_SLOT = re.compile(r"\{\{([A-Za-z_]\w*)\}\}")
_OPEN = {T.L_PAREN, T.L_BRACKET}
_CLOSE = {T.R_PAREN, T.R_BRACKET}


@dataclass(frozen=True)
class OptionSet:
    sql: str
    indices: set[int]
    branches: int
    retained: int


def _columns(expression):
    return {part.name for part in expression.find_all(exp.Column)}


def _tag(pair) -> int:
    require(isinstance(pair, exp.Struct) and len(pair.expressions) == 2)
    code = pair.expressions[0]
    require(isinstance(code, exp.Anonymous) and code.name == "toUInt16" and len(code.expressions) == 1)
    number = code.expressions[0]
    require(isinstance(number, exp.Literal) and number.is_int and 0 <= int(number.this) < 65536)
    return int(number.this)


def _map_tag(mapping) -> int:
    require(isinstance(mapping, exp.Transform) and isinstance(mapping.expression, exp.Lambda))
    function = mapping.expression
    index = _tag(function.this)
    require(len(function.expressions) == 1 and function.this.expressions[1] == function.expressions[0])
    group = mapping.this
    require(isinstance(group, exp.CombinedParameterizedAgg) and group.name == "groupUniqArrayIf")
    args = group.args["params"]
    require(len(args) == 2 and isinstance(args[0], exp.Column) and args[0].name == f"q{index}")
    require(all(name == args[0].name or name.startswith("__") for name in _columns(group)))
    return index


def _branches(root):
    if isinstance(root, exp.Union):
        require(root.args.get("distinct") is False and not any(
            v for k, v in root.args.items() if k not in {"this", "expression"}))
        yield from _branches(root.this)
        yield from _branches(root.expression)
    else:
        require(isinstance(root, exp.Select))
        yield root


def _simple_dictionary(join):
    # A right side grouped by the *same* key as the equality can supply
    # at most one matching row. Never drop a many-side or a filtering join.
    if (join.side != "LEFT" or join.kind or not isinstance(join.this, exp.Subquery)
            or not isinstance(join.this.this, exp.Select) or not isinstance(join.args.get("on"), exp.EQ)):
        return None
    right = join.this.this
    group = right.args.get("group")
    if not group or len(group.expressions) != 1 or any(
            v for k, v in group.args.items() if k != "expressions"):
        return None
    key = join.args["on"].expression
    if not isinstance(key, exp.Column) or key.table not in ("", join.this.alias):
        return None
    outputs = right.expressions
    if (not all(isinstance(x, exp.Alias) for x in outputs) or right.find(exp.Explode, exp.Star)
            or right.args.get("joins")):
        return None
    named = {x.alias: x.this for x in outputs}
    if (len(named) != len(outputs) or key.name not in named
            or not set(named).isdisjoint(_columns(join.args["on"].this))):
        return None
    by = group.expressions[0]
    if by != named[key.name] and not (isinstance(by, exp.Column) and not by.table and by.name == key.name):
        return None
    return {*named, join.this.alias}


def _live_joins(source, protected):
    joins = source.args.get("joins") or []
    rest = source.copy()
    rest.set("joins", None)
    used = protected | {v.name for v in rest.find_all(exp.Identifier)}
    retained = [True] * len(joins)
    for i in reversed(range(len(joins))):
        join = joins[i]
        names = _simple_dictionary(join)
        if names and names.isdisjoint(used):
            retained[i] = False
        else:
            # Includes the input key of a dictionary reached through another one.
            used.update(v.name for v in join.find_all(exp.Identifier))
    return retained


def _tokens(masked):
    levels = defaultdict(list)
    depth = 0
    for t in Dialect.get_or_raise("clickhouse").tokenize(masked):
        require(not t.comments and t.token_type != T.SEMICOLON)
        if t.token_type in _CLOSE:
            depth -= 1
        require(0 <= depth < 256)
        if depth <= 2:
            levels[depth].append(t)
        if t.token_type in _OPEN:
            depth += 1
    require(depth == 0)
    return levels


def _items(text, tokens, start, end, keep):
    stops = [t.start for t in tokens if start < t.start < end and t.token_type == T.COMMA]
    require(len(stops) + 1 == len(keep) and any(keep))
    parts = [text[left+1:right].strip() for left, right in zip([start-1, *stops], [*stops, end], strict=True)]
    return ",\n".join(item for item, take in zip(parts, keep, strict=True) if take)


def _slice(text, levels, left, end, take, joins, drop_blank):
    def at(depth):
        return [t for t in levels[depth] if left <= t.start < end]

    outer, inner, maps = at(0), at(1), at(2)
    require(outer[-1].token_type == T.R_PAREN)
    # Only the flat pick, its arrayConcat arguments and its direct input SELECT.
    start = next(t for t in outer if t.token_type == T.FROM)
    opening, closing = [t for t in inner if t.start < start.start and t.token_type in _OPEN | _CLOSE]
    select = next(t for t in inner if t.token_type == T.SELECT)
    source = next(t for t in inner if t.token_type == T.FROM and t.start > select.start)
    edits = []
    if not all(take):
        projections = [(opening.end + 1, closing.start, maps), (select.end + 1, source.start, inner)]
        for lo, hi, tokens in projections:
            edits.append((lo, hi, " " + _items(text, tokens, lo, hi, take) + "\n"))
    if drop_blank:
        stop = next(t for t in inner if t.start > source.end and t.token_type == T.R_PAREN)
        union, = [t for t in maps if source.end < t.start < stop.start and t.token_type == T.UNION]
        edits.append((union.start, stop.start, ""))
    if not all(joins):
        starts = [inner[j-1].start for j, t in enumerate(inner) if t.token_type == T.JOIN
                  and j and inner[j-1].token_type == T.LEFT]
        require(len(starts) == len(joins))
        final = next((t.start for t in inner if t.start > starts[-1] and t.token_type in (T.PREWHERE, T.WHERE)),
                     outer[-1].start)
        for lo, hi, retained in zip(starts, [*starts[1:], final], joins, strict=True):
            if not retained:
                edits.append((lo, hi, ""))
    raw = text[left:end]
    for lo, hi, replacement in sorted(edits, reverse=True):
        raw = raw[:lo-left] + replacement + raw[hi-left:]
    return raw.strip()


def _drop_blank_arm(source, maps):
    """Prune a secondary source only if every live list rejects its empty value."""
    sub = source.args["from_"].this
    if not isinstance(sub, exp.Subquery) or source.args.get("joins"):
        return False
    union = sub.this
    if (not isinstance(union, exp.Union) or union.args.get("distinct") is not False
            or not isinstance(union.left, exp.Select) or not isinstance(union.right, exp.Select)
            or union.left.args.get("with_") or any(
                v for k, v in union.args.items() if k not in {"this", "expression", "with_"})):
        return False
    names = [v.alias for v in union.left.selects]
    if not all(names) or len(set(names)) != len(names) or names != [v.alias for v in union.right.selects]:
        return False
    blank = exp.Literal.string("")
    for field, mapping in zip(source.selects, maps, strict=True):
        value = field.this
        if not isinstance(value, exp.Coalesce) or value.expressions != [blank]:
            return False
        cast = value.this
        if not isinstance(cast, exp.Anonymous) or cast.name != "toString" or len(cast.expressions) != 1:
            return False
        ref = cast.expressions[0]
        if (not isinstance(ref, exp.Column) or ref.name not in names
                or union.right.selects[names.index(ref.name)].this != blank):
            return False
        column, condition = mapping.this.args["params"]
        terms = condition.flatten() if isinstance(condition, exp.And) else [condition]
        if not any(isinstance(t, exp.Anonymous) and t.name == "notEmpty" and t.expressions == [column]
                   for t in terms):
            return False
    left = union.left
    left.set("with_", union.args.get("with_"))
    sub.set("this", left)
    return True


def _project(branch, wanted, protected):
    require(len(branch.selects) == 1 and branch.selects[0].alias == "pick")
    require(not any(v for k, v in branch.args.items() if k not in {"expressions", "from_"}))
    pick = branch.selects[0].this
    if isinstance(pick, exp.Struct):
        index = _tag(pick)
        require(isinstance(pick.expressions[1], exp.Column) and pick.expressions[1].name == f"q{index}")
        return [index], [index in wanted], [], False
    require(isinstance(pick, exp.Explode) and isinstance(pick.this, exp.ArrayConcat))
    array = pick.this
    maps = [array.this, *array.expressions]
    indices = [_map_tag(m) for m in maps]
    require(len(set(indices)) == len(indices))
    source = branch.args["from_"].this
    require(isinstance(source, exp.Subquery) and isinstance(source.this, exp.Select))
    source = source.this
    require(not any(v for k, v in source.args.items() if k not in
                    {"from_", "expressions", "joins", "where", "prewhere", "with_"}))
    require(all(isinstance(f, exp.Alias) for f in source.expressions))
    require([f.alias for f in source.expressions] == [f"q{i}" for i in indices])
    # A discarded expression must not change row multiplicity or run a UDF.
    for field in source.expressions:
        for part in field.walk():
            require(isinstance(part, (exp.Alias, exp.Coalesce, exp.Column, exp.Identifier,
                                       exp.Literal, exp.Nullif, exp.WeekOfYear, exp.DayOfWeekIso))
                    or (isinstance(part, exp.Anonymous) and part.name == "toString"))
    take = [i in wanted for i in indices]
    if not any(take):
        return indices, take, [], False
    keep = [field for field, flag in zip(maps, take, strict=True) if flag]
    array.set("this", keep[0])
    array.set("expressions", keep[1:])
    source.set("expressions", [e for e, flag in zip(source.expressions, take, strict=True) if flag])
    dropped = {f"q{i}" for i in indices if i not in wanted}
    require(dropped.isdisjoint(_columns(source) | protected))
    keep_joins = _live_joins(source, protected)
    if not all(keep_joins):
        source.set("joins", [j for j, flag in zip(source.args["joins"], keep_joins, strict=True) if flag] or None)
    return indices, take, keep_joins, not all(take) and _drop_blank_arm(source, keep)


def project_options(sql: str, wanted: set[int], protected: set[str]) -> OptionSet:
    """Drop unconsumed indices, not the date or search inputs of retained indices."""
    require(0 < len(sql) <= 1_000_000)
    header, tail = _HEADER.match(sql), _TAIL.search(sql)
    require(header and tail and header.end() < tail.start())
    body = sql[header.end():tail.start()]
    # Keep byte-for-byte slices, including JS-expanded scalar placeholders.
    masked = _SLOT.sub(r"__\1__", body)
    require("{" not in masked and "}" not in masked)
    try:
        levels = _tokens(masked)
        rows = statements(masked, "clickhouse")
        require(len(rows) == 1)
        blocks = list(_branches(rows[0]))
        marks = [(t.start, levels[0][i + 1].end + 1) for i, t in enumerate(levels[0]) if t.token_type == T.UNION
                 and levels[0][i + 1].token_type == T.ALL]
        require(len(marks) + 1 == len(blocks))
        indices = set()
        parts = []
        expected = []
        for i, branch in enumerate(blocks):
            fields, take, joins, drop_blank = _project(branch, wanted, protected)
            indices.update(fields)
            if not any(take):
                continue
            left = marks[i-1][1] if i else 0
            end = marks[i][0] if i < len(marks) else len(body)
            if all(take) and all(joins):
                parts.append(body[left:end].strip())
            else:
                parts.append(_slice(body, levels, left, end, take, joins, drop_blank))
            expected.append(branch)
        require(parts)
        # A tight global cap would couple otherwise independent lists.
        per_index, total = tail.groups()
        require(not total or int(total) >= int(per_index) * len(indices))
        if not (indices - wanted):
            return OptionSet(sql, indices, len(blocks), len(blocks))
        projected = "\nUNION ALL\n".join(parts)
        parsed = statements(_SLOT.sub(r"__\1__", projected), "clickhouse")
        require(len(parsed) == 1 and list(_branches(parsed[0])) == expected)
        text = sql[:header.end()] + "\n" + projected + "\n" + sql[tail.start():]
        return OptionSet(text, indices, len(blocks), len(parts))
    except (AttributeError, IndexError, KeyError, StopIteration, TypeError, ValueError, RecursionError,
            OverflowError, SqlglotError):
        raise Unsupported from None
