"""Non-blocking checks for the colors, scales and labels that a chart actually binds."""

from __future__ import annotations

import re

from datalens_dev_mcp.authoring.colors import (
    LARGE_TEXT_MIN_CONTRAST,
    TEXT_MIN_CONTRAST,
    bar_text_contrast,
    contrast_label,
    indicator_contrast_ratios,
    mark_warning,
    nearby,
)
from datalens_dev_mcp.authoring.models import list_or_empty as _array
from datalens_dev_mcp.authoring.models import mapping_or_empty as _mapping
from datalens_dev_mcp.authoring.series import SERIES_CHARTS, measure_axis

# One short, observable check per family. Compiling an artifact never establishes these results.
_RENDER_CHECKS = {
    "tab_navigation": "Сверьте все ссылки со вкладками. Проверьте переход по краю карточки, центрирование "
                      "заголовков и переносы на узком экране.",
    "diverging_bars": "Перейдите в конец списка и вернитесь в начало. Сверьте первую строку, границы страницы, "
                      "направление полос и подсказку. Выберите и верните ряд.",
    "geo_bubbles": "Сверьте широту и долготу точек со справочником. Проверьте размер, цвет на границах "
                   "интервалов, подписи и подсказки у края после изменения ширины.",
    "period_series": "Сузьте и снова расширьте тот же виджет. Сравните ширину страницы, виджета и SVG. "
                     "Сверьте шкалу и подсказки. Короткие числа ставьте над своими столбцами без повторения масштаба. "
                     "Выберите ряд в легенде, измените размер и верните все ряды. Постоянную цель подпишите один раз.",
    "category_chart": "Проверьте длинные названия и крайние значения при сужении. В группах выберите ряд и верните все. "
                      "Подпишите долю над концом полосы. Сверьте число и исходный итог до выбора и после него. "
                      "Если есть страницы, перейдите в конец и обратно. Сверьте первую группу и прокрутку.",
    "part_to_whole": "Сверьте долю с числом и итогом. У секторов проверьте выбор и снятие выделения через легенду. "
                     "На карте блоков переключитесь в список и обратно, проверьте малые и нулевые группы.",
    "distribution": "Измените размер и проверьте крайние точки и подписи осей. При выборе ряда сохраняйте "
                    "масштаб обеих осей и площади кругов.",
    "comparison_matrix": "После размещения заголовков посчитайте целые строки. Если их мало для сравнения, "
                         "увеличьте высоту. Проверьте закрепление подписей и последнюю ячейку с прокруткой.",
    "heatmap": "Наведите на число и фон ячейки. Сверьте категорию, период, показатель и единицу для нуля и пропуска.",
    "sankey": "На узком экране проследите поток от первого узла до последнего и сверьте суммы на развилке.",
    "kpi_sparkline": "На самой узкой карточке проверьте заголовок, периоды, знак изменения и края тренда. "
                     "Сравните размер цифр у соседних карточек.",
    "selector": "Проверьте длинное значение, выбор и сброс во всех связанных виджетах.",
    "selector_group": "После сужения группы проверьте последнюю кнопку, выбор, применение, сброс и все связанные виджеты.",
    "source_status": "Измените ширину и проверьте полные даты, часовые пояса и состояние без данных.",
}
_TABLE_CHECK = ("Проверьте один видимый заголовок и посчитайте целые строки под шапкой. "
                "Сверьте итог и выгрузку. После сортировки перейдите на последнюю страницу и вернитесь на первую. "
                "Проверьте ключ первой строки, счетчик и прокрутку.")


def render_check(recipe):
    if recipe == "interactive_table":
        return _TABLE_CHECK + (" Раскройте строку. Проверьте зазор между подписью и числом, знак и цвет "
                               "с учетом направления показателя. Сверните строку и сбросьте сортировку.")
    if recipe in ("editor_table", "native_detail_table", "cross_tab_totals", "weekly_totals_table"):
        return _TABLE_CHECK
    if recipe in ("time_comparison", "categorical_bar"):
        return "Проверьте начало и конец оси, крайние подписи, легенду и подсказки на узком и широком виджете."
    return _RENDER_CHECKS.get(recipe) if isinstance(recipe, str) else None


def _effective_wizard(wizard):
    from datalens_dev_mcp.wizard.authoring import resolve_wizard_presentation

    try:
        return resolve_wizard_presentation(wizard)[0]
    except (OSError, TypeError, ValueError, AttributeError, KeyError):
        return {}  # The typed validator owns invalid specifications and profiles.


def _hex_color(value):
    if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{3}", value):
        return "#" + "".join(c * 2 for c in value[1:])
    if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        return value
    return None


def _marks(entries, add):
    """Only inspect active bindings. A palette name or a field ID is not a visible RGB value."""
    seen = []
    low = 0
    first_extra = ""
    checks = set()
    for path, value in entries:
        color = _hex_color(value)
        if not color:
            continue
        if color not in checks and (message := mark_warning(color)):
            low += 1
            if low <= 8:
                add("mark_contrast_low", path, message)
            elif not first_extra:
                first_extra = path
        checks.add(color)
        # Compare the main series only. A dense domain needs grouping, not a list of all pairs.
        if len(seen) < 8:
            neighbor = next((c for c in seen if nearby(c, color)), None)
            if neighbor:
                add("color_roles_similar", path,
                    f"Цвета {neighbor} и {color} трудно различить. Для факта и цели выберите разные оттенки. "
                    "Для линий добавьте пунктир, для столбцов оставьте подписи.")
            seen.append(color)
    if first_extra:
        add("mark_contrast_low", first_extra,
            f"Еще у {low - 8} цветов контраст со светлым или темным фоном ниже 3:1. "
            "Проверьте всю палитру и подпишите ключевые категории.")


def _axis_advice(entries, add):
    """A shared numeric scale requires compatible units and percent encodings."""
    by_axis = {}
    for path, axis, fmt, unit in entries:
        suffix = unit.strip() if isinstance(unit, str) else ""
        if fmt in ("percent", "fraction"):
            suffix = "%"
        if not suffix or suffix in ("from_field", "count"):
            continue
        scale = "fraction" if fmt == "fraction" else "percent" if suffix == "%" else suffix
        known = by_axis.setdefault(axis, set())
        if scale not in known and known:
            if {"fraction", "percent"}.issubset(known | {scale}):
                add("percent_scale_mixed", path,
                    "На одной оси доли и готовые проценты. Приведите значения к одной шкале. "
                    "Для 0,25 нужен пересчет в 25%, для 25 достаточно знака %. Сверьте исходное значение и подпись.")
            else:
                add("axis_units_mixed", path,
                    "Ряды на одной оси используют разные единицы. Сверьте шкалу, легенду и подсказку. "
                    "Если один ряд скрывает динамику другого, разделите графики или явно подпишите две оси.")
        known.add(scale)


def _wizard_axes(wizard, roles, add):
    visual = wizard.get("visualization")
    if not isinstance(visual, str) or visual not in SERIES_CHARTS | {"combined_chart"}:
        return
    formats = _mapping(wizard.get("formats"))
    slots = []
    for axis in (measure_axis(visual), "y2"):
        ids = list(_array(roles.get(axis)))
        ids.extend(_mapping(layer).get(axis) for layer in _array(wizard.get("layers")))
        for guid in ids:
            if not isinstance(guid, str):
                continue
            spec = _mapping(formats.get(guid))
            # Wizard percent formatting multiplies fractions by 100. Postfix only adds text.
            fmt = "fraction" if spec.get("format") == "percent" else "number"
            unit = spec.get("postfix") or spec.get("prefix")
            slots.append((f"wizard/formats/{guid}", axis, fmt, unit))
    _axis_advice(slots, add)


def _percent_advice(wizard, add):
    formulas = {f["guid"]: f["formula"] for f in _array(wizard.get("local_fields"))
                if isinstance(f, dict) and isinstance(f.get("guid"), str) and isinstance(f.get("formula"), str)}
    for guid, settings in _mapping(wizard.get("formats")).items():
        if _mapping(settings).get("format") != "percent":
            continue
        if ("%" in str(settings.get("postfix", ""))
                or re.search(r"\*\s*100(?:\.0+)?\s*\)*\s*$", formulas.get(guid, ""))):
            add("percent_scale_review", f"wizard/formats/{guid}",
                "Формат percent уже умножает значение на 100 и добавляет знак %. "
                "Проверьте подпись на известном примере. Для доли 0,25 оставьте percent, "
                "для готового значения 25 используйте числовой формат с постфиксом %.")


def editor_display(recipe, bindings, contract, add):
    if recipe == "kpi_sparkline":
        kpi = _mapping(contract.get("kpi"))
        if kpi.get("sparkline"):
            _marks([("visual_contract/kpi/accent", kpi.get("accent"))], add)
        return
    plan = _mapping(contract.get("color_plan"))
    dimension = plan.get("series_dimension")
    split = isinstance(dimension, str) and bool(dimension)
    known = (_mapping(_mapping(plan.get("dimensions")).get(dimension)) if split
             else _mapping(plan.get("measures")))
    path = "visual_contract/color_plan/" + (f"dimensions/{dimension}" if split else "measures")
    data = _mapping(bindings.get("prepared_data"))
    marks = {}
    if recipe == "period_series":
        slots = []
        # Named templates read semantic fields and intentionally omit source styling.
        template = bindings.get("template")
        for index, raw in enumerate(_array(data.get("series"))):
            item = _mapping(raw)
            ref = f"bindings/prepared_data/series/{index}"
            key = item.get("name") if split else item.get("guid") or item.get("name")
            if not template and _hex_color(item.get("color")):
                marks[f"{ref}/color"] = item["color"]
            elif isinstance(key, str) and key in known:
                marks[f"{path}/{key}"] = known[key]
            if (not template and item.get("type") == "line" and item.get("comparisonValues")
                    and item.get("showComparisonLine") is not False and item.get("comparisonEnabled") is not False
                    and _mapping(contract.get("comparison")).get("enabled") is not False):
                marks[f"{ref}/comparisonColor"] = item.get("comparisonColor")
            axis = "right" if not template and item.get("axis") == "right" else "left"
            slots.append((ref, axis, item.get("format") or data.get("primaryFormat"), item.get("unit")))
        _axis_advice(slots, add)
    elif recipe in ("category_chart", "part_to_whole", "distribution", "sankey") and known:
        view = bindings.get("view")
        if recipe == "distribution" or (recipe == "category_chart" and view not in (
                "grouped_bar", "stacked_100", "normalized_column")):
            guid = _mapping(bindings.get("metric")).get("field_guid")
            if not split and isinstance(guid, str) and guid in known:
                marks[f"{path}/{guid}"] = known[guid]
        for raw in _array(data.get("rows")):
            row = _mapping(raw)
            keys = (row.get("source"), row.get("target")) if recipe == "sankey" else (row.get("series"),)
            if recipe == "part_to_whole":
                keys = (row.get("label"),)
            for key in keys:
                if isinstance(key, str) and key in known:
                    marks[f"{path}/{key}"] = known[key]
    _marks(marks.items(), add)


def _table_bars(wizard, add):
    for guid, column in _mapping(wizard.get("column_styles")).items():
        bars = _mapping(_mapping(column).get("bars"))
        for key in ("color", "positive", "negative"):
            color = _hex_color(bars.get(key))
            if not color:
                continue
            path = f"wizard/column_styles/{guid}/bars/{key}"
            if bars.get("show_labels") is False:
                if message := mark_warning(color):
                    add("mark_contrast_low", path, message)
                continue
            light, dark = bar_text_contrast(color)
            mark_light, mark_dark = indicator_contrast_ratios(color)
            if min(light, dark) < TEXT_MIN_CONTRAST or min(mark_light, mark_dark) < LARGE_TEXT_MIN_CONTRAST:
                add("table_bar_contrast_low", path,
                    f"Контраст полосы на эталонных фонах составляет {contrast_label(mark_light)} на светлом "
                    f"и {contrast_label(mark_dark)} на темном. Для значимой полосы нужно 3:1. "
                    f"Если полоса {color} проходит под числом, при непрозрачности текста 85% расчетный контраст "
                    f"составляет {contrast_label(light, TEXT_MIN_CONTRAST)} в светлой теме "
                    f"и {contrast_label(dark, TEXT_MIN_CONTRAST)} в темной. Для обычного текста нужно 4,5:1. "
                    "Оставьте число без полосы или вынесите полосу в отдельный столбец с show_labels=false. "
                    "Проверьте максимальное значение и короткую полосу в обеих темах.")


def _indicator_advice(wizard, add):
    style = _mapping(wizard.get("indicator_style"))
    path = "wizard/indicator_style/color"
    if "color" not in style:
        # Use the same measure binding and inherited plan as the prepared request.
        style = _mapping(_effective_wizard(wizard).get("indicator_style"))
        path = "wizard/presentation/color_plan/measures"
    if message := mark_warning(style.get("color"), indicator=True):
        add("indicator_contrast_low", path, message)
    key = "metricComparison" if "metricComparison" in wizard else "metric_comparison"
    settings = _mapping(_mapping(wizard.get(key)).get("settings"))
    for side in ("positiveColor", "negativeColor"):
        assignment = _mapping(settings.get(side))
        color = _hex_color(assignment.get("color"))
        if color and assignment.get("type") == "custom":
            light, dark = indicator_contrast_ratios(color)
            add("comparison_contrast_review", f"wizard/{key}/settings/{side}/color",
                f"Для цвета сравнения {color} на эталонном светлом фоне контраст "
                f"{contrast_label(light, TEXT_MIN_CONTRAST)}, на темном {contrast_label(dark, TEXT_MIN_CONTRAST)}. "
                "Проверьте мелкую подпись на ее фактической подложке при росте и снижении. "
                "Для обычного текста нужно 4,5:1. По возможности используйте цвет текста темы.")


def wizard_display(wizard, roles, add):
    visual = wizard.get("visualization")
    style = _mapping(wizard.get("presentation"))
    _percent_advice(wizard, add)
    if visual == "combined_chart" and len(_array(wizard.get("layers"))) > 5:
        add("combined_layers_review", "wizard/layers",
            "DataLens поддерживает до пяти слоев комбинированного графика. "
            "Каждый слой запрашивает данные отдельно. Сократите число слоев или разделите график.")
    if visual == "indicator":
        _indicator_advice(wizard, add)
        return
    if visual == "flat_table":
        _table_bars(wizard, add)
    _wizard_axes(wizard, roles, add)
    effective = None
    if visual and visual not in ("flat_table", "pivot_table"):
        effective = (wizard if "measure_colors" in wizard or "dimension_colors" in wizard
                     else _effective_wizard(wizard))
        if "expected_sources" in wizard and "measure_colors" not in wizard and effective.get("measure_colors"):
            add("copy_palette_unverified", "wizard/measure_colors",
                "Цвета рядов подобраны автоматически. Для точной копии сверьте colors.settings.mountedColors "
                "исходного чарта с названиями рядов и явно закрепите цвета по GUID в measure_colors.")
        for setting in ("measure_colors", "dimension_colors"):
            colors = _mapping(effective.get(setting))
            if colors:
                path = f"wizard/{setting}"
                if setting not in wizard:
                    path = "wizard/presentation/color_plan/measures"
                    if setting == "dimension_colors" and _array(roles.get("colors")):
                        path = f"wizard/presentation/color_plan/dimensions/{roles['colors'][0]}"
                _marks(((f"{path}/{key}", value) for key, value in colors.items()), add)
    normalized = visual in ("bar_100p", "column_100p", "area_100p")
    lines = visual == "line" and len(_array(roles.get("y"))) + len(_array(roles.get("y2"))) > 1
    if not (normalized or lines):
        return
    labels = _mapping(style.get("labels")).get("visible")
    if labels is None:
        resolved = effective if effective is not wizard and effective is not None else _effective_wizard(wizard)
        labels = _mapping(resolved.get("roles")).get("labels")
    if not labels:
        return
    if normalized:
        add("normalized_labels_review", "wizard/roles/labels",
            "Подписи могут показывать суммы на процентной шкале. Сверьте одну долю и ее знаменатель. "
            "Если значения мешают чтению, задайте presentation.labels.visible=false.")
    if lines:
        add("line_labels_review", "wizard/roles/labels",
            "Проверьте подписи в местах пересечения линий. Если они перекрываются, "
            "оставьте значения в подсказке и задайте presentation.labels.visible=false.")
