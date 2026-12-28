"""Prepare independent Editor SQL candidates without evaluating the supplied JavaScript."""

from __future__ import annotations

import json
import re
from copy import deepcopy
from importlib.resources import files

from sqlglot.errors import SqlglotError
from tree_sitter import Query, QueryCursor

from datalens_dev_mcp.authoring.join_aggregate import partial_aggregate
from datalens_dev_mcp.authoring.selector_sql import Unsupported, require
from datalens_dev_mcp.editor.analysis import LANGUAGE, tree
from datalens_dev_mcp.editor.formatting import format_editor_source
from datalens_dev_mcp.editor.membership import membership
from datalens_dev_mcp.editor.selector_keys import selector_trial
from datalens_dev_mcp.editor.selector_projection import _encode, _literal, _unique

_CALENDAR = Query(LANGUAGE, "(ternary_expression) @choice")
_SOURCE = Query(LANGUAGE, '(pair key: (property_identifier) @key (#eq? @key "qlConnectionId")) @source')
_LINK = re.compile(rb"""Editor\.getId\(\s*(['"])([A-Za-z0-9_]+)\1\s*\)""")


def _members(obj):
    require(obj.type == "object")
    values = {}
    for node in obj.named_children:
        require(node.type == "pair")
        key = node.child_by_field_name("key")
        require(key.type == "property_identifier" and key.text not in values)
        values[key.text] = node.child_by_field_name("value")
    return values


def _result(root, links):
    # Some charts construct their result conditionally. Check the one
    # connection at its point of use even when several queries are returned.
    (pair,) = QueryCursor(_SOURCE).captures(root)["source"]
    attrs = _members(pair.parent)
    require(set(attrs) == {b"qlConnectionId", b"data"})
    alias = _LINK.fullmatch(attrs[b"qlConnectionId"].text)
    require(alias)
    data = _members(attrs[b"data"])
    require(set(data) == {b"sql_query"})
    return data[b"sql_query"], links[alias[2].decode()], pair.parent


def _static_rows(statements):
    (assignment,) = statements[-1].named_children
    require(
        assignment.type == "assignment_expression" and assignment.child_by_field_name("left").text == b"module.exports"
    )
    (rows,) = _members(assignment.child_by_field_name("right")).values()
    return rows


def _constant(statements, query, tables):
    declaration, _ = statements
    require(declaration.type == "lexical_declaration" and declaration.children[0].text == b"const")
    (variable,) = declaration.named_children
    require(query.type == "identifier" and query.text == variable.child_by_field_name("name").text)
    node, text = _literal(variable.child_by_field_name("value"))
    candidate, report = partial_aggregate(text, tables)
    return (node.start_byte, node.end_byte, _encode(node, candidate)), report


def _calendar_fields(statements):
    for statement in statements:
        if statement.type != "lexical_declaration" or statement.children[0].text != b"const":
            continue
        for var in statement.named_children:
            if var.type != "variable_declarator" or var.child_by_field_name("name").text != b"cfg":
                continue
            cfg = json.loads(var.child_by_field_name("value").text, object_pairs_hook=_unique)
            panels = [cfg["panel"]] if "panel" in cfg else cfg["controls"].values()
            return {
                field
                for panel in panels
                for slot in panel
                for field in slot["fields"]
                if field in cfg["fields"] and field.endswith(" Day of Week")
            }
    return set()


def _calendar(root, statements):
    # Both "Week" and "Day of Week" end in "Week". Check the selector and
    # chart expressions, never replace text in comments or SQL literals.
    if b"Day of Week" not in root.text or b"toDayOfWeek(" not in root.text:
        return []
    fields = _calendar_fields(statements)
    if not fields:
        return []
    # A second calendar can have the same suffix and a different grouping contract.
    weekdays = json.dumps(sorted(fields), separators=(",", ":")).encode()
    changes = []
    for node in QueryCursor(_CALENDAR).captures(root).get("choice", []):
        condition = node.child_by_field_name("condition")
        then = node.child_by_field_name("consequence")
        other = node.child_by_field_name("alternative")
        if then.text not in (b"'toISOWeek('", b'"toISOWeek("') or other.text not in (
            b"'toDayOfWeek('",
            b'"toDayOfWeek("',
        ):
            continue
        match = re.fullmatch(rb"""([A-Za-z_$][\w$]*)\.endsWith\((['"])Week\2\)""", condition.text)
        if match:
            check = b" && !" + weekdays + b".includes(" + match[1] + b")"
            changes.append((condition.end_byte, condition.end_byte, check))
    return changes


def _lists(root, query, tables):
    if query.type != "binary_expression" or b"dlCalendarOptions" in root.text:
        return []
    # The validated legacy shape joins already generated per-list SELECTs.
    # Dynamic filters, other orderings and unbounded columns keep their SQL.
    hit = re.fullmatch(
        rb"""['"]SELECT dim, val FROM \(['"]\s*\+\s*([A-Za-z_$][\w$]*)\.join\(['"] UNION ALL ['"]\)"""
        rb"""\s*\+\s*['"]\) LIMIT ['"]\s*\+\s*\([A-Za-z_$][\w$]*\.length\s*\*\s*[1-9]\d*\)""",
        query.text,
    )
    if not hit:
        return []
    name = hit[1]
    declarations = [
        n
        for statement in root.named_children
        if statement.type == "lexical_declaration" and statement.children[0].text == b"const"
        for n in statement.named_children
        if n.type == "variable_declarator" and n.child_by_field_name("name").text == name
    ]
    if len(declarations) != 1 or b".map(" not in declarations[0].text:
        return []
    generator = declarations[0].text
    if b" AS dim" not in generator or b" GROUP BY val ORDER BY val LIMIT " not in generator:
        return []
    # Do not send unrelated physical column names to the chart. The date
    # conversion in a computed weekday/week branch already bounds its range.
    names = set(re.findall(r"""['"]([A-Za-z_]\w*)['"]""", root.text.decode()))
    allowed = []
    for table, cols in tables.items():
        if (
            not re.fullmatch(r"\w+\.\w+", table)
            or table.split(".")[-1] not in names
            or (table.split(".")[0] + ".").encode() not in generator
            or not cols
            or {"dim", "val"} & cols.keys()
        ):
            continue
        dates = [
            key
            for key, kind in cols.items()
            if key in names
            and kind in {"Date", "Date32", "Nullable(Date)", "Nullable(Date32)"}
        ]
        if dates or b"toISOWeek(" in generator:
            allowed.append([table, dates])
    if not allowed:
        return []
    helper = files("datalens_dev_mcp.assets.recipes").joinpath("calendar_options.js").read_bytes()
    start = query.start_byte + hit.start(1)
    end = query.start_byte + query.text.index(b")", hit.end(1)) + 1
    return [
        (start, end, b"dlCalendarOptions(" + name + b", " + json.dumps(allowed).encode() + b")"),
        (declarations[0].parent.start_byte, declarations[0].parent.start_byte, helper + b"\n"),
    ]


def _update(draft, schema, indexed_selector):
    tabs = draft["tabs"]
    source = tabs["sources.js"]
    root = tree(source)
    require(not root.has_error)
    statements = [s for s in root.named_children if s.type != "comment"]
    query, connection, rows = _result(root, json.loads(tabs["meta.json"], object_pairs_hook=_unique)["links"])
    tables = schema[connection]
    require(tables)
    changes = _calendar(root, statements)
    report = {"weekday_conditions": len(changes)} if changes else {}
    if draft.get("variant", draft.get("object_type")) == "control_node" and changes:
        lists = _lists(root, query, tables)
        if lists:
            require(_static_rows(statements) == rows)
            report["bounded_calendar_lists"] = True
            changes.extend(lists)
    if indexed_selector and not changes:
        edit, count = selector_trial(source, tables)
        report["filtered_key_sets"] = count
        changes.append(edit)
    elif len(statements) == 2 and query.type == "identifier":
        require(_static_rows(statements) == rows)
        edit, detail = _constant(statements, query, tables)
        changes.append(edit)
        report.update(detail)
    elif not changes and query.type == "identifier":
        require(_static_rows(statements) == rows)
        changes = membership(root, statements, query, tables)
        if changes:
            report["conditional_membership"] = True
    require(changes)
    data = source.encode()
    for start, end, value in sorted(changes, reverse=True):
        data = data[:start] + value + data[end:]
    candidate = deepcopy(draft)
    updated = format_editor_source(data.decode())
    require(updated != source)
    candidate["tabs"]["sources.js"] = updated
    if "recipe_id" in candidate:
        binding = candidate["bindings"]["source"]
        require(format_editor_source(binding["sources_js"]).strip() == format_editor_source(source).strip())
        binding["sources_js"] = updated
    return candidate, report


def editor_candidate(draft, schema, *, indexed_selector=False):
    if not schema or draft.get("validation_scope") == "supplied_tabs":
        return None
    try:
        return _update(draft, schema, indexed_selector)
    except (
        Unsupported,
        TypeError,
        ValueError,
        AttributeError,
        KeyError,
        IndexError,
        RecursionError,
        OverflowError,
        SqlglotError,
    ):
        return None
