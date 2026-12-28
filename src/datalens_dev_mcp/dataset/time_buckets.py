"""Lift paired Wizard date boundaries only when every branch has a known equivalent."""

from __future__ import annotations

import re
from collections import defaultdict

from datalens_dev_mcp.authoring.selector_sql import Unsupported, require

_REF = r"\[([^\[\]]+)\]"
_CASE = re.compile(r"CASE\s+" + _REF + r"\s+(.+)\s+ELSE\s+" + _REF + r"\s+END", re.DOTALL)
_WHEN = re.compile(r"WHEN\s+'([^']+)'\s+THEN\s+")
_UNITS = {"week": ("day", 7), "month": ("month", 1), "quarter": ("month", 3), "year": ("year", 1)}


def _cases(text, name, options):
    match = _CASE.fullmatch(text)
    require(match and match[1] == name)
    body = match[2]
    choices = {}
    tokens = list(_WHEN.finditer(body))
    require(tokens and tokens[0].start() == 0)
    for i, token in enumerate(tokens):
        require(token[1] in options and token[1] not in choices)
        part = body[token.end() : tokens[i + 1].start() if i + 1 < len(tokens) else len(body)]
        # Remove layout outside quoted units and field references only.
        choices[token[1]] = re.sub(r"\[[^\]]*\]|'[^']*'|\s+", lambda m: "" if m[0].isspace() else m[0], part)
    return match[3], choices


def _units(date, cases):
    field = f"[{date}]"
    known = {f"DATETRUNC({field},'{unit}')": unit for unit in _UNITS}
    year = f"DATETRUNC({field},'year')"
    known[f"IF(MONTH({field})>6,DATEADD({year},'month',6),{year})"] = "half"
    return {label: known[raw] for label, raw in cases.items()}


def _offset(unit):
    return ("month", 6) if unit == "half" else _UNITS[unit]


def _finish(field, unit):
    step, n = _offset(unit)
    return f"DATEADD(DATEADD([{field}],'{step}',{n}),'day',-1)"


def _dates(ds):
    raw = {
        f["name"]
        for f in ds["sources"][0]["raw_schema"]
        if (f.get("native_type") or {}).get("name") == "date" and f.get("user_type") == "date"
    }
    return {
        f["title"]: f["source"]
        for f in ds["result_schema"]
        if f.get("source") in raw
        and f.get("calc_mode") == "direct"
        and f.get("type") == "DIMENSION"
        and f.get("cast") == f.get("initial_data_type") == f.get("data_type") == "date"
        and f.get("aggregation") == "none"
        and not f.get("formula")
    }


def _pairs(dates, charts, name, options):
    result = defaultdict(lambda: (set(), set()))
    for chart, _ in charts:
        candidates = []
        for field in chart["wizard"].get("local_fields", ()):
            if field.get("type") != "DIMENSION" or field.get("data_type") != "date" or not field.get("formula"):
                continue
            try:
                date, cases = _cases(field["formula"], name, options)
                if date in dates:
                    candidates.append((field, date, cases))
            except Unsupported:
                continue
        for start, date, cases in candidates:
            try:
                units = _units(date, cases)
            except KeyError:
                continue
            expected = {label: _finish(start["title"], unit) for label, unit in units.items()}
            for end, other_date, other_cases in candidates:
                if other_date != date or expected != other_cases:
                    continue
                shape = (dates[date], tuple(units.get(x) for x in options))
                for field, refs in zip((start, end), result[shape], strict=True):
                    refs.add((chart["client_ref"], field["guid"], field["formula"]))
    return result


def _interval(expr, value, kind):
    return f"CAST({expr} + toInterval{kind.title()}({value}) AS Nullable(Date))"


def _bounds(column, unit):
    if not unit:
        return column, column
    source = f"toDate({column})"
    start = f"toStartOfInterval({source}, INTERVAL 1 {'year' if unit == 'half' else unit})"
    if unit == "half":
        start = f"if(toMonth({source}) > 6, {_interval(start, 6, 'month')}, {start})"
    step, n = _offset(unit)
    return start, _interval(_interval(start, n, step), -1, "day")


def calendar_columns(ds, charts, name, options, number):
    """Only one unambiguous source date and interval mapping per parameter."""
    pairs = _pairs(_dates(ds), charts, name, options)
    if len(pairs) != 1:
        return None
    (((column, units), refs),) = pairs.items()
    require(re.fullmatch(r"[A-Za-z_]\w*", column))
    names = (f"dl_period_{number}_start", f"dl_period_{number}_end")
    aliases = []
    for label, unit in zip(options, units, strict=True):
        for key, expr in zip(names, _bounds(f"`{column}`", unit), strict=True):
            aliases.append(f"{expr} AS `{key}_{label}`")
    token = "{{" + name + "}}"
    select = [f"CAST(`{key}_{token}` AS Nullable(Date)) AS {key}" for key in names]
    return aliases, select, dict(zip(names, refs, strict=True))
