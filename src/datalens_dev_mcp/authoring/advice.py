"""Local, non-blocking advice about the changed surface, separate from validation."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from datalens_dev_mcp.editor.analysis import source_advice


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
        if title.get("visible") and title.get("owner") == "body" and _mapping(placement.get("title")).get("owner") == "widget":
            add("duplicate_title", "placement/title", "Заголовок уже показан внутри чарта.")
        hint = _mapping(contract.get("hint"))
        if (hint.get("enabled") and not hint.get("text") and draft.get("recipe_id") not in {"selector"}
                and not _mapping(placement.get("hint")).get("text")):
            add("widget_hint_missing", "placement/hint", "Укажите методику расчёта в подсказке виджета.")
        bindings = _mapping(draft.get("bindings"))
        metric = _mapping(bindings.get("metric"))
        if metric.get("aggregation") in ("ratio", "share") and not metric.get("denominator"):
            add("metric_denominator_missing", "bindings/metric", "Для расчётной доли укажите знаменатель.")
        comparison = _mapping(bindings.get("comparison"))
        if comparison and _mapping(contract.get("comparison")).get("enabled") is not False:
            if not any(comparison.get(k) for k in ("label", "method", "period", "field_guid")):
                add("comparison_context_missing", "bindings/comparison", "Укажите, с каким периодом сравнивается показатель.")
            if not metric.get("direction") and not comparison.get("direction"):
                add("metric_direction_unknown", "bindings/metric", "Уточните, означает ли рост показателя улучшение.")
        if draft.get("recipe_id") in {"kpi_sparkline", "period_series", "heatmap", "time_comparison", "categorical_bar"}:
            add("visual_review_required", "visual_contract/labels", "Проверьте подписи в реальных размерах виджета.")
    wizard = _mapping(draft.get("wizard"))
    roles = _mapping(wizard.get("roles"))
    if wizard.get("legend") == "show" and not roles.get("colors") and len(_array(roles.get("y"))) == 1:
        add("legend_redundant", "wizard/legend", "Легенда повторяет единственную серию.")
    spec = _mapping(draft.get("dashboard") or draft.get("dashboard_patch") or draft)
    native = _mapping(_mapping(spec.get("entry") or spec).get("data") or spec)
    for i, tab in enumerate(_array(native.get("tabs"))):
        for j, item in enumerate(_array(_mapping(tab).get("items"))):
            if not isinstance(item, Mapping):
                continue
            path = f"dashboard/tabs/{i}/items/{j}"
            if item.get("kind") == "selector_group":
                totals = {}
                for index, member in enumerate(_array(item.get("members"))):
                    if registry and _mapping(member).get("element") == "switch":
                        from datalens_dev_mcp.authoring.typed_graph import control_options

                        if not control_options(registry, "switch") and control_options(registry, "checkbox"):
                            add("native_feature_unavailable", f"{path}/members/{index}/element",
                                "В этой редакции вместо переключателя используется флажок с теми же значениями.")
                    if isinstance(member, Mapping) and type(member.get("width_percent")) in {int, float}:
                        row = member.get("row", 1)
                        if type(row) is int:
                            totals[row] = totals.get(row, 0) + member["width_percent"]
                for row, width in totals.items():
                    if width > 94:
                        add("selector_row_overflow", f"{path}/members/row/{row}",
                            f"В строке {row} задано {width:g}%. Рекомендуемый максимум 94%.")
            charts = ([(item, path)] if item.get("kind") == "chart" else
                      [(chart, f"{path}/charts/{k}") for k, chart in enumerate(_array(item.get("charts")))])
            if item.get("type") == "widget":
                charts = [(chart, f"{path}/data/tabs/{k}") for k, chart in enumerate(
                    _array(_mapping(item.get("data")).get("tabs")))]
            for chart, location in charts:
                if not isinstance(chart, Mapping):
                    continue
                hint = chart.get("hint") or chart.get("description")
                if isinstance(hint, Mapping):
                    hint = hint.get("text")
                if not isinstance(hint, str) or not hint.strip():
                    add("widget_hint_missing", location + "/hint", "Добавьте пояснение расчёта в подсказку виджета.")
    return unique(result)
