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


_QUOTED_STRINGS = Query(LANGUAGE, "(string) @literal")
_STRING_ESCAPES = re.compile(rb"\\(?:\r\n|[\s\S])|[\r\n]")


def syntax_error(root: Node, source: str) -> str | None:
    """Check the parsed source without executing it or exposing its contents."""
    def line_at(offset: int) -> int:
        return 1 + len(re.findall(rb"\r\n?|\n", source.encode("utf-8")[:offset]))

    if root.has_error:
        node = root
        while not (node.is_error or node.is_missing):
            child = next((part for part in node.children if part.has_error), None)
            if child is None:
                break
            node = child
        return f"Invalid or unsupported JavaScript syntax on line {line_at(node.start_byte)}"
    # The grammar can treat a newline before the closing quote as whitespace.
    # Template strings are a different node. Consume escapes in pairs so two
    # backslashes do not make the following newline a line continuation.
    strings = QueryCursor(_QUOTED_STRINGS).captures(root).get("literal", ())
    for literal in sorted(strings, key=lambda n: n.start_byte):
        text = literal.text
        if b"\n" not in text and b"\r" not in text:
            continue
        for token in _STRING_ESCAPES.finditer(text):
            if token[0] in (b"\r", b"\n"):
                line = line_at(literal.start_byte + token.start())
                return f"Unescaped line break in a quoted string on line {line}. Use \\n or a template literal."
    return None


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


_CALLS = Query(LANGUAGE, "(call_expression) @call")


def _editor_call(node: Node, name: bytes) -> bool:
    fn = node.child_by_field_name("function")
    if not fn or fn.type not in ("member_expression", "subscript_expression"):
        return False
    obj = fn.child_by_field_name("object")
    prop = fn.child_by_field_name("property") or fn.child_by_field_name("index")
    return bool(obj and obj.text == b"Editor" and prop and (
        prop.type == "property_identifier" and prop.text == name
        or prop.type == "string" and prop.text[1:-1] == name))


def activity_issue(root: Node, variant: str, available: bool, has_tab: bool | None, tab: str):
    """Reject proven server calls. A named handler can also be passed to wrapFn elsewhere."""
    for call in QueryCursor(_CALLS).captures(root).get("call", ()):
        if not _editor_call(call, b"runActivity"):
            continue
        if variant not in ("advanced-chart_node", "advanced_chart"):
            return "activity_variant", "Editor.runActivity requires an Advanced chart. Use event configuration on other supported charts."
        if not available:
            return "activity_unsupported", "The active contract has no Activities tab for Advanced charts."
        parent = call.parent
        functions = {"function_expression", "function_declaration", "arrow_function", "method_definition"}
        while parent and parent.type not in functions:
            parent = parent.parent
        if not parent or tab != "prepare":
            return "activity_server_call", "Call Editor.runActivity inside an Editor.wrapFn client handler in Prepare."
        if has_tab is False:
            return "activity_tab_missing", "Define the Activities tab before invoking Editor.runActivity."
    return None


def parameter_reads(tabs) -> set[str] | None:
    """Direct Editor reads only. Unknown or dynamic access cannot prove a missing binding."""
    names = set()
    for key in ("sources.js", "prepare.js", "controls.js"):
        source = tabs.get(key)
        if not isinstance(source, str) or "getParam" not in source:
            continue
        root = tree(source)
        if root.has_error:
            return None
        for call in QueryCursor(_CALLS).captures(root).get("call", ()):
            fn = call.child_by_field_name("function")
            if not fn or fn.text not in {b"Editor.getParams", b"Editor.getParam"}:
                continue
            if fn.text == b"Editor.getParam":
                args = _children(call.child_by_field_name("arguments"))
                index = args[0] if args else None
            else:
                parent = call.parent
                if parent.type == "member_expression":
                    names.add(parent.child_by_field_name("property").text.decode())
                    continue
                index = parent.child_by_field_name("index") if parent.type == "subscript_expression" else None
            if not index or index.type != "string":
                return None
            try:
                names.add(_literal(index))
            except (ValueError, SyntaxError, TypeError):
                return None
    return names


_ADVICE = Query(
    LANGUAGE,
    "[(comment) (call_expression) (string_fragment) (escape_sequence) "
    "(function_declaration) (function_expression) (arrow_function)] @node",
)


_SVG_ELEMENTS = frozenset(b"svg g polyline path line rect polygon circle ellipse text use".split())
_FRAGILE_INK = re.compile(
    rb"""(?:^|[;"'\s])color\s*:\s*(?:var\(\s*--g-color-text-(?:secondary|hint|positive|danger|warning)\b|"""
    rb"""#[0-9a-f]{3}(?:[0-9a-f]{3})?(?=[;\s"']|$))""", re.IGNORECASE,
)


def _unmixed_text(fragment: Node, html: bool) -> bool:
    text = fragment.text
    if html and _FRAGILE_INK.search(text):
        return True
    if not text.startswith(b"var(--g-color-text-"):
        return False
    parent = fragment.parent.parent if fragment.parent else None
    if parent is None:
        return False
    if html and parent.type == "variable_declarator":
        name = parent.child_by_field_name("name")
        return (name is not None and name.text in {b"muted", b"secondary", b"hint", b"sub"}
                and text.startswith((b"var(--g-color-text-secondary", b"var(--g-color-text-hint")))
    if parent.type == "ternary_expression":
        parent = parent.parent
    if parent is None or parent.type != "assignment_expression":
        return False
    target = parent.child_by_field_name("left")
    return (target is not None and target.text in {b"css.color", b"style.color"}
            and not text.startswith(b"var(--g-color-text-primary"))


_HTML_PARTS = re.compile(
    rb"""<([a-z][\w:-]*)(?=\s|>|$)|[>"']|(?<!\S)(rel|vector-effect|data-role|href)\s*=""", re.IGNORECASE,
)
_QUERY_LINK = re.compile(rb"""\s*(?:\\?['"]\s*)?\?""")


def _unsupported_markup(nodes) -> dict[bytes, int]:
    """Follow opening tags across literal fragments without matching surrounding prose."""
    opened, quoted, found = {}, {}, {}
    for fragment in nodes:
        if fragment.type not in {"string_fragment", "escape_sequence"}:
            continue
        literal = fragment.parent
        while literal.parent and literal.parent.type in {"binary_expression", "parenthesized_expression"}:
            literal = literal.parent
        for part in _HTML_PARTS.finditer(fragment.text):
            if literal.id in quoted:
                if part[0] == quoted[literal.id]:
                    quoted.pop(literal.id)
                continue
            if part[0] in {b'"', b"'"}:
                if literal.id in opened:
                    quoted[literal.id] = part[0]
            elif part[1]:
                opened[literal.id] = part[1].lower()
                if opened[literal.id] == b"colgroup":
                    found.setdefault(b"colgroup", fragment.start_byte + part.start())
            elif part[0] == b">":
                opened.pop(literal.id, None)
            elif literal.id in opened:
                attr = part[2].lower()
                tag = opened[literal.id]
                if (attr == b"data-role" or (attr == b"rel" and tag == b"a")
                        or (attr == b"vector-effect" and tag in _SVG_ELEMENTS)):
                    found.setdefault(attr, fragment.start_byte + part.start())
                elif attr == b"href" and tag == b"a":
                    # Escaped quotes split a JS string into several fragments. Stay
                    # within this literal so an interpolated base URL stays opaque.
                    offset = fragment.start_byte + part.end() - fragment.parent.start_byte
                    if _QUERY_LINK.match(fragment.parent.text, offset):
                        found.setdefault(attr, fragment.start_byte + part.start())
    return found


_FIXED_SVG = re.compile(rb"""<svg\b[^>]*?\swidth\s*=\s*['"]?[1-9]\d{2,}(?:px)?(?=['"\s>])""", re.IGNORECASE)
_CANVAS_FLOOR = re.compile(rb"(?:^|[;'\x22\s])min-width\s*:\s*(?:[1-9]\d{2,}px\b|$)", re.IGNORECASE)
_ACTION_PROPERTY = Query(
    LANGUAGE, "[(pair key: (_) @key) (method_definition name: (_) @key)]",
)


def _paging_footer(nodes, fragments):
    """Find scroll container + sibling in paged HTML. Only the viewer can confirm the click target."""
    for node in nodes:
        if node.type != "call_expression":
            continue
        fn = node.child_by_field_name("function")
        if not fn or fn.text != b"Chart.setState":
            continue
        args = node.child_by_field_name("arguments")
        if any(key.text.strip(b"'\"").lower() in {b"page", b"pagenumber", b"pageindex"}
               for arg in args.named_children if arg.type == "object"
               for item in arg.named_children if (key := item.child_by_field_name("key"))):
            break
    else:
        return None
    for fragment, text in fragments:
        if not re.search(rb"<div\b[^>]*\boverflow(?:-y)?\s*:\s*(?:auto|scroll)\b", text):
            continue
        expr = fragment.parent
        while expr.parent and expr.parent.type == "binary_expression":
            expr = expr.parent
            right = expr.child_by_field_name("right")
            if right.type != "identifier" or expr.child_by_field_name("operator").text != b"+":
                continue
            suffix = expr.child_by_field_name("left").child_by_field_name("right")
            if suffix and suffix.type == "string" and suffix.text[1:-1].rstrip().lower().endswith(b"</div>"):
                return right
    return None


def _widget_advice(root, nodes, lines, add):
    """Look for concrete layout risks. An AST cannot prove clipping or a successful hit."""
    fragments = [(n, n.text.lower()) for n in nodes if n.type == "string_fragment"]
    if any(b"<svg" in text for _, text in fragments):
        for node, text in fragments:
            fixed = _FIXED_SVG.search(text)
            if fixed and re.search(rb"(?:max-)?width\s*:\s*100%", text[fixed.start():].split(b">", 1)[0]):
                fixed = None
            # A separate scrolling legend, a sticky header or a detail table can
            # have its own minimum width inside an otherwise responsive chart.
            canvas = (re.search(rb"<svg\b[^>]*$", text)
                      or b"<" not in text and re.search(rb"\bheight\s*:\s*100%", text))
            floor = _CANVAS_FLOOR.search(text) if canvas else None
            if floor and text.rstrip().endswith(b":"):
                # Only an unconditional floor, e.g. min-width: + width + px. A guarded
                # fallback for an explicitly dense view needs a separate runtime check.
                literal = node if node.parent.type == "template_string" else node.parent
                sibling = literal.next_named_sibling
                if not sibling or not re.fullmatch(rb"(?:\$\{)?\s*[\w.]+\s*\}?", sibling.text):
                    floor = None
            if fixed or floor:
                add("editor_svg_fit_review", bisect_right(lines, node.start_byte + (fixed or floor).start()),
                    "Проверьте ширину SVG при сужении виджета. Сравните границы области и последней группы "
                    "до прокрутки. В render пересчитайте шкалу и размещение подписей по options.width и "
                    "options.height. У таблицы с прокруткой проверьте доступ к последней колонке.")
                break

    keys = {n.text.strip(b"'\"").lower() for n in QueryCursor(_ACTION_PROPERTY).captures(root).get("key", ())}
    if b"click" in keys and keys.intersection({b"page", b"pagenumber", b"pageindex"}):
        footer = _paging_footer(nodes, fragments)
        if footer and any(b"data-id" in text for _, text in fragments):
            add("editor_paging_review", bisect_right(lines, footer.start_byte),
                "Перейдите в конец и вернитесь в начало. Сверьте первую строку и позицию прокрутки. "
                "Если нажатие получает data-id строки, поместите кнопки перед списком в HTML "
                "и оставьте их внизу через CSS order.")
    # Detect actual title reads inside the tooltip, not text in comments or other handlers.
    if b"tooltip" in keys:
        for node in nodes:
            if node.type != "call_expression":
                continue
            fn = node.child_by_field_name("function")
            args = node.child_by_field_name("arguments")
            if not fn or not fn.text.endswith(b".getAttribute") or not args or len(args.named_children) != 1:
                continue
            if args.named_children[0].text not in {b"'title'", b'"title"'}:
                continue
            parent = node.parent
            while parent:
                key = parent.child_by_field_name("key") if parent.type == "pair" else None
                if key and key.text.strip(b"'\"") == b"tooltip":
                    add("editor_tooltip_title_review", bisect_right(lines, node.start_byte),
                        "Проверьте, нет ли второй подсказки браузера. Передайте в tooltip.renderer "
                        "идентификатор ячейки и покажите категорию, период, показатель и значение с единицей.")
                    break
                parent = parent.parent
            if parent:
                break
    pointers = [n for n, text in fragments if re.search(rb"\bcursor\s*:\s*pointer\b", text)]
    if not pointers or not any(b"data-id" in text for _, text in fragments):
        return
    if keys.isdisjoint({b"click", b"onclick", b"mousedown", b"pointerdown"}) and not any(
        b"<a " in text or b"href=" in text for _, text in fragments
    ):
        add("editor_interaction_review", bisect_right(lines, pointers[0].start_byte),
            "У элемента с курсором для нажатия проверьте обработчик events.click. "
            "Нажмите на знак и текст по отдельности. Убедитесь, что повторное нажатие возвращает исходный вид.")
    elif b"tooltip" in keys:
        for pointer in pointers:
            literal = pointer.parent
            while literal.parent and literal.parent.type in {"binary_expression", "parenthesized_expression"}:
                literal = literal.parent
            style = literal.text.lower()
            button = re.search(rb"\bdisplay\s*:\s*inline-(?:flex|grid|block)\b|<button\b|\brole=['\x22]?button", style)
            if (button and b"z-index" in style and re.search(rb"\bposition\s*:\s*(?:relative|absolute)", style)
                    and not re.search(rb"\bpointer-events\s*:\s*none\b", style)):
                add("editor_hit_target_review", bisect_right(lines, pointer.start_byte),
                    "Проверьте, какой data-id получает нажатие по тексту и значку кнопки рядом с подсказкой. "
                    "После изменения размера проверьте переключение и возврат к исходному виду.")
                break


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


_OVERFLOW_GUARDS = Query(LANGUAGE, """
    (lexical_declaration "const" (variable_declarator name: (identifier) value: (binary_expression)) @local)
    (lexical_declaration "const" (variable_declarator name: (identifier) value: (number)) @bound)
    (if_statement
        condition: (parenthesized_expression) @condition
        consequence: [(throw_statement) (statement_block . (comment)* . (throw_statement))])
""")


def _length_cap(node: Node, scope: int, bounds: dict, rows_only: bool) -> bool:
    # Ignore empty-list and uniqueness checks. These do not indicate pagination.
    if node.type != "binary_expression" or node.child_by_field_name("operator").text not in (b">", b">="):
        return False
    left = node.child_by_field_name("left")
    right = node.child_by_field_name("right")
    if left.type != "member_expression" or left.child_by_field_name("property").text != b"length":
        return False
    if rows_only:
        rows = left.child_by_field_name("object")
        if rows.type == "member_expression":
            rows = rows.child_by_field_name("property")
        if rows.type not in ("identifier", "property_identifier") or not re.fullmatch(
            rb"(?:rows|[A-Za-z_$][\w$]*(?:Rows|_rows))", rows.text
        ):
            return False
    if right.type == "identifier":
        decl = bounds.get((scope, right.text))
        if not decl or decl.end_byte >= node.start_byte:
            return False
        right = decl.child_by_field_name("value")
    return right.type == "number" and bool(re.fullmatch(rb"(?:[2-9]|[1-9][0-9]+)", right.text.replace(b"_", b"")))


def _overflow_guards(root: Node, *, rows_only: bool = False):
    """Match direct bounds and preceding local constants in the same lexical block."""
    nodes = QueryCursor(_OVERFLOW_GUARDS).captures(root)
    bounds = {(d.parent.parent.id, d.child_by_field_name("name").text): d for d in nodes.get("bound", ())}
    caps = {
        (decl.parent.parent.id, decl.child_by_field_name("name").text): decl.end_byte
        for decl in nodes.get("local", ())
        if _length_cap(decl.child_by_field_name("value"), decl.parent.parent.id, bounds, rows_only)
    }
    for guard in sorted(nodes.get("condition", ()), key=lambda node: node.start_byte):
        # Do not classify mixed validation failures (e.g. unknown field OR damaged response).
        pending = [guard]
        scope = guard.parent.parent.id
        while pending:
            node = pending.pop()
            if node.type == "parenthesized_expression" or (
                node.type == "binary_expression" and node.child_by_field_name("operator").text == b"&&"
            ):
                pending.extend(_children(node))
            elif _length_cap(node, scope, bounds, rows_only) or (
                node.type == "identifier" and caps.get((scope, node.text), guard.end_byte) < guard.start_byte
            ):
                yield guard
                break


def _static_query(node: Node) -> str | None:
    """Accept literal queries and the join form produced by sql_literal, never expressions."""
    parent = node.parent
    if not parent or parent.type == "binary_expression":
        return None
    if node.type == "template_string":
        if parent.type in ("call_expression", "array") or any(c.type != "string_fragment" for c in node.named_children):
            return None
        return node.text[1:-1].decode()
    if parent.type != "array" or parent.named_child_count == 1:
        return _literal(node)
    if parent.named_child(0) != node:
        return None
    member = parent.parent
    call = member.parent if member and member.type == "member_expression" else None
    if (call and call.type == "call_expression" and call.parent.type != "binary_expression"
            and member.child_by_field_name("property").text == b"join"
            and call.child_by_field_name("arguments").text in {b"('')", b'("")'}):
        parts = _children(parent)
        if all(part.type == "string" for part in parts):
            return "".join(_literal(part) for part in parts)
    return None


_SQL_LITERALS = Query(LANGUAGE, "[(string) (template_string)] @literal")


def _sql_warnings(root: Node, path: str, lines: list[int]):
    from datalens_dev_mcp.api.sql_analysis import join_using_warnings, literal_sql_issue

    literals = QueryCursor(_SQL_LITERALS).captures(root).get("literal", ())
    for node in sorted(literals, key=lambda token: token.start_byte):
        if not re.match(rb"(?:\s|\\[nrt])*(?:with|select)\b", node.text[1:], re.IGNORECASE):
            continue
        try:
            sql = _static_query(node)
        except (SyntaxError, ValueError, TypeError, RecursionError):
            continue
        if not sql:
            continue
        location = f"{path}/{bisect_right(lines, node.start_byte) + 1}"
        if issue := literal_sql_issue(sql):
            code, line = issue
            details = ("Проверьте парные скобки." if code == "sql_delimiter_mismatch" else
                       "У if больше трех аргументов. Для нескольких условий в ClickHouse проверьте multiIf.")
            yield {"code": code, "path": location, "message": f"Строка {line} в тексте SQL. {details}"}
        else:
            yield from join_using_warnings(sql, location)


def source_advice(source: str, path: str) -> list[dict[str, str]]:
    result = []
    def add(code: str, row: int, message: str) -> None:
        result.append({"code": code, "path": f"{path}/{row + 1}", "message": message})

    root = tree(source)
    lines = [m.start() for m in re.finditer(b"\n", source.encode())]
    if path.endswith("/controls.js") and not root.has_error and "throw" in source:
        for guard in _overflow_guards(root):
            add("selector_overflow_throw", bisect_right(lines, guard.start_byte),
                "Проверьте фильтр при превышении лимита вариантов. Ошибка остановит весь блок. "
                "Оставьте доступными поиск, предыдущие поля и сброс выбора.")
    if path.endswith("/prepare.js") and not root.has_error and "throw" in source:
        for guard in _overflow_guards(root, rows_only=True):
            add("source_row_limit_throw", bisect_right(lines, guard.start_byte),
                "При достижении порога исключение остановит показ чарта. Сохраните защиту от неполных итогов. "
                "Проверьте границу выборки, отбор на источнике и возможность показать следующую страницу.")
    nodes = sorted(QueryCursor(_ADVICE).captures(root).get("node", ()), key=lambda n: n.start_byte)
    comments = [(bisect_right(lines, n.end_byte), n.text.decode()) for n in nodes if n.type == "comment"]
    lowered = source.lower()
    if path.endswith("/sources.js") and not root.has_error and "select" in lowered:
        result.extend(_sql_warnings(root, path, lines))
    html = "generateHtml" in source and any(
        n.type == "call_expression" and (fn := n.child_by_field_name("function")) and fn.text == b"Editor.generateHtml"
        for n in nodes
    )
    if html and path.endswith("/prepare.js") and not root.has_error and (
        "<svg" in lowered or "cursor" in lowered or "tooltip" in lowered or "overflow" in lowered
    ):
        _widget_advice(root, nodes, lines, add)
    if html and any(part in lowered for part in ("rel", "vector-effect", "data-role", "href", "colgroup")):
        positions = _unsupported_markup(nodes)
        if b"colgroup" in positions:
            add("editor_table_markup_review", bisect_right(lines, positions[b"colgroup"]),
                "В Enterprise 26.10 Editor.generateHtml отклоняет colgroup. "
                "Укажите ширину столбцов в ячейках первой строки и откройте таблицу на дашборде.")
        if b"href" in positions and path.endswith("/prepare.js"):
            add("editor_query_link_review", bisect_right(lines, positions[b"href"]),
                "Editor.generateHtml может отклонить ссылку, которая начинается с вопросительного знака. "
                "Возьмите полный адрес открытого дашборда, укажите нужную вкладку и проверьте переход.")
        if b"data-role" in positions:
            add("js_html_attribute", bisect_right(lines, positions[b"data-role"]),
                "DataLens Cloud отклоняет атрибут data-role. Уберите его. "
                "Если обработчику нужен идентификатор, используйте data-id.")
        if b"rel" in positions:
            add("js_link_attribute", bisect_right(lines, positions[b"rel"]),
                'DataLens отклоняет атрибут rel в ссылке. Проверьте адрес и разметку в Editor.')
        if b"vector-effect" in positions:
            add("js_svg_attribute", bisect_right(lines, positions[b"vector-effect"]),
                "В DataLens Cloud атрибут vector-effect останавливает отрисовку SVG. "
                "Уберите его и проверьте ширину и толщину линии в Editor.")
    if path.endswith("/prepare.js") and "color" in lowered:
        # A literal is evidence of a style to inspect. Custom JS can still
        # compute another surface or override the style at render time.
        for node in nodes:
            if node.type == "string_fragment" and _unmixed_text(node, html):
                add("editor_text_contrast_review", bisect_right(lines, node.start_byte),
                    "Проверьте цвет подписи на фактической подложке в обеих темах. "
                    "Учитывайте прозрачность текста, фон ячейки и подсказки. "
                    "Для мелкого текста нужен контраст 4,5:1. Начните с var(--g-color-text-primary).")
                break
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
            if _editor_call(node, b"runActivity"):
                add("activity_async", row, "Вызовите Editor.runActivity в обработчике Editor.wrapFn. "
                    "Передайте params явно. Пока идет вызов, повторные нажатия игнорируются. "
                    "Проверьте результат в handleResponse и состояние кнопки после ошибки.")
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
