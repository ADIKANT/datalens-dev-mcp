"""Static Editor checks. Never execute source in the Python process."""
from __future__ import annotations

import ast
import json
import re
from bisect import bisect_right
from html import unescape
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


_HTML_PARTS = re.compile(
    rb"<(a|svg|g|polyline|path|line|rect|polygon|circle|ellipse|text|use)(?=\s|$)"
    rb"|>|(?<!\S)(rel|vector-effect)\s*=", re.IGNORECASE,
)


def _unsupported_attributes(nodes) -> dict[bytes, int]:
    """Follow opening tags across literal fragments without matching surrounding prose."""
    opened, found = {}, {}
    for fragment in nodes:
        if fragment.type != "string_fragment":
            continue
        literal = fragment.parent
        while literal.parent and literal.parent.type in {"binary_expression", "parenthesized_expression"}:
            literal = literal.parent
        for part in _HTML_PARTS.finditer(fragment.text):
            if part[1]:
                opened[literal.id] = part[1].lower()
            elif part[0] == b">":
                opened.pop(literal.id, None)
            elif literal.id in opened:
                attr = part[2].lower()
                unsupported = b"rel" if opened[literal.id] == b"a" else b"vector-effect"
                if attr == unsupported:
                    found.setdefault(attr, fragment.start_byte + part.start())
    return found


def has_copy_separator(text: Any) -> bool:
    """Match a spaced separator while retaining embedded units and identifiers."""
    return isinstance(text, str) and bool(re.search(r"\s\u00b7\s", unescape(text)))


def _composed_label(fragment: Node) -> bool:
    literal = fragment.parent
    expression = literal.parent
    if literal.type == "template_string" and any(c.type == "template_substitution" for c in literal.named_children):
        return True
    if expression is not None and expression.type == "arguments" and len(_children(expression)) == 1:
        method = expression.parent.child_by_field_name("function")
        return (
            method is not None
            and method.type == "member_expression"
            and method.child_by_field_name("property").text == b"join"
        )
    return (
        expression is not None
        and expression.type == "binary_expression"
        and expression.child_by_field_name("operator").text == b"+"
    )


_SELECTOR_GUARDS = Query(LANGUAGE, """
    (lexical_declaration "const" (variable_declarator name: (identifier) value: (binary_expression)) @local)
    (if_statement
        condition: (parenthesized_expression) @condition
        consequence: [(throw_statement) (statement_block . (comment)* . (throw_statement))])
""")


def _length_cap(node: Node) -> bool:
    # Ignore empty-list and uniqueness checks. These do not indicate pagination.
    if node.type != "binary_expression" or node.child_by_field_name("operator").text not in (b">", b">="):
        return False
    left = node.child_by_field_name("left")
    right = node.child_by_field_name("right")
    return (
        left.type == "member_expression"
        and left.child_by_field_name("property").text == b"length"
        and right.type == "number"
        and bool(re.fullmatch(rb"(?:[2-9]|[1-9][0-9]+)", right.text))
    )


def _overflow_guards(root: Node):
    """Match direct bounds and preceding local constants in the same lexical block."""
    nodes = QueryCursor(_SELECTOR_GUARDS).captures(root)
    caps = {
        (decl.parent.parent.id, decl.child_by_field_name("name").text): decl.end_byte
        for decl in nodes.get("local", ())
        if _length_cap(decl.child_by_field_name("value"))
    }
    for guard in sorted(nodes.get("condition", ()), key=lambda node: node.start_byte):
        # Do not classify mixed validation failures (e.g. unknown field OR damaged response).
        pending = [guard]
        while pending:
            node = pending.pop()
            if node.type == "parenthesized_expression" or (
                node.type == "binary_expression" and node.child_by_field_name("operator").text == b"&&"
            ):
                pending.extend(_children(node))
            elif _length_cap(node) or (
                node.type == "identifier"
                and caps.get((guard.parent.parent.id, node.text), guard.end_byte) < guard.start_byte
            ):
                yield guard
                break


def source_advice(source: str, path: str) -> list[dict[str, str]]:
    result = []
    def add(code: str, row: int, message: str) -> None:
        result.append({"code": code, "path": f"{path}/{row + 1}", "message": message})

    root = tree(source)
    if path.endswith("/controls.js") and not root.has_error and "throw" in source:
        for guard in _overflow_guards(root):
            add("selector_overflow_throw", guard.start_point.row,
                "Проверьте фильтр при превышении лимита вариантов. Ошибка остановит весь блок. "
                "Оставьте доступными поиск, предыдущие поля и сброс выбора.")
    nodes = sorted(QueryCursor(_ADVICE).captures(root).get("node", ()), key=lambda n: n.start_byte)
    lines = [m.start() for m in re.finditer(b"\n", source.encode())]
    comments = [(bisect_right(lines, n.end_byte), n.text.decode()) for n in nodes if n.type == "comment"]
    lowered = source.lower()
    if ("rel" in lowered or "vector-effect" in lowered) and any(
        n.type == "call_expression" and (fn := n.child_by_field_name("function")) and fn.text == b"Editor.generateHtml"
        for n in nodes
    ):
        positions = _unsupported_attributes(nodes)
        if b"rel" in positions:
            add("js_link_attribute", bisect_right(lines, positions[b"rel"]),
                'DataLens отклоняет атрибут rel в ссылке. Проверьте адрес и разметку в Editor.')
        if b"vector-effect" in positions:
            add("js_svg_attribute", bisect_right(lines, positions[b"vector-effect"]),
                "В DataLens Cloud атрибут vector-effect останавливает отрисовку SVG. "
                "Уберите его и проверьте ширину и толщину линии в Editor.")
    for index, line in enumerate(source.splitlines()):
        if len(line) > 150 and not line.lstrip().startswith(("//", "/*")):
            add("js_long_expression", index, "Разбейте длинное выражение на строки, сохранив текст литералов.")
            break
    for node in nodes:
        row = bisect_right(lines, node.start_byte)
        if (
            node.type == "string_fragment"
            and path.endswith("/prepare.js")
            and has_copy_separator(node.text.decode())
            and _composed_label(node)
        ):
            add("widget_copy_separator", row,
                "Проверьте подпись после подстановки значений. Разделите фразы точкой или переносом строки.")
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
