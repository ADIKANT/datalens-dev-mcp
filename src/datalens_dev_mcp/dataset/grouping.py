"""Bind an explicitly closed Wizard dimension to one proven lookup per selection."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from datalens_dev_mcp.authoring.selector_sql import Unsupported, require
from datalens_dev_mcp.dataset.lookup_keys import arms
from datalens_dev_mcp.dataset.lookup_sql import Lookup, _only
from datalens_dev_mcp.dataset.time_buckets import calendar_columns

# Only a flat CASE of strings. Never substitute a default for a dynamic field.
_HEAD = re.compile(r"CASE\s+\[([^\[\]]+)\]\s+")
_FIELD = r"(?:STR\(\[([^\[\]]+)\]\)|\[([^\[\]]+)\])"
_RESULT = r"(?:" + _FIELD + r"|'([\w -]{1,80})')"
_ARM = re.compile(r"WHEN\s+'([^']+)'\s+THEN\s+" + _RESULT + r"\s+")
_LAST = re.compile(r"ELSE\s+" + _RESULT + r"\s+END")
_NAME = re.compile(r"[a-zA-Z_][a-zA-Z_0-9]*")
_NULL = "CAST(NULL AS Nullable(String))"


@dataclass(frozen=True)
class _Value:
    base: str
    lookup: str = ""
    column: str = ""
    literal: bool = False


@dataclass(frozen=True)
class _Grouping:
    formulas: frozenset[str]
    parameter: str
    constants: tuple[tuple[str, str], ...]

    def bind(self, remote: str, local: str) -> str:
        active = f"IFNULL([{remote}], [{local}])"
        if not self.constants:
            return active
        # A disabled breakdown is a scalar. Reading even the empty lookup
        # here can make ClickHouse group and join another copy of the fact.
        arms = " ".join(f"WHEN '{option}' THEN {literal}" for option, literal in self.constants)
        return f"CASE [{self.parameter}] {arms} ELSE {active} END"


def _parse(text, parameter, values, labels):
    def target(cast, field, literal):
        return _Value("'" + literal + "'", literal=True) if literal else labels[cast or field]

    head = _HEAD.match(text)
    require(head and head[1] == parameter)
    pos = head.end()
    choices = {}
    while m := _ARM.match(text, pos):
        require(m[1] in values and m[1] not in choices)
        choices[m[1]] = target(*m.groups()[1:])
        pos = m.end()
    last = _LAST.fullmatch(text, pos)
    require(last and choices)
    default = target(*last.groups())
    result = tuple(choices.get(value, default) for value in values)
    # A local choice also avoids a read. A single relation used for every
    # option would always be needed and should keep the original formula.
    require(len({v.lookup for v in result}) > 1)
    return result


def grouping_parameter(param, options, native, statements):
    name = param["title" if native else "name"]
    require(_NAME.fullmatch(name) and param["cast" if native else "type"] == "string")
    require(not param.get("template_enabled"))
    if native:
        require(
            param.get("data_type") == "string"
            and not param.get("formula")
            and not param.get("virtual")
            and param.get("valid", True)
        )
    require(isinstance(options, list) and 1 < len(options) <= 128)
    # The provider interpolates into a quoted identifier. Reject metacharacters,
    # controls and whitespace at the boundaries, even for native snapshots.
    allowed = r"[\w -]{1,80}" if native else r"[A-Za-z_0-9]{1,80}"
    require(all(isinstance(v, str) and v == v.strip() and re.fullmatch(allowed, v) for v in options))
    require(len(set(options)) == len(options) and param["default_value" if native else "default"] in options)
    constraint = {"type": "regex", "pattern": "^(" + "|".join(options) + ")$"}
    require(param.get("value_constraint") in (None, constraint))
    placeholder = re.compile(r"\{\{\s*" + re.escape(name) + r"\s*\}\}")
    require(not any(placeholder.search(s) for s in statements))
    return name, constraint


def _labels(fields, plan, native):
    labels = {}
    by_source = {label: lookup.key for lookup in plan.lookups for label in lookup.labels}
    flags = {label for lookup in plan.lookups for label in lookup.flags}
    for f in fields:
        column = f.get("source")
        if (
            not column
            or column in flags
            or f.get("formula")
            or f.get("cast", "string") != "string"
            or (f.get("kind") or f.get("type", "")).lower() != "dimension"
            or f.get("aggregation", "none") != "none"
        ):
            continue
        title = f.get("title") or f.get("name")
        if column in by_source:
            labels[title] = _Value(plan.defaults[column], by_source[column], column)
        elif (
            native
            and f.get("initial_data_type") == f.get("data_type") == "string"
            and f["calc_mode"] == "direct"
            and _NAME.fullmatch(column)
        ):
            labels[title] = _Value(column)
    return labels


def _columns(prefix, parameter, options, targets, lookups, projections):
    """Select an existing CTE and existing aliases, not an expression built from user SQL."""
    sources = {v.lookup: lookups[v.lookup] for v in targets if v.lookup}
    count = max(len(t.keys) for t in sources.values())
    keys = tuple(f"{prefix}_key_{i}" for i in range(count))
    tables = [f"{key} AS (\n{src.query}\n)" for key, src in sources.items()]
    selected = []
    keys_by_value = {k: {} for k in (*keys, prefix)}
    for choice, target in zip(options, targets, strict=True):
        src = sources.get(target.lookup)
        names = list(src.keys if src else ())
        names.extend([_NULL] * (count - len(names)))
        # Missing key components pad the equality with the same non-null
        # constant. A real NULL on either side must never acquire a match.
        if src:
            names[len(src.keys) :] = ["CAST('' AS Nullable(String))"] * (count - len(src.keys))
        values = dict(zip(keys, names, strict=True))
        right = {**values, prefix: target.column or _NULL}
        columns = ", ".join(f"{v} AS {k}" for k, v in right.items())
        tail = f" FROM {src.key}" if src else " WHERE 0"
        tables.append(f"`{prefix}_src_{choice}` AS (SELECT {columns}{tail})")
        for name, value in {**values, prefix: target.base}.items():
            keys_by_value[name][choice] = value
    token = "{{" + parameter + "}}"
    for name in (*keys, prefix):
        aliases = keys_by_value[name]
        if len(set(aliases.values())) == 1:
            value = next(iter(aliases.values()))
        else:
            # Group and split often select the same physical key. Share the aliases.
            for group, mapping in projections.items():
                if all(mapping.get(k) == v for k, v in aliases.items()):
                    break
            else:
                group = f"dl_opt_{len(projections)}"
                projections[group] = aliases
            value = f"`{group}_{token}`"
        selected.append(f"CAST({value} AS Nullable(String)) AS {name}")
    query = "WITH " + ",\n".join(tables) + "\nSELECT " + ", ".join((*keys, prefix)) + f" FROM `{prefix}_src_{token}`"
    return selected, Lookup(keys[0], query, [prefix], [], keys[1:])


def choose_groups(ds, native, plan, domains, formulas, charts):
    """Return the mapping of new raw columns to equivalent original expressions."""
    if not domains or not ds.get("template_enabled"):
        return {}, {}
    fields = ds["result_schema" if native else "fields"]
    params = [f for f in fields if f["calc_mode"] == "parameter"] if native else ds.get("parameters", [])
    names = [(f.get("title") or f.get("name") or "").casefold() for f in fields + ([] if native else params)]
    columns = [v.alias_or_name for v in next(arms(_only(plan.query))).selects]
    taken = names + [v.lower() for v in columns] + [f["guid"].lower() for f in fields]
    if (
        len(names) != len(set(names))
        or not all(_NAME.fullmatch(c) for c in columns)
        or any(v.startswith(("dl_choice_", "dl_opt_", "dl_period_")) for v in taken)
    ):
        return {}, {}
    labels = _labels(fields, plan, native)
    lookups = {lookup.key: lookup for lookup in plan.lookups}
    inner, outer, chosen = {}, [], {}
    dates, exprs = {}, []
    for param in params:
        values = domains.get(param.get("guid"))
        if not values:
            continue
        try:
            name, constraint = grouping_parameter(param, values, native, (plan.query, *(v.query for v in plan.lookups)))
        except Unsupported:
            continue
        variants = defaultdict(set)
        for text in formulas:
            try:
                variants[_parse(text, name, values, labels)].add(text)
            except (KeyError, Unsupported):
                continue
        if not variants and charts and native:
            calendar = calendar_columns(ds, charts, name, values, len(dates) // 2 + 1)
            if calendar:
                aliases, dynamic, bound = calendar
                param.update(template_enabled=True, value_constraint=constraint)
                exprs.extend(aliases)
                outer.extend(dynamic)
                dates.update(bound)
        if len(variants) != 1:
            continue
        targets, expressions = next(iter(variants.items()))
        prefix = f"dl_choice_{len(chosen) + 1}"
        dynamic, lookup = _columns(prefix, name, values, targets, lookups, inner)
        param.update(template_enabled=True, value_constraint=constraint)
        constants = tuple(
            (value, target.base)
            for value, target in zip(values, targets, strict=True)
            if native and target.literal
        )
        chosen[prefix] = _Grouping(frozenset(expressions), name, constants)
        outer.extend(dynamic)
        plan.lookups.append(lookup)
        plan.defaults[prefix] = prefix
    if chosen or dates:
        # Scalar aliases outside the projected relation leave unused options out
        # of the SELECT list. The provider binds the identifier before CH analysis.
        exprs.extend(f"{v} AS `{g}_{k}`" for g, mapping in inner.items() for k, v in mapping.items())
        selected = ", ".join([*(f"`{v}`" for v in columns), *outer])
        aliases = "WITH " + ",\n".join(exprs) + "\n" if exprs else ""
        plan.query = f"{aliases}SELECT {selected}\nFROM (\n{plan.query}\n) AS dl_base"
    return chosen, dates
