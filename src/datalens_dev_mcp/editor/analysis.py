"""Static Editor checks. Never execute source in the Python process."""
from __future__ import annotations

import ast
import json
import re
from bisect import bisect_right
from typing import Any

import tree_sitter_javascript
from tree_sitter import Language, Node, Parser, Query, QueryCursor

LANGUAGE = Language(tree_sitter_javascript.language())


def tree(source: str) -> Node:
    return Parser(LANGUAGE).parse(source.encode("utf-8")).root_node


def _children(node: Node) -> list[Node]:
    return [child for child in node.named_children if child.type != "comment"]


def _literal(node: Node) -> Any:
    """Accept only a literal data tree, never getters, spreads, references or expressions."""
    text = node.text.decode()
    if node.type == "string":
        if text.startswith("'"):
            # Only the grammar's string token, not a general JS expression.
            value = ast.literal_eval(text)
            if not isinstance(value, str):
                raise ValueError
            return value
        return json.loads(text)
    if node.type in {"number", "true", "false", "null", "unary_expression"}:
        return json.loads(text)
    if node.type == "array":
        if sum(child.type == "," for child in node.children) > len(_children(node)):
            raise ValueError
        return [_literal(item) for item in _children(node)]
    if node.type == "object":
        result = {}
        for pair in _children(node):
            if pair.type != "pair":
                raise ValueError
            key = pair.child_by_field_name("key")
            if key.type not in {"property_identifier", "string"}:
                raise ValueError
            name = key.text.decode() if key.type == "property_identifier" else _literal(key)
            if name in result or name == "__proto__":
                raise ValueError
            result[name] = _literal(pair.child_by_field_name("value"))
        return result
    raise ValueError


def exported_parameters(source: Any) -> dict | None:
    if not isinstance(source, str):
        return None
    root = tree(source)
    body = _children(root)
    if root.has_error or len(body) != 1 or body[0].type != "expression_statement":
        return None
    expressions = _children(body[0])
    if len(expressions) != 1 or expressions[0].type != "assignment_expression":
        return None
    assignment = expressions[0]
    left = assignment.child_by_field_name("left")
    right = assignment.child_by_field_name("right")
    if not left or not right or left.type != "member_expression" or right.type != "object":
        return None
    if [child.text for child in _children(left)] != [b"module", b"exports"]:
        return None
    try:
        return _literal(right)
    except (ValueError, TypeError, SyntaxError, RecursionError):
        return None


_ADVICE = Query(
    LANGUAGE,
    "[(comment) (call_expression) (string_fragment) (function_declaration) (function_expression) (arrow_function)] @node",
)


def _unsupported_link_attribute(nodes) -> int | None:
    """Follow an opening tag across literal parts of the same link expression."""
    anchors = set()
    for fragment in nodes:
        if fragment.type != "string_fragment":
            continue
        literal = fragment.parent
        while literal.parent and literal.parent.type in {"binary_expression", "parenthesized_expression"}:
            literal = literal.parent
        for part in re.finditer(rb"<a(?=\s)|>|(?<=\s)rel\s*=", fragment.text, re.IGNORECASE):
            if part[0].startswith(b"<"):
                anchors.add(literal.id)
            elif part[0] == b">":
                anchors.discard(literal.id)
            elif literal.id in anchors:
                return fragment.start_byte + part.start()
    return None


def source_advice(source: str, path: str) -> list[dict[str, str]]:
    result = []
    def add(code: str, row: int, message: str) -> None:
        result.append({"code": code, "path": f"{path}/{row + 1}", "message": message})

    root = tree(source)
    nodes = sorted(QueryCursor(_ADVICE).captures(root).get("node", ()), key=lambda n: n.start_byte)
    lines = [m.start() for m in re.finditer(b"\n", source.encode())]
    comments = [(bisect_right(lines, n.end_byte), n.text.decode()) for n in nodes if n.type == "comment"]
    if "rel" in source.lower() and any(
        n.type == "call_expression" and (fn := n.child_by_field_name("function")) and fn.text == b"Editor.generateHtml"
        for n in nodes
    ):
        position = _unsupported_link_attribute(nodes)
        if position is not None:
            add("js_link_attribute", bisect_right(lines, position),
                'DataLens отклоняет атрибут rel в ссылке. Проверьте адрес и разметку в Editor.')
    for index, line in enumerate(source.splitlines()):
        if len(line) > 150 and not line.lstrip().startswith(("//", "/*")):
            add("js_long_expression", index, "Разбейте длинное выражение на строки, сохранив текст литералов.")
            break
    for node in nodes:
        row = bisect_right(lines, node.start_byte)
        if node.type == "call_expression":
            fn = node.child_by_field_name("function")
            if not fn:
                continue
            if fn.text == b"Editor.getId":
                args = _children(node.child_by_field_name("arguments"))
                key = args[0].text.decode().strip("\"'") if args else ""
                key = key if re.fullmatch(r"[\w.-]{1,60}", key) else "Editor.getId"
                if not any(key in text or 0 <= row - end <= 2 for end, text in comments):
                    add("js_connector_comment_missing", row, f"Поясните, для чего используется подключение {key}.")
            elif fn.text in (b"where.push", b"filters.push") and not any(
                0 <= row - end <= 3 or re.search(r"фильтр|отбор", text, re.IGNORECASE) for end, text in comments
            ):
                add("js_filter_comment_missing", row, "Поясните назначение фильтра и поведение при пустом выборе.")
        if node.type not in {"function_declaration", "arrow_function", "function_expression"}:
            continue
        name = node.child_by_field_name("name")
        if name is None and node.parent and node.parent.type == "variable_declarator":
            name = node.parent.child_by_field_name("name")
        if not name or name.type != "identifier":
            continue
        if bisect_right(lines, node.end_byte) - row < 4 and not re.search(rb"[/\*%?]|\.reduce\(", node.text):
            continue
        if not any(0 <= row - end <= 2 for end, _ in comments):
            add("js_function_comment_missing", row,
                f"Поясните расчет или граничные условия функции {name.text.decode()[:64]}.")
    return result


def comment_value(value: str) -> str:
    """Names in generated line comments cannot introduce another source line."""
    return re.sub(r"[\x00-\x1f\u2028\u2029]", " ", str(value))[:56]


def sql_literal(sql: str) -> str:
    # Split on source lines and safe Unicode code point boundaries. Joining with
    # the empty string preserves CRLF, escapes, leading whitespace and the final LF.
    if len(json.dumps(sql, ensure_ascii=False)) <= 68 and "\n" not in sql and "\r" not in sql:
        return json.dumps(sql, ensure_ascii=False)
    fragments = []
    for line in sql.splitlines(keepends=True):
        while line:
            length = min(len(line), 68)
            while length > 1 and len(json.dumps(line[:length], ensure_ascii=False)) > 72:
                length -= 1
            if length < len(line) and line.rfind(" ", 0, length) > length // 2:
                length = line.rfind(" ", 0, length) + 1
            fragments.append(json.dumps(line[:length], ensure_ascii=False).replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))
            line = line[length:]
    return "[\n  " + ",\n  ".join(fragments) + "\n].join('')"
