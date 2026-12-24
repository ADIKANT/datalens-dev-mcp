"""Readable Editor source at authoring and mutation boundaries."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import jsbeautifier

from datalens_dev_mcp.api.errors import InputContractError
from datalens_dev_mcp.editor.analysis import syntax_error, tree
from datalens_dev_mcp.editor.validation import TAB_FIELDS

EDITOR_TYPES = frozenset({"editor_chart", "advanced_chart", "advanced-chart_node", "table_node",
                          "d3_node", "markdown_node", "control_node"})
_JS_FIELDS = frozenset(TAB_FIELDS.values()) - {"meta"}


def _syntax(source: str) -> list[tuple[str, int, bytes | None]]:
    root = tree(source)
    if error := syntax_error(root, source):
        raise InputContractError(f"Cannot safely format Editor JavaScript: {error}")
    result = []
    pending = [root]
    while pending:
        node = pending.pop()
        if node.type == "comment":
            continue
        children = [child for child in node.children if child.type != "comment"]
        result.append((node.type, len(children), None if children else node.text))
        pending.extend(reversed(children))
    return result


def format_editor_source(source: str) -> str:
    options = jsbeautifier.default_options()
    options.indent_size = 2
    options.wrap_line_length = 100
    options.brace_style = "collapse"
    options.max_preserve_newlines = 2
    options.end_with_newline = source.endswith("\n")
    # Never unpack/evaluate code or rewrite string escapes (SQL, HTML, regex).
    options.eval_code = False
    options.unescape_strings = False
    formatted = source
    # Wrapped expressions can settle their indentation on a second pass.
    for _ in range(4):
        candidate = jsbeautifier.beautify(formatted, options)
        if candidate == formatted:
            break
        formatted = candidate
    else:
        raise InputContractError("Editor JavaScript formatting did not stabilize; no source was saved")
    original = _syntax(source)
    if formatted != source and original != _syntax(formatted):
        raise InputContractError(
            "Editor formatting would change JavaScript syntax; make statement boundaries explicit before saving"
        )
    return formatted


def source_tabs(payload: Any) -> dict[str, str]:
    if not isinstance(payload, dict):
        return {}
    found = source_tabs(payload.get("snapshot"))
    entry = payload.get("entry", payload)
    data = entry.get("data") if isinstance(entry, dict) else None
    tabs = payload.get("tabs")
    for filename, field in TAB_FIELDS.items():
        if field not in _JS_FIELDS:
            continue
        if isinstance(data, dict) and isinstance(data.get(field), str):
            found[filename] = data[field]
        if isinstance(tabs, dict) and isinstance(tabs.get(filename), str):
            found[filename] = tabs[filename]
    return found


def same_source(before: str, after: str) -> bool:
    return _syntax(before) == _syntax(after)


def format_editor_payload(payload: dict[str, Any], object_type: str, *, current: dict | None = None) -> dict[str, Any]:
    """Copy and format only source explicitly supplied in known Editor carriers."""
    result = deepcopy(payload)
    if object_type not in EDITOR_TYPES:
        return result
    previous = source_tabs(current)
    tabs = result.get("tabs")
    if isinstance(tabs, dict):
        for filename, source in tabs.items():
            if TAB_FIELDS.get(filename) in _JS_FIELDS and isinstance(source, str) and previous.get(filename) != source:
                tabs[filename] = format_editor_source(source)
    entry = result.get("entry", result)
    data = entry.get("data") if isinstance(entry, dict) else None
    if isinstance(data, dict):
        for field, source in data.items():
            if field in _JS_FIELDS and isinstance(source, str) and previous.get(f"{field}.js") != source:
                data[field] = format_editor_source(source)
    if isinstance(result.get("snapshot"), dict):
        result["snapshot"] = format_editor_payload(result["snapshot"], object_type, current=current)
    return result
