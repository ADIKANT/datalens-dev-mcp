"""Private, reviewable drafts for independent external option groups."""
from __future__ import annotations

import json
import re
from collections import Counter
from copy import deepcopy
from pathlib import Path

from tree_sitter import Query, QueryCursor

from datalens_dev_mcp.authoring.artifacts import artifact_reference, write_recipe_bundle
from datalens_dev_mcp.editor.analysis import LANGUAGE, tree
from datalens_dev_mcp.editor.formatting import format_editor_source
from datalens_dev_mcp.editor.selector_sql import project_options, require
from datalens_dev_mcp.editor.validation import validate_editor_contract

_NAMES = Query(LANGUAGE, "[(identifier) (shorthand_property_identifier)] @name")


def _object(source, name):
    root = tree(source)
    require(not root.has_error)
    candidates = [
        item for statement in root.named_children
        if statement.type == "lexical_declaration" and statement.children[0].type == "const"
        for item in statement.named_children if item.type == "variable_declarator"
        and item.child_by_field_name("name").text == name
    ]
    require(len(candidates) == 1)
    value = candidates[0].child_by_field_name("value")
    require(value and value.type == "object")
    # const alone does not forbid mutations, aliases or computed properties.
    reads = set()
    for node in QueryCursor(_NAMES).captures(root).get("name", ()):
        if node.text != name or node.parent == candidates[0]:
            continue
        member = node.parent
        require(member.type == "member_expression")
        prop = member.child_by_field_name("property").text
        reads.add(prop)
        parent = member.parent
        if name == b"spec":
            require(prop in (b"fields", b"search"))
            if prop == b"fields":
                require(parent.type == "member_expression" and parent.child_by_field_name("property").text == b"map"
                        and parent.parent.type == "call_expression")
        elif prop in (b"sql", b"directory"):
            require(parent.type == "ternary_expression" or (parent.type == "member_expression"
                    and parent.child_by_field_name("property").text in (b"replace", b"replaceAll", b"includes")))
        require(parent.type not in ("assignment_expression", "augmented_assignment_expression",
                                    "update_expression", "unary_expression"))
    require((b"fields" if name == b"spec" else b"sql") in reads)
    return value


def _properties(node):
    result = {}
    for pair in node.named_children:
        require(pair.type == "pair")
        key = pair.child_by_field_name("key")
        require(key.type == "string")
        name = json.loads(key.text)
        require(name not in result and name != "__proto__")
        result[name] = pair.child_by_field_name("value")
    return result


def _unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs) and "__proto__" not in result)
    return result


def _needs(controls):
    spec = json.loads(_object(controls, b"spec").text, object_pairs_hook=_unique)
    require(isinstance(spec["fields"], list))
    wanted = set()
    for field in spec["fields"]:
        require(isinstance(field["tags"], list))
        for tag in field["tags"]:
            index = tag["index"]
            require(type(index) is int and 0 <= index <= 65535)
            wanted.add(index)
    require(wanted)
    return wanted


def _literal(node):
    if node.type == "string":
        return node, json.loads(node.text)
    require(node.type == "call_expression")
    function = node.child_by_field_name("function")
    require(function.type == "member_expression" and function.child_by_field_name("property").text == b"join")
    value = function.child_by_field_name("object")
    require(value.type == "array" and node.child_by_field_name("arguments").text in (b"('')", b'("")'))
    parts = json.loads(value.text)
    require(all(isinstance(s, str) for s in parts))
    return value, "".join(parts)


def _encode(node, text):
    if node.type == "array":
        # Keep split literals readable in the Editor, including long predicates.
        text = [line[i:i + 96] for line in text.splitlines(True) for i in range(0, len(line), 96)]
    return json.dumps(text, ensure_ascii=False, indent=2).encode("utf-8")


def _project(tabs):
    wanted = _needs(tabs["controls.js"])
    source = tabs["sources.js"]
    config = _properties(_object(source, b"lookup"))
    require("sql" in config)
    options = json.loads(config["options"].text, object_pairs_hook=_unique) if "options" in config else {}
    require(isinstance(options, dict))
    # A switch can expand to an alternate dictionary column at runtime.
    protected = set(re.findall(r"\w+", json.dumps(options, ensure_ascii=False)))
    replacements, plans, templates = [], {}, {}
    for key in ("sql", "directory"):
        if key not in config:
            continue
        node, sql = _literal(config[key])
        result = project_options(sql, wanted, protected)
        templates[key] = (sql, result.sql)
        plans[key] = {
            "available": len(result.indices), "retained": sorted(result.indices & wanted),
            "unavailable": sorted(wanted - result.indices),
            "branches_before": result.branches, "branches_after": result.retained,
        }
        if sql != result.sql:
            replacements.append((node.start_byte, node.end_byte, _encode(node, result.sql)))
    data = source.encode("utf-8")
    for start, end, code in sorted(replacements, reverse=True):
        data = data[:start] + code + data[end:]
    # Use the same formatter as creation so the reviewed SQL and source match readback.
    return format_editor_source(data.decode("utf-8")) if replacements else source, plans, templates


def prepare_selectors(drafts: list, items: list, directory: Path, registry) -> None:
    """Never alter a supplied draft, an old reference, or any DataLens object."""
    comparisons = []
    for draft, item in zip(drafts, items, strict=True):
        if item["status"] != "valid" or draft.get("variant", draft.get("object_type")) != "control_node":
            continue
        plan = item["selector_projection"] = {"status": "unchanged", "reason": "unsupported_contract"}
        if "recipe_id" in draft or draft.get("validation_scope") == "supplied_tabs":
            continue
        try:
            source, queries, templates = _project(draft["tabs"])
        except (ValueError, RecursionError, KeyError, IndexError, TypeError):
            continue
        comparisons.extend((plan, key, *pair) for key, pair in templates.items())
        plan["queries"] = queries
        if any(q["unavailable"] for q in queries.values()):
            item["warnings"].append({
                "code": "selector_indices_unavailable", "path": f"drafts/{item['index']}/tabs/controls.js",
                "message": "Some requested indices are absent from the original query. Check the list source.",
            })
        if source == draft["tabs"]["sources.js"]:
            plan["reason"] = "all_fields_used"
            continue
        candidate = deepcopy(draft)
        candidate["tabs"]["sources.js"] = source
        if validate_editor_contract(candidate, registry=registry)["issues"]:
            plan["reason"] = "projected_source_invalid"
            continue
        files = write_recipe_bundle(directory, "selector", candidate, None)
        item["draft_reference"] = artifact_reference(files["draft.json"])
        item["checks"].append("selector_projection")
        plan.update(status="projected", reason="unused_indices")

    # Equal text is a signal to check runtime queries, never a cache key.
    before = Counter((key, old) for _, key, old, _ in comparisons)
    after = Counter((key, new if p["status"] == "projected" else old) for p, key, old, new in comparisons)
    for plan, key, old, new in comparisons:
        actual = new if plan["status"] == "projected" else old
        plan["queries"][key].update(matching_templates_before=before[key, old],
                                    matching_templates_after=after[key, actual])
