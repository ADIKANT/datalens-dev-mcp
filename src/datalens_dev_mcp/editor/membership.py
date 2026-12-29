"""Recognize a single-key dictionary in a declarative Editor source."""

from __future__ import annotations

import json
import re
from importlib.resources import files

from datalens_dev_mcp.authoring.selector_sql import require
from datalens_dev_mcp.editor.selector_projection import _unique

_ID = r"[A-Za-z_][A-Za-z_0-9]*"
_COLUMN = rf"(?:{_ID}|`[\w ()/-]+`)"
_BASE = re.compile(rf"({_ID}\.{_ID}) AS ({_ID})")
_RELATION = re.compile(rf"({_ID}) AS ({_ID}) ON (toString\(({_ID})\.({_COLUMN})\))=\2\.({_ID})")
# An arbitrary any(value) can change when the query plan changes. Require
# one key and either an extremum, or an explicit tie breaker in the order.
_DICTIONARY = re.compile(
    rf"({_ID}) AS \(\s*SELECT toString\(({_COLUMN})\) AS ({_ID}),\s*"
    rf"(?:arg(?:Min|Max)\(toString\(({_COLUMN})\),tuple\(({_COLUMN}),\4\)\)"
    rf"|(?:min|max)\(toString\(({_COLUMN})\)\)) AS ({_ID})\s+"
    rf"FROM ({_ID}\.{_ID})(?: WHERE ({_COLUMN})\s*<=\s*\d+)? GROUP BY \3\s*\)"
)


def _rule(block, definitions, labels, link, tables):
    name, alias, join = link
    base = _BASE.fullmatch(block["base"])
    rel = _RELATION.fullmatch(join)
    require(base and rel and (name, alias, base[2]) == (rel[1], rel[2], rel[4]) and alias != base[2])
    require(rel[5].strip("`") in tables[base[1]])
    definition = definitions[name]
    match = _DICTIONARY.fullmatch(definition)
    require(match and match[1] == name and match[3] == rel[6] and match[7] != match[3])
    right = tables[match[8]]
    require(match[3] not in right and match[7] not in right)
    require(all(match[i].strip("`") in right for i in (2, 4, 5, 6, 9) if match[i]))
    expression = f"ifNull(trim(toString({alias}.{match[7]})),'')"
    (label,) = [key for key, sql in block["fields"].items() if sql == expression and key in labels]
    require(re.fullmatch(_ID, label) and label not in {alias, name, base[2]})
    return {
        "label": label,
        "alias": alias,
        "lookup": name,
        "key": rel[6],
        "valueColumn": match[7],
        "left": rel[3],
        "definition": definition,
        "expression": expression,
        "base": block["base"],
        "join": join,
    }


def _rules(statements, tables):
    for s in statements:
        if s.type != "lexical_declaration" or s.children[0].text != b"const":
            continue
        for var in s.named_children:
            if var.type != "variable_declarator":
                continue
            node = var.child_by_field_name("value")
            if not node or node.type != "object" or b'"plan"' not in node.text:
                continue
            spec = json.loads(node.text, object_pairs_hook=_unique)
            _, definitions, blocks = spec["plan"]
            (block,) = blocks
            for link in block["joins"]:
                try:
                    yield _rule(block, definitions, spec["fields"], link, tables)
                except (ValueError, TypeError, KeyError):
                    continue


def membership(root, statements, query, tables):
    """The generated SQL must also pass the selected-value checks at render time."""
    if query.type != "identifier" or b'"plan"' not in root.text or b"dlMatchSet" in root.text:
        return []
    rules = list(_rules(statements, tables))
    if len(rules) != 1:
        return []
    helper = files("datalens_dev_mcp.assets.recipes").joinpath("match_set.js").read_bytes()
    argument = json.dumps(rules[0], ensure_ascii=False).encode()
    offset = statements[-1].start_byte
    return [
        (offset, offset, helper + b"\n"),
        (query.start_byte, query.end_byte, b"dlMatchSet(" + query.text + b", " + argument + b")"),
    ]
