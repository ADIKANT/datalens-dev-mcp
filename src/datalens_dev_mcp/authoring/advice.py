"""Local, non-blocking advice about the changed surface, separate from validation."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from datalens_dev_mcp.editor.analysis import has_copy_separator, source_advice


def unique(rows: list[dict]) -> list[dict]:
    return list({(item["code"], item["path"], item["message"]): item for item in rows}.values())


def _mapping(value: Any) -> Mapping:
    return value if isinstance(value, Mapping) else {}


def _array(value: Any) -> list:
    return value if isinstance(value, list) else []


def advice(draft: Mapping, *, current: Mapping | None = None, prefix: str = "", registry: Any = None) -> list[dict]:
    from datalens_dev_mcp.editor.formatting import source_tabs

    result = []

    def add(code: str, path: str, message: str) -> None:
        result.append({"code": code, "path": prefix + path, "message": message})

    previous = source_tabs(current or {})
    for name, text in source_tabs(draft).items():
        if text and text != previous.get(name):
            result.extend(source_advice(text, f"{prefix}tabs/{name}"))
    contract = _mapping(draft.get("visual_contract"))
    if contract:
        title = _mapping(contract.get("visible_title"))
        placement = _mapping(draft.get("placement"))
        if (
            title.get("visible")
            and title.get("owner") == "body"
            and _mapping(placement.get("title")).get("owner") == "widget"
        ):
            add("duplicate_title", "placement/title", "Заголовок уже показан внутри чарта.")
        hint = _mapping(contract.get("hint"))
        if (
            hint.get("enabled")
            and not hint.get("text")
            and draft.get("recipe_id") not in {"selector"}
            and not _mapping(placement.get("hint")).get("text")
        ):
            add("widget_hint_missing", "placement/hint", "Укажите методику расчета в подсказке виджета.")
        bindings = _mapping(draft.get("bindings"))
        metric = _mapping(bindings.get("metric"))
        if metric.get("aggregation") in ("ratio", "share") and not metric.get("denominator"):
            add("metric_denominator_missing", "bindings/metric", "Для расчетной доли укажите знаменатель.")
        comparison = _mapping(bindings.get("comparison"))
        if comparison and _mapping(contract.get("comparison")).get("enabled") is not False:
            if not any(comparison.get(k) for k in ("label", "method", "period", "field_guid")):
                add(
                    "comparison_context_missing",
                    "bindings/comparison",
                    "Укажите, с каким периодом сравнивается показатель.",
                )
            if not metric.get("direction") and not comparison.get("direction"):
                add("metric_direction_unknown", "bindings/metric", "Уточните, означает ли рост показателя улучшение.")
        if draft.get("recipe_id") in {
            "kpi_sparkline",
            "period_series",
            "heatmap",
            "time_comparison",
            "categorical_bar",
        }:
            add("visual_review_required", "visual_contract/labels", "Проверьте подписи в реальных размерах виджета.")
    wizard = _mapping(draft.get("wizard"))
    roles = _mapping(wizard.get("roles"))
    if wizard.get("legend") == "show" and not roles.get("colors") and len(_array(roles.get("y"))) == 1:
        add("legend_redundant", "wizard/legend", "Легенда повторяет единственную серию.")
    spec = _mapping(draft.get("dashboard") or draft.get("report") or draft.get("snapshot") or draft)
    if "dashboard" in draft or "tabs" in spec and isinstance(spec["tabs"], list):
        _draft_widgets(spec, registry, add)
    _native_widgets(_data(spec), _data(current or {}), add)
    return unique(result)


def _data(snapshot: Mapping) -> Mapping:
    return _mapping(_mapping(snapshot.get("entry") or snapshot).get("data"))


def _by_id(rows: Any) -> dict:
    return {row["id"]: row for row in _array(rows) if isinstance(row, Mapping) and isinstance(row.get("id"), str)}


def _widget_tabs(item: Mapping) -> list:
    return _array(_mapping(item.get("data")).get("tabs"))


def _axis_only(hint: str) -> bool:
    # Count distinct axes. A second reference to the same scale can explain its units.
    def mentions(letter: str, stem: str) -> bool:
        return bool(re.search(
            rf"\b(?:ос[ьи]|по)\s*[{letter}]\b"
            rf"|\b(?:по|на)\s+{stem}(?:и|ьной\s+оси)\b"
            rf"|(?:^|[.,;\n])\s*[{letter}]\s*[:—–-]",
            hint, re.IGNORECASE,
        ))

    if not (mentions("xх", "горизонтал") and mentions("yу", "вертикал")):
        return False
    return not re.search(
        r"\b(?:чем|если|ищите|сравните|выберите|проверьте|означает|указывает|обратите|показывают, где"
        r"|справа|слева|вверху|внизу|выше|ниже|сопоставьте|найдите)\b",
        hint, re.IGNORECASE,
    )


def _copy_key(text: str) -> str:
    return " ".join(text.split()).casefold().rstrip(".!?…").rstrip()


def _separator(text: Any, path: str, add) -> None:
    if has_copy_separator(text):
        add("widget_copy_separator", path, "Разделите фразы точкой или перенесите вторую фразу на новую строку.")


def _widget_copy(chart: Mapping, path: str, add, *, hint=None, prior=None) -> None:
    """Flag a few high-confidence copy issues, keeping user-provided labels intact."""
    title = chart.get("title")
    if isinstance(title, str) and re.search(r"\bна (?:конец|начало)\s*$", title, re.IGNORECASE):
        add("widget_title_incomplete", path + "/title", "Уточните период в заголовке, например на конец месяца.")
    if isinstance(hint, str):
        if isinstance(title, str) and _copy_key(hint) and _copy_key(title) == _copy_key(hint):
            add("widget_hint_repeats_title", path + "/hint",
                "Подсказка повторяет заголовок. Объясните расчет или подскажите, какие значения сравнить.")
        elif _axis_only(hint):
            add("widget_hint_axes_only", path + "/hint",
                "Объясните, как сравнить точки и какой вывод можно сделать. Подписи осей уже видны.")
    for key, text in (("title", title), ("hint", hint)):
        if text != _mapping(prior).get(key) or (key == "hint" and _mapping(prior).get("enableHint") is False):
            _separator(text, path + "/" + key, add)
        if isinstance(text, str) and re.search(r"[\u0401\u0451]", text):
            add("widget_copy_spelling", path + "/" + key, 'Пишите букву "е" без точек. Сохраните точные имена полей.')


def _missing_hint(path: str, add) -> None:
    add("widget_hint_missing", path + "/hint", "Добавьте пояснение расчета в подсказку виджета.")


def _analysis_warning(path: str, add) -> None:
    add(
        "insight_data_use",
        path,
        "Сохранение может запустить анализ связанных чартов. Проверьте разрешение на обработку данных и выбор модели.",
    )


def _chart_inputs(items):
    return {
        tab["id"]: (tab.get("chartId"), tab.get("params"))
        for item in items
        if isinstance(item, Mapping) and item.get("type") == "widget"
        for tab in _widget_tabs(item)
        if isinstance(tab, Mapping) and isinstance(tab.get("id"), str)
    }


def _native_widgets(data: Mapping, previous: Mapping, add) -> None:
    # Resolve identity at all three levels. The same chart may be used twice with different explanations.
    for kind, section in (("dashboard", "tabs"), ("report", "slideGroups")):
        old_groups = _by_id(previous.get(section))
        for i, group in enumerate(_array(data.get(section))):
            if not isinstance(group, Mapping) or not isinstance(group.get("id"), str):
                continue
            old_items = _by_id(old_groups.get(group["id"], {}).get("items"))
            items = _array(group.get("items"))
            inputs = old_inputs = None
            for j, item in enumerate(items):
                if not isinstance(item, Mapping) or not isinstance(item.get("id"), str):
                    continue
                prior = old_items.get(item["id"], {})
                if item.get("type") in ("title", "text"):
                    text = _mapping(item.get("data")).get("text")
                    if text != _mapping(prior.get("data")).get("text"):
                        _separator(text, f"{kind}/data/{section}/{i}/items/{j}/data/text", add)
                if item.get("type") == "neuro_widget":
                    if inputs is None:
                        inputs, old_inputs = _chart_inputs(items), _chart_inputs(old_items.values())
                    content, old = _mapping(item.get("data")), _mapping(prior.get("data"))
                    refs = content.get("widgetTabIds", [content.get("widgetTabId")])
                    if any(content.get(f) != old.get(f) for f in ("widgetTabIds", "widgetTabId", "prompt")) or any(
                        inputs.get(k) != old_inputs.get(k) for k in _array(refs) if isinstance(k, str)
                    ):
                        _analysis_warning(f"{kind}/data/{section}/{i}/items/{j}/data", add)
                if item.get("type") != "widget":
                    continue
                old_tabs = _by_id(_widget_tabs(prior))
                for k, chart in enumerate(_widget_tabs(item)):
                    if not isinstance(chart, Mapping) or not isinstance(chart.get("id"), str):
                        continue
                    original = old_tabs.get(chart["id"])
                    if original is not None and all(
                        chart.get(key) == original.get(key) for key in ("chartId", "title", "hint", "enableHint")
                    ):
                        continue
                    hint = chart.get("hint")
                    _widget_copy(chart, f"{kind}/data/{section}/{i}/items/{j}/data/tabs/{k}", add,
                                 hint=hint if chart.get("enableHint") is not False else None, prior=original)
                    if not isinstance(hint, str) or not hint.strip() or chart.get("enableHint") is False:
                        _missing_hint(f"{kind}/data/{section}/{i}/items/{j}/data/tabs/{k}", add)


def _draft_widgets(spec: Mapping, registry, add) -> None:
    from datalens_dev_mcp.authoring.typed_graph import (
        chart_presentation, control_options, selector_buttons, selector_layout,
    )

    selector_policy = None

    for i, tab in enumerate(_array(spec.get("tabs"))):
        for j, item in enumerate(_array(_mapping(tab).get("items"))):
            if not isinstance(item, Mapping):
                continue
            path = f"dashboard/tabs/{i}/items/{j}"
            if item.get("kind") in ("title", "text"):
                field = item["kind"]
                _separator(item.get(field), f"{path}/{field}", add)
            elif item.get("kind") == "neuro_widget":
                _analysis_warning(path + "/sources", add)
            elif item.get("kind") == "selector_group":
                members = _array(item.get("members"))
                for index, member in enumerate(members):
                    if (
                        registry
                        and _mapping(member).get("element") == "switch"
                        and not control_options(registry, "switch")
                        and control_options(registry, "checkbox")
                    ):
                        add(
                            "native_feature_unavailable",
                            f"{path}/members/{index}/element",
                            "В этой редакции вместо переключателя используется флажок с теми же значениями.",
                        )
                try:
                    position = item.get("at")
                    if not isinstance(position, (list, tuple)) or len(position) < 3:
                        continue
                    if selector_policy is None:
                        selector_policy = chart_presentation(spec, {})["selector"]
                    ordered, widths, limits, _ = selector_layout(
                        members, position[2], **selector_buttons(item, selector_policy))
                except (TypeError, ValueError, OverflowError, OSError):
                    # The typed compiler reports malformed widths, rows and member identifiers separately.
                    continue
                totals: dict[int, float] = {}
                for member in ordered:
                    row = member.get("row", 1)
                    totals[row] = totals.get(row, 0) + float(widths[member["item_id"]])
                for row, width in totals.items():
                    if width > limits[row] + 1e-9:
                        add(
                            "selector_row_overflow",
                            f"{path}/members/row/{row}",
                            f"В строке {row} задано {width:g}%. Для полей доступно до {limits[row]}%. "
                            "Сократите ширину полей или вынесите часть в отдельную строку.",
                        )
            elif item.get("kind") == "chart":
                try:
                    policy = chart_presentation(spec, item)["hint"]
                except (ValueError, TypeError, OSError):
                    continue
                _widget_copy(item, path, add, hint=item.get("hint", policy.get("text")))
                if policy.get("enabled") and policy.get("owner") == "widget":
                    hint = item.get("hint", policy.get("text"))
                    if not isinstance(hint, str) or not hint.strip():
                        _missing_hint(path, add)
            elif item.get("kind") == "chart_group":
                for k, chart in enumerate(_array(item.get("charts"))):
                    hint = _mapping(chart).get("hint")
                    _widget_copy(_mapping(chart), f"{path}/charts/{k}", add, hint=hint)
                    if not isinstance(hint, str) or not hint.strip():
                        _missing_hint(f"{path}/charts/{k}", add)
