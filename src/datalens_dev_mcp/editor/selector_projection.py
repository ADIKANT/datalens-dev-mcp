"""Private, reviewable drafts for independent external option groups."""
from __future__ import annotations

import json
import re
from collections import Counter
from copy import deepcopy
from pathlib import Path

from tree_sitter import Query, QueryCursor

from datalens_dev_mcp.authoring.artifacts import artifact_reference, write_recipe_bundle
from datalens_dev_mcp.editor.analysis import LANGUAGE, _children, _editor_call, tree
from datalens_dev_mcp.editor.formatting import format_editor_source
from datalens_dev_mcp.editor.selector_sql import project_options, require
from datalens_dev_mcp.editor.validation import validate_editor_contract

_NAMES = Query(LANGUAGE, "[(identifier) (shorthand_property_identifier) (shorthand_property_identifier_pattern)] @name")


def _receiver(member, name):
    require(member.type == "member_expression" and member.child_by_field_name("property").text == name)
    return member.child_by_field_name("object")


def _arrow(call, method):
    require(call and call.type == "call_expression")
    receiver = _receiver(call.child_by_field_name("function"), method)
    (callback,) = _children(call.child_by_field_name("arguments"))
    require(callback.type == "arrow_function" and callback.children[0].type != "async")
    param = callback.child_by_field_name("parameter")
    if param is None:
        (param,) = _children(callback.child_by_field_name("parameters"))
    require(param.type == "identifier")
    return receiver, param.text.decode(), callback.child_by_field_name("body")


def _with_default(node, kind):
    parent = node.parent
    if parent.type == "binary_expression" and parent.child_by_field_name("operator").text in (b"||", b"??"):
        default = parent.child_by_field_name("right")
        require(default.type == kind and not _children(default))
        node = parent
    return node.parent if node.parent.type == "parenthesized_expression" else node


def _same(node, *expressions):
    """Compare full expression trees. Only bound JS identifiers vary in these probes."""
    def shape(part):
        if part.type == "string":
            return "string", part.text[1:-1]
        if part.type == "parenthesized_expression":
            (value,) = _children(part)
            return shape(value)
        return (part.type, tuple(shape(c) for c in part.children if c.type != "comment") if part.children else part.text)

    require(node)
    actual = shape(node)
    return any(actual == shape(tree(expr).named_children[0].named_children[0]) for expr in expressions)


def _const(node):
    require(node.type == "variable_declarator" and node.parent.children[0].type == "const")
    name = node.child_by_field_name("name")
    require(name.type == "identifier")
    return name


def _for_of(loop):
    require(loop.type == "for_in_statement" and loop.child_by_field_name("kind")
            and loop.child_by_field_name("kind").text == b"const" and loop.child_by_field_name("operator").text == b"of")
    name = loop.child_by_field_name("left")
    require(name.type == "identifier")
    return name.text.decode()


def _reads(names, variable, scope):
    key = variable.encode()
    return [n for n in names if n.text == key and scope.start_byte <= n.start_byte < scope.end_byte]


def _attributes(names, variable, scope):
    members = []
    for node in _reads(names, variable, scope):
        member = node.parent
        require(member.type == "member_expression" and member.child_by_field_name("object") == node)
        parent = member.parent
        require(parent.type not in ("assignment_expression", "augmented_assignment_expression", "update_expression")
                and not (parent.type == "unary_expression" and parent.children[0].type == "delete"))
        members.append(member)
    return members


def _record_test(node, record, label):
    # Skipping a record may only depend on that record, never on an index
    # accumulated from earlier records or the result of a custom function.
    if node.type in ("parenthesized_expression", "unary_expression", "binary_expression"):
        require(node.children[0].type != "delete")
        for child in _children(node):
            _record_test(child, record, label)
    elif node.type not in ("string", "number"):
        require(_same(node, f"{record}.event", label, f"{label}.length"))


def _event_index(names, loop):
    # Only an isolated Map from the first column to sets of second-column values.
    record = _for_of(loop)
    declarations, writes, tests = [], [], []
    for statement in _children(loop.child_by_field_name("body")):
        if statement.type == "lexical_declaration":
            require(not writes)
            declarations.extend(_children(statement))
        elif statement.type == "if_statement":
            require(not statement.child_by_field_name("alternative"))
            condition = statement.child_by_field_name("condition")
            action = statement.child_by_field_name("consequence")
            if action.type == "continue_statement":
                require(not writes and not _children(action))
                tests.append(condition)
            else:
                require(action.type == "expression_statement")
                writes.extend((condition, _children(action)[0]))
        else:
            require(statement.type == "expression_statement")
            writes.append(_children(statement)[0])
    identifier, value = declarations
    key, label = (_const(d).text.decode() for d in declarations)
    require(_same(identifier.child_by_field_name("value"), f"String({record}.data[0])"))
    require(_same(value.child_by_field_name("value"), f"{record}.data[1]"))
    for condition in tests:
        _record_test(condition, record, label)
    missing, create, insert = writes
    require(create.type == "call_expression")
    variable = _receiver(create.child_by_field_name("function"), b"set")
    require(variable.type == "identifier")
    table = variable.text.decode()
    require(len({record, key, label, table}) == 4)
    require(_same(missing, f"!{table}.has({key})") and _same(create, f"{table}.set({key}, new Set())"))
    require(_same(insert, f"{table}.get({key}).add({label})"))
    other = [n for n in names if n.text == variable.text and not loop.start_byte < n.start_byte < loop.end_byte]
    (binding,) = [n for n in other if n.parent.type == "variable_declarator"]
    require(_const(binding.parent) == binding and _same(binding.parent.child_by_field_name("value"), "new Map()"))
    return table, [n for n in other if n != binding]


def _event_rows(names, uses, loop, tags, scope):
    # Other consumers may inspect metadata and errors, but may not read data rows.
    for use in uses:
        if use == loop.child_by_field_name("right"):
            continue
        require(use.parent.type == "member_expression")
        method = use.parent.child_by_field_name("property").text
        source, v, predicate = _arrow(use.parent.parent, method)
        require(source == use)
        if method == b"filter":
            require(_same(predicate, f"{v}.event === 'metadata'", f"{v} && {v}.event === 'metadata'"))
        else:
            require(method == b"some" and _same(predicate, f"!{v} || {v}.event === 'error' || {v}.error"))

    table, lookups = _event_index(names, loop)
    alias = _const(_with_default(tags, "array").parent)
    refs = _reads(names, alias.text.decode(), scope)
    (iteration,) = [n.parent for n in refs if n.parent.type == "for_in_statement"]
    ref = _for_of(iteration)
    source = iteration.child_by_field_name("right")
    require(source in refs)
    for n in refs:
        if n not in (alias, source):
            require(n.start_byte >= iteration.end_byte)
            collection, candidate, condition = _arrow(n.parent.parent, b"find")
            require(collection == n and _attributes(names, candidate, condition))
    body = iteration.child_by_field_name("body")
    properties = _attributes(names, ref, body)
    require(lookups and sum(m.child_by_field_name("property").text == b"index" for m in properties) == len(lookups))
    for node in lookups:
        require(body.start_byte <= node.start_byte < body.end_byte
                and _same(node.parent.parent, f"{table}.get(String({ref}.index))"))


def _check_rows(names, maps):
    # Escaped names and shadowed built-ins can redirect a read or collapse keys.
    contexts = {b"String": {"call_expression", "arguments"}, b"Map": {"new_expression"}, b"Set": {"new_expression"}}
    require(all(b"\\" not in n.text and (n.text not in contexts or n.parent.type in contexts[n.text]) for n in names))
    calls = []
    for access in (n.parent for n in names if n.text == b"Editor"):
        require(access.type == "member_expression" or
                (access.type == "subscript_expression" and access.child_by_field_name("index").type == "string"))
        require(access.parent.type == "call_expression" and access.parent.child_by_field_name("function") == access)
        if _editor_call(access.parent, b"getLoadedData"):
            calls.append(access.parent)
    (call,) = calls
    data = _with_default(call, "object")
    require(_receiver(data.parent, b"rows") == data)
    declaration = _with_default(data.parent, "array").parent
    binding = _const(declaration)
    uses = [n for n in names if n != binding and n.text == binding.text]
    require(uses)
    (mapping,) = maps
    _, current, body = _arrow(mapping, b"map")
    members = _attributes(names, current, body)
    (tags,) = [m for m in members if m.child_by_field_name("property").text == b"tags"]
    loops = [n.parent for n in uses if n.parent.type == "for_in_statement"]
    if loops:
        (loop,) = loops
        return _event_rows(names, uses, loop, tags, body)
    # Object rows must only flow through a filter on the current field's tags.
    # A second predicate or an escape can consume indices absent from the spec.
    for use in uses:
        source, row, predicate = _arrow(use.parent.parent, b"filter")
        require(source == use)
        collection, tag, test = _arrow(predicate, b"some")
        require(collection == tags and len({row, tag, current}) == 3)
        left, right = f"{tag}.index", f"{row}.idx"
        require(_same(test, f"{left} === {right}", f"{right} === {left}"))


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
    reads, maps = set(), set()
    names = QueryCursor(_NAMES).captures(root).get("name", ())
    for node in names:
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
                maps.add(parent.parent)
        elif prop in (b"sql", b"directory"):
            require(parent.type == "ternary_expression" or (parent.type == "member_expression"
                    and parent.child_by_field_name("property").text in (b"replace", b"replaceAll", b"includes")))
        require(parent.type not in ("assignment_expression", "augmented_assignment_expression",
                                    "update_expression", "unary_expression"))
    require((b"fields" if name == b"spec" else b"sql") in reads)
    if maps:
        _check_rows(names, maps)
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
