"""Local, non-blocking advice about the changed surface, separate from validation."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping
from typing import Any

from datalens_dev_mcp.authoring.models import list_or_empty as _array
from datalens_dev_mcp.authoring.models import mapping_or_empty as _mapping
from datalens_dev_mcp.authoring.series import series_legend
from datalens_dev_mcp.authoring.visual_advice import editor_display, render_check, wizard_display
from datalens_dev_mcp.editor.analysis import has_copy_separator, source_advice


def unique(rows: list[dict]) -> list[dict]:
    return list({(item["code"], item["path"], item["message"]): item for item in rows}.values())


def _ambiguous_months(bindings: Mapping) -> bool:
    """Dates alone cannot distinguish month totals from sparse observations."""
    date = _mapping(bindings.get("date"))
    data = _mapping(bindings.get("prepared_data"))
    if (date.get("source_grain") or date.get("mode") == "ordinal" or data.get("currentRanges")
            or not (date.get("step_parameter") or date.get("granularity") == "auto")):
        return False
    labels = _array(data.get("categories")) or [_mapping(r).get("date") for r in _array(data.get("rows"))]
    return (len(labels) > 1 and all(isinstance(s, str) and re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])-01", s)
                                    for s in labels) and len(set(labels)) > 1)


def _formula_advice(draft, add, enterprise):
    from datalens_dev_mcp.dataset.contracts import formula_references, url_target_status
    from datalens_dev_mcp.dataset.system_parameters import CLOUD_CONTEXT, template_keys

    def check(names, path):
        references = sorted(CLOUD_CONTEXT.intersection(names))
        if references:
            add("system_parameter_unverified", path,
                "Проверьте поддержку в текущей версии Enterprise и результат под нужной ролью. "
                "Сверьте " + ", ".join(references) + " с документацией Cloud. Значение задает сервер.")

    prefix = "dataset/" if "dataset" in draft else "snapshot/dataset/"
    dataset = _mapping(draft.get("dataset") or _mapping(draft.get("snapshot")).get("dataset"))
    if enterprise:
        sources = [(f"sources/{i}", s) for i, s in enumerate(_array(dataset.get("sources")))]
        sources.append(("source", dataset.get("source")))
        for path, source in sources:
            for key, value in _mapping(_mapping(source).get("parameters")).items():
                check(template_keys(value), f"{prefix}{path}/parameters/{key}")
    for path, rows in (("wizard/local_fields", _mapping(draft.get("wizard")).get("local_fields")),
                       (prefix + "fields", dataset.get("fields")), (prefix + "result_schema", dataset.get("result_schema"))):
        for index, row in enumerate(_array(rows)):
            text = _mapping(row).get("formula")
            if not isinstance(text, str):
                continue
            location = f"{path}/{index}/formula"
            if enterprise and "_sys." in text:
                check(formula_references(text), location)
            target = url_target_status(text)
            if target == "invalid_literal":
                add("url_target_literal", location,
                    "В Cloud третий аргумент URL принимает строки '_blank', '_self' и '_auto'. "
                    "Можно также указать NEW_TAB, THIS_TAB или AUTO_TAB без кавычек.")
            elif enterprise and target:
                add("url_target_unverified", location,
                    "Проверьте поддержку третьего аргумента URL в этой версии Enterprise. "
                    "Откройте ссылку в нужном режиме просмотра и проверьте выбор вкладки.")


def _window_date_advice(draft, wizard, add):
    from datalens_dev_mcp.dataset.contracts import field_dependencies, lag_date_condition

    key = "dataset_fields" if draft.get("dataset_fields") else "bindings/dataset_fields"
    fields = _array(draft.get("dataset_fields") or _mapping(draft.get("bindings")).get("dataset_fields"))
    local = _array(wizard.get("local_fields"))
    # Skip the dependency walk on the common path without a candidate measure.
    measures = [(f, f"{path}/{i}/formula") for path, rows in ((key, fields), ("wizard/local_fields", local))
                for i, f in enumerate(rows) if isinstance(f, Mapping) and f.get("type") == "MEASURE"
                and isinstance(f.get("formula"), str) and "DATETRUNC" in f["formula"].upper()]
    if not measures:
        return
    entries = [f for f in (*fields, *local) if isinstance(f, Mapping) and isinstance(f.get("guid"), str)]
    by_guid = {f["guid"]: f for f in entries}
    titles = Counter(str(f.get("title") or f.get("name") or "") for f in entries)
    parameters = {f["title"] for f in fields if isinstance(f, Mapping) and f.get("calc_mode") == "parameter"
                  and isinstance(f.get("title"), str) and f["title"] and titles[f["title"]] == 1
                  and (f.get("cast") or f.get("data_type")) in (None, "date")}
    if not parameters or len(by_guid) != len(entries):
        return
    roots = {g for values in _mapping(wizard.get("roles")).values() for g in _array(values) if isinstance(g, str)}
    roots.update(row["field_guid"] for k in ("sort", "filters") for row in _array(wizard.get(k))
                 if isinstance(row, Mapping) and isinstance(row.get("field_guid"), str))
    used, _ = field_dependencies(by_guid, roots)
    for field, path in measures:
        if (isinstance(field.get("guid"), str) and field["guid"] in used
                and lag_date_condition(field["formula"], parameters)):
            add("window_date_parameter_unverified", path,
                "В условии меры с LAG функция DATETRUNC получает параметр напрямую. "
                "При оконном расчете тип даты может оказаться неоднозначным. "
                "Проверьте исполнение чарта для обеих веток и тип параметра на этом этапе.")


def _flat_table_filters(wizard, fields, totals, issue, effective_table, add):
    filters = _array(wizard.get("filters"))
    table = _mapping(wizard.get("table"))
    check_pages = (not issue and totals and table.get("totals") is True
                   and effective_table.get("pagination", True) is True)
    rows = [f for f in (*_array(fields), *_array(wizard.get("local_fields")))
            if isinstance(f, Mapping) and isinstance(f.get("guid"), str)]
    lookup = {f["guid"]: f for f in rows}
    if len(lookup) != len(rows):
        return  # Ambiguous field identities belong to the typed validator.
    for index, item in enumerate(filters):
        condition = _mapping(item)
        guid = condition.get("field_guid")
        field = lookup.get(guid) if isinstance(guid, str) else None
        if not field:
            continue
        path = f"wizard/filters/{index}/field_guid"
        if totals and field.get("type") == "MEASURE":
            check_pages = False
            add("flat_table_totals_measure_filter", path,
                "В Enterprise 26.10 фильтр по мере может скрыть итог даже при включенном totals. "
                "Проверьте итог в полном ответе dl_chart_data и в таблице. При пагинации учтите границу страницы. "
                "Сверьте каждую меру на ее уровне детализации до и после фильтра. "
                "Не заменяйте фильтр без проверки равенства результатов.")
        elif (condition.get("operation") == "ISNOTNULL" and field.get("type") == "DIMENSION"
              and (field.get("formula") or field.get("guid_formula") or field.get("calc_mode") == "formula")):
            add("flat_table_calculated_null_filter", path,
                "ISNOTNULL по вычисляемому измерению может оставить пустую группу. "
                "Проверьте строки без разбивки и суммы из каждого источника. "
                "Подпись для NULL сохраняет строки, а исключение группы может изменить итог.")
    size = effective_table.get("page_size", 100)
    if check_pages and type(size) is int and size > 0:
        counts = ", ".join(str(n) for n in sorted({size - 1, size, size + 1, size * 2}))
        add("flat_table_totals_pagination", "wizard/table/totals",
            "В Enterprise 26.10 итог может исчезнуть, если последняя страница заполнена целиком. "
            f"На копии проверьте выборки разного размера ({counts} строк). Следующая страница может быть пустой. "
            "Сверьте итог по всей выборке. Если он обязателен, предложите отдельную сводку с теми же фильтрами.")


def advice(draft: Mapping, *, current: Mapping | None = None, prefix: str = "", registry: Any = None) -> list[dict]:
    from datalens_dev_mcp.editor.formatting import source_tabs

    result = []

    def add(code: str, path: str, message: str) -> None:
        result.append({"code": code, "path": prefix + path, "message": message})

    previous = source_tabs(current or {})
    for name, text in source_tabs(draft).items():
        if text and text != previous.get(name):
            result.extend(source_advice(text, f"{prefix}tabs/{name}"))
    snapshot = _mapping(draft.get("snapshot"))
    if "dataset" in draft or "dataset" in snapshot or "wizard" in draft:
        method = "createWizardChart" if "wizard" in draft else "validateDataset"
        enterprise = registry is not None and registry.catalog()["operations"].get(method, {}).get("installation") == "enterprise"
        _formula_advice(draft, add, enterprise)
    if "dataset" in draft or "dataset" in snapshot:
        from datalens_dev_mcp.dataset.contracts import dataset_sql_warnings

        nested = "dataset" not in draft
        dataset = _mapping((snapshot if nested else draft).get("dataset"))
        result.extend(dataset_sql_warnings(
            dataset, prefix=prefix + ("snapshot/dataset/" if nested else "dataset/"),
            previous=_mapping(_mapping(current).get("dataset")),
        ))
    ql = _mapping(draft.get("ql"))
    if ql.get("language") == "sql" and ql.get("query") != _mapping(_mapping(current).get("ql")).get("query"):
        from datalens_dev_mcp.api.sql_analysis import join_using_warnings

        result.extend(join_using_warnings(ql.get("query"), prefix + "ql/query"))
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
        suggested = placement.get("suggested_height")
        height = _mapping(contract.get("geometry")).get("height")
        if type(suggested) is int and type(height) is int and height < suggested:
            add("placement_height_review", "placement/suggested_height",
                f"Для нового виджета предусмотрите {suggested} строк сетки. "
                "В текущей высоте проверьте число целых строк и доступ к навигации.")
        hint = _mapping(contract.get("hint"))
        if (
            hint.get("enabled")
            and not hint.get("text")
            and draft.get("recipe_id") not in {"selector"}
            and not _mapping(placement.get("hint")).get("text")
        ):
            add("widget_hint_missing", "placement/hint", "Укажите методику расчета в подсказке виджета.")
        bindings = _mapping(draft.get("bindings"))
        if (draft.get("recipe_id") == "editor_table"
                and any("header_link" in _mapping(c) for c in _array(bindings.get("columns")))
                and registry is not None
                and registry.catalog()["operations"].get("createEditorChart", {}).get("installation") == "enterprise"):
            add("editor_header_link_unverified", "bindings/columns",
                "Проверьте поддержку markup в заголовке таблицы на этой версии Enterprise. "
                "Сверьте переход по заголовку и подпись столбца в выгрузке.")
        editor_display(draft.get("recipe_id"), bindings, contract, add)
        if (bindings.get("view") in ("grouped_bar", "stacked_100") and bindings.get("row_fields")
                and not bindings.get("sort") and not bindings.get("category_order")
                and _mapping(bindings.get("metric")).get("additive") is None):
            add("category_order_review", "bindings/metric/additive",
                "Группы упорядочены по названию. Для ранжирования по сумме проверьте, что значения "
                "по сегментам можно складывать, и укажите metric.additive=true.")
        if draft.get("recipe_id") == "period_series" and _ambiguous_months(bindings):
            add("source_grain_unconfirmed", "bindings/date/source_grain",
                "Все даты приходятся на первое число. Для месячных итогов задайте source_grain=month. "
                "Для отдельных наблюдений укажите day. Для неполных периодов передайте фактические границы.")
        if draft.get("recipe_id") == "distribution" and bindings.get("view") in ("scatter", "bubble"):
            fields = ["x_label", "y_label"] + (["size_label"] if bindings["view"] == "bubble" else [])
            missing = [field for field in fields if not str(bindings.get(field) or "").strip()]
            if missing:
                add("distribution_labels_missing", "bindings/" + missing[0],
                    "Подпишите оси и размер точки с единицами. Объясните, что означает положение точки и ее цвет.")
        metric = _mapping(bindings.get("metric"))
        if metric.get("aggregation") in ("ratio", "share") and not metric.get("denominator"):
            add("metric_denominator_missing", "bindings/metric", "Для расчетной доли укажите знаменатель.")
        comparison = _mapping(bindings.get("comparison"))
        if (draft.get("recipe_id") == "kpi_sparkline" and not bindings.get("calendar_window")
                and not bindings.get("periods")
                and _mapping(contract.get("comparison")).get("enabled") is not False
                and not _mapping(contract.get("comparison")).get("label")
                and not _mapping(bindings.get("prepared_data")).get("previous_period")):
            add("comparison_context_missing", "bindings/comparison",
                "Назовите базу сравнения в comparison.label или previous_period, например план за год. "
                "Сверьте период и единицы с основным числом.")
        elif comparison and _mapping(contract.get("comparison")).get("enabled") is not False:
            if not any(comparison.get(k) for k in ("label", "method", "period", "field_guid")):
                add(
                    "comparison_context_missing",
                    "bindings/comparison",
                    "Укажите, с каким периодом сравнивается показатель.",
                )
            if not metric.get("direction") and not comparison.get("direction"):
                add("metric_direction_unknown", "bindings/metric", "Уточните, означает ли рост показателя улучшение.")
        if check := render_check(draft.get("recipe_id")):
            add("visual_review_required", "visual_contract/labels", check)
    wizard = _mapping(draft.get("wizard"))
    roles = _mapping(wizard.get("roles"))
    wizard_display(wizard, roles, add)
    if wizard and registry is not None and registry.enterprise_wizard_v3_draft:
        _window_date_advice(draft, wizard, add)
    if (wizard.get("visualization") == "flat_table" and roles.get("columns")
            and registry is not None and registry.enterprise_wizard_26_10):
        from datalens_dev_mcp.wizard.authoring import flat_table_totals, resolve_wizard_presentation

        fields = draft.get("dataset_fields") or _mapping(draft.get("bindings")).get("dataset_fields") or []
        try:
            resolved, profile = resolve_wizard_presentation(wizard, registry=registry, dataset_fields=fields)
            totals, issue = flat_table_totals(wizard, fields, profile)
        except (TypeError, ValueError, KeyError, AttributeError):
            issue = None  # The typed Wizard validator reports invalid drafts.
        else:
            _flat_table_filters(wizard, fields, totals, issue, _mapping(resolved.get("table")), add)
        if issue:
            reason = ("Итог включен явно. В таблице только меры, итог может повторить строку и вызвать еще один запрос."
                      if issue == "flat_table_totals_redundant" else
                      "Проверьте типы колонок и полей сортировки по GUID в датасете и локальных полях чарта.")
            add(issue, "wizard/table/totals", reason +
                " Если есть только меры без группировки и итог не нужен, задайте wizard.table.totals=false."
                " После публикации сверьте chartSettings.totals и результат с параметрами виджета.")
    if wizard.get("legend") == "show" and series_legend(
        wizard.get("visualization"), roles, gradient="gradient" in wizard
    ) == "hide":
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


def _instructions_only(text: str) -> bool:
    # Match instructions and caveats only. A separate explanation of the metric is enough.
    parts = [part.strip() for part in re.split(r"[.!?\n]+", text.casefold()) if part.strip()]
    return bool(parts) and all(re.match(
        r"(?:сравните (?:ряды|значения|показатели) за (?:один|одинаковые|выбранные|тот же) период\w*"
        r"|(?:для выбранных дат )?крайние интервалы могут быть неполными"
        r"|наведите (?:курсор|указатель)|для просмотра (?:деталей|значений) наведите"
        r"|цвет соответствует шкале|пропуски отмечены знаком"
        r"|compare (?:series|values) for the same period|hover (?:over|to see))\b", part)
        and not re.search(r"\b(?:доля|делим|определяем|считаем|рассчитан\w*|calculated|divided)\b|[=/]", part)
        for part in parts)


def _widget_copy(chart: Mapping, path: str, add, *, hint=None, prior=None) -> None:
    """Flag a few high-confidence copy issues, keeping user-provided labels intact."""
    title = chart.get("title")
    if isinstance(title, str) and re.search(r"\bна (?:конец|начало)\s*$", title, re.IGNORECASE):
        add("widget_title_incomplete", path + "/title", "Уточните период в заголовке, например на конец месяца.")
    if isinstance(title, str) and re.fullmatch(
            r"(?i)\s*(?:к (?:прошлому|предыдущему) (?:году|месяцу|периоду)|year over year|vs\.? last year)\s*", title):
        add("widget_measure_missing", path + "/title",
            "Укажите сравниваемый показатель. При смене показателя обновляйте видимый заголовок.")
    if isinstance(hint, str):
        if isinstance(title, str) and _copy_key(hint) and _copy_key(title) == _copy_key(hint):
            add("widget_hint_repeats_title", path + "/hint",
                "Подсказка повторяет заголовок. Объясните расчет или подскажите, какие значения сравнить.")
        elif _axis_only(hint):
            add("widget_hint_axes_only", path + "/hint",
                "Объясните, как сравнить точки и какой вывод можно сделать. Подписи осей уже видны.")
        elif _instructions_only(hint):
            add("widget_hint_method_missing", path + "/hint",
                "Объясните смысл и расчет показателя. Сейчас подсказка описывает только действия или ограничения.")
    for key, text in (("title", title), ("hint", hint)):
        if text != _mapping(prior).get(key) or (key == "hint" and _mapping(prior).get("enableHint") is False):
            _separator(text, path + "/" + key, add)
        if isinstance(text, str) and re.search(r"[\u0401\u0451]", text):
            add("widget_copy_spelling", path + "/" + key, 'Пишите букву "е" без точек. Сохраните точные имена полей.')


def _missing_hint(path: str, add) -> None:
    add("widget_hint_missing", path + "/hint", "Добавьте пояснение расчета в подсказку виджета.")


_MEASURE_CHOICE = re.compile(
    r"\b(?:показател\w*|метрик\w*|сравнить по|на шкале|цвет ячеек|на графике|measure|metric|compare by)\b", re.IGNORECASE
)


def _selector_copy(member: Mapping, path: str, add, *, multiple_dates: bool, native=False) -> None:
    source = _mapping(member.get("source")) if native else member
    hint = source.get("hint") if source.get("showHint") is not False else None
    title = str(member.get("title") or "")
    if isinstance(hint, str) and hint.strip() and _copy_key(title) != _copy_key(hint):
        _separator(hint, path, add)
        return
    kind = source.get("elementType" if native else "element")
    values = _array(source.get("acceptableValues" if native else "options"))
    if kind == "date" and multiple_dates:
        message = "Уточните, к какой дате относится фильтр, как он связан с остальными датами и что даст сброс."
    elif len(values) > 1 and _MEASURE_CHOICE.search(title):
        message = "Объясните, какой показатель и какие виджеты изменит выбор. Укажите, что означает пустой выбор."
    elif len(values) > 1 and _copy_key(title) in {"base", "база", "вид", "второй уровень", "еще фильтры"}:
        message = "Уточните назначение фильтра, область действия и способ вернуться к исходному виду."
    else:
        return
    add("selector_hint_missing", path, message)


def _selector_title(field, position, chart, at, path, add) -> None:
    """Grid adjacency suggests a review. It cannot prove that a filter is wired to a chart."""
    if (not _MEASURE_CHOICE.search(str(field.get("title", ""))) or field.get("multiselect")
            or not isinstance(position, (tuple, list)) or len(position) not in (3, 4)
            or not all(type(v) is int for v in position)
            or len(at) != 4 or not all(type(v) is int for v in at)):
        return
    x, y, width = position[:3]
    left, top, w, _ = at
    if top != y + (position[3] if len(position) == 4 else 2) or left >= x + width or left + w <= x:
        return
    options = {_copy_key(str(v.get("title") if isinstance(v, Mapping) else v))
               for v in _array(field.get("options"))}
    title = _copy_key(str(chart.get("title") or ""))
    if len(options) < 2 or not title:
        return
    # The subject of “cost of quality” is cost. Matching the qualifier alone
    # would flag a generic quality overview. Drop the unit and keep short KPIs.
    def stems(label):
        # Use common case endings. A fixed character prefix also conflates
        # an object and its measured action, e.g. “заказ” and “заказано”.
        return tuple(re.sub(r"(?<=.{3})(?:ами|ями|ого|его|ой|ый|ая|ое|ам|ям|ах|ях|ов|ев|ей|[аеиыьуоя])$", "", word)
                     for word in re.findall(r"[^\W\d_]{3,}", label)
                     if word not in {"для", "или", "the", "and", "for", "per", "with"})

    terms = [stems(option.partition(",")[0]) for option in options]
    words = set(stems(title))
    matches = [item for item in terms if item and item[0] in words]
    single = len(matches) == 1
    if len(matches) > 1 and len({item[0] for item in matches}) == 1:
        # Two choices can share a head, such as cost of quality and cost of delivery.
        specific = words - set.intersection(*(set(item) for item in matches))
        single = sum(bool(specific.intersection(item)) for item in matches) == 1
    if title in options or single:
        add("selector_title_conflict", path,
            "Заголовок называет один из показателей. Если выбор меняет этот чарт, "
            "используйте общий заголовок и подпишите выбранный показатель с единицей измерения.")


def _apply_review(path: str, reset: bool, add) -> None:
    message = ('В режиме просмотра проверьте готовность группы. После быстрого выбора нажмите "Применить" '
               'один раз, как только кнопка станет доступна. Сверьте все связанные виджеты и повторите проверку '
               'по текущей ссылке в отдельном окне. При расхождении не повторяйте действие автоматически.')
    if reset:
        message += ' Для измененного выбора отдельно проверьте доступность и результат сброса.'
    add("selector_apply_unverified", path, message)


def _selector_inputs(members: Mapping) -> dict:
    """Compare controls by identity, ignoring layout, labels and hints."""
    presentation = {"hint", "showHint", "innerTitle", "showTitle", "titlePlacement"}
    return {
        key: (m.get("namespace"), m.get("sourceType"), m.get("defaults"),
              {k: v for k, v in _mapping(m.get("source")).items() if k not in presentation})
        for key, m in members.items()
    }


def _native_selectors(group: Mapping, prior: Mapping, positions: Mapping, path: str, add) -> None:
    def members(item):
        return _array(_mapping(item.get("data")).get("group"))

    sections = ("items", "globalItems")
    controls = [(key, index, item) for key in sections for index, item in enumerate(_array(group.get(key)))
                if _mapping(item).get("type") == "group_control"]
    if not controls:
        return
    dates = sum(_mapping(_mapping(m).get("source")).get("elementType") == "date"
                for _, _, item in controls for m in members(item))
    old = {key: _by_id(prior.get(key)) for key in sections}
    ignored = {(edge["from"], edge["to"]) for edge in _array(group.get("connections"))
               if _mapping(edge).get("kind") == "ignore" and isinstance(edge.get("from"), str)
               and isinstance(edge.get("to"), str)}
    for key, j, item in controls:
        prior_item = old[key].get(item.get("id"), {})
        previous = _by_id(members(prior_item))
        data, old_data = _mapping(item.get("data")), _mapping(prior_item.get("data"))
        if data.get("buttonApply") is True:
            buttons = ("buttonApply", "buttonReset", "updateControlsOnChange")
            if (any(data.get(k) != old_data.get(k) for k in buttons)
                    or _selector_inputs(_by_id(members(item))) != _selector_inputs(previous)):
                _apply_review(f"{path}/{key}/{j}/data/buttonApply", data.get("buttonReset") is True, add)
        for k, member in enumerate(members(item)):
            if not isinstance(member, Mapping):
                continue
            before = previous.get(member.get("id"), {})
            changed = any(member.get(field) != before.get(field) for field in ("source", "title", "sourceType"))
            if changed:
                _selector_copy(member, f"{path}/{key}/{j}/data/group/{k}/source/hint", add,
                               multiple_dates=dates > 1, native=True)
            if key != "items" or not positions or not _MEASURE_CHOICE.search(str(member.get("title", ""))):
                continue
            source = _mapping(member.get("source"))
            field = {"title": member.get("title"), "multiselect": source.get("multiselectable"),
                     "options": source.get("acceptableValues")}
            for idx, widget in enumerate(_array(group.get("items"))):
                if _mapping(widget).get("type") != "widget" or _mapping(widget.get("data")).get("hideTitle"):
                    continue
                tabs = _widget_tabs(widget)
                if len(tabs) != 1 or not isinstance(tabs[0], Mapping):
                    continue
                if (tabs[0].get("id"), member.get("id")) in ignored:
                    continue
                old_tabs = _widget_tabs(old[key].get(widget.get("id"), {}))
                if (not changed and old_tabs == tabs and group.get("layout") == prior.get("layout")
                        and group.get("connections") == prior.get("connections")):
                    continue
                _selector_title(field, positions.get(item.get("id")), tabs[0], positions.get(widget.get("id"), ()),
                                f"{path}/items/{idx}/data/tabs/0/title", add)


def _tab_layout(items: list, path: str, layouts: dict, add, *, positions: Mapping | None = None) -> None:
    """Flag concrete review candidates without changing the requested grid or filters."""
    charts, fields, seen = [], [], {}
    for j, item in enumerate(items):
        item = _mapping(item)
        if positions is not None:
            if item.get("type") == "group_control":
                fields.extend((_mapping(m), None) for m in _array(_mapping(item.get("data")).get("group")))
            tabs = _widget_tabs(item)
            if item.get("type") != "widget" or len(tabs) != 1 or not isinstance(tabs[0], Mapping):
                continue
            item = {"kind": "chart", "chart_id": tabs[0].get("chartId"), "params": tabs[0].get("params"),
                    "at": positions.get(item.get("id"))}
        if item.get("kind") == "selector_group":
            fields.extend((_mapping(m), item.get("at")) for m in _array(item.get("members")))
        if item.get("kind") != "chart":
            continue
        chart_id = item.get("chart_id")
        if isinstance(chart_id, str) and chart_id:
            params = item.get("params") or {}
            if params in seen.setdefault(chart_id, []):
                field = "data/tabs/0/chartId" if positions is not None else "chart_id"
                add("duplicate_chart_view", f"{path}/items/{j}/{field}",
                    "Чарт с теми же параметрами уже есть на вкладке. Проверьте различия в фильтрах и назначении.")
            seen[chart_id].append(params)
        at = item.get("at")
        if isinstance(at, (list, tuple)) and len(at) == 4 and all(type(x) is int for x in at):
            charts.append((tuple(at), j, item))
    # Matching KPI rows alone are normal. Compare the complete grid and selector set.
    if len(charts) >= 3 and len({at[1] for at, _, _ in charts}) > 1:
        signature = (tuple(sorted(at for at, _, _ in charts)),
                     tuple(sorted(str(m.get("title", "")) for m, _ in fields)))
        first = layouts.setdefault(signature, path)
        if first != path:
            add("repeated_tab_layout", path,
                f"Сетка графиков и набор фильтров совпадают с {first}. Проверьте, какой новый вопрос решает вкладка.")
    if positions is not None:
        return
    for field, position in fields:
        for at, j, chart in charts:
            _selector_title(field, position, chart, at, f"{path}/items/{j}/title", add)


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


def _hidden_title(path, add):
    add("widget_title_hidden_review", path,
        "Название виджета скрыто. Проверьте, что график или таблица показывает название внутри. "
        "Иначе включите заголовок виджета и проверьте высоту. Общий заголовок дашборда задается отдельно.")


def _native_widgets(data: Mapping, previous: Mapping, add) -> None:
    # Raw copies bypass the typed default. Leave explicit settings and unrelated patches alone.
    if (_array(data.get("tabs")) and _mapping(data.get("settings")).get("hideDashTitle") is False
            and _mapping(previous.get("settings")).get("hideDashTitle") is not False):
        add("dashboard_title_visible", "dashboard/data/settings/hideDashTitle",
            "Включен общий заголовок дашборда. Если он дублирует название, задайте hideDashTitle=true. "
            "В типовом черновике это settings.hide_dash_title. Сохраните названия вкладок и виджетов.")
    # Resolve identity at all three levels. The same chart may be used twice with different explanations.
    for kind, section in (("dashboard", "tabs"), ("report", "slideGroups")):
        old_groups = _by_id(previous.get(section))
        layouts = {}
        for i, group in enumerate(_array(data.get(section))):
            if not isinstance(group, Mapping) or not isinstance(group.get("id"), str):
                continue
            path = f"{kind}/data/{section}/{i}"
            positions = {p.get("i"): tuple(p.get(k) for k in ("x", "y", "w", "h"))
                         for p in _array(group.get("layout")) if isinstance(p, Mapping) and isinstance(p.get("i"), str)}
            _native_selectors(group, old_groups.get(group["id"], {}), positions, path, add)
            old_items = _by_id(old_groups.get(group["id"], {}).get("items"))
            items = _array(group.get("items"))
            if positions and kind == "dashboard" and group["id"] not in old_groups:
                _tab_layout(items, path, layouts, add, positions=positions)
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
                hidden = kind == "dashboard" and _mapping(item.get("data")).get("hideTitle") is True
                was_hidden = _mapping(prior.get("data")).get("hideTitle") is True
                for k, chart in enumerate(_widget_tabs(item)):
                    if not isinstance(chart, Mapping) or not isinstance(chart.get("id"), str):
                        continue
                    original = old_tabs.get(chart["id"])
                    # A visibility-only patch can leave all the tab metadata unchanged.
                    if hidden and chart.get("chartId") and (
                        not was_hidden or (original or {}).get("chartId") != chart["chartId"]
                    ):
                        _hidden_title(f"{path}/items/{j}/data/hideTitle", add)
                        hidden = False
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
        chart_presentation,
        control_options,
        selector_buttons,
        selector_height,
        selector_layout,
    )

    selector_policy = None
    layouts = {}

    for i, tab in enumerate(_array(spec.get("tabs"))):
        items = _array(_mapping(tab).get("items"))
        _tab_layout(items, f"dashboard/tabs/{i}", layouts, add)
        dates = sum(_mapping(m).get("element") == "date"
                    for item in items for m in _array(_mapping(item).get("members")))
        for j, item in enumerate(items):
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
                    _selector_copy(_mapping(member), f"{path}/members/{index}/hint", add, multiple_dates=dates > 1)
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
                    buttons = selector_buttons(item, selector_policy)
                    ordered, widths, limits, rows = selector_layout(members, position[2], policy=selector_policy, **buttons)
                except (TypeError, ValueError, OverflowError, OSError):
                    # The typed compiler reports malformed widths, rows and member identifiers separately.
                    continue
                if buttons["apply_button"] is True:
                    _apply_review(f"{path}/apply_button", buttons["reset_button"] is True, add)
                height = selector_height(ordered, rows, selector_policy)
                if (len(position) == 4 and type(position[3]) is int and position[3] < height
                        and height > 2 * rows):
                    add("selector_height_review", f"{path}/at/3",
                        f"Для подписей сверху отведите группе {height} строк сетки. "
                        "Проверьте длинное значение, кнопку сброса и начало следующего ряда.")
                if len(members) >= 4 and any(
                    m.get("title_placement", selector_policy["title_placement"]) == "left"
                    and m.get("show_title", selector_policy["show_title"]) for m in ordered
                ):
                    add("selector_width_review", f"{path}/members",
                        "Проверьте, что видны обе даты и длинные значения. Если подписи слева занимают "
                        "слишком много места, задайте title_placement=top и добавьте строку по высоте.")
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
                    presentation = chart_presentation(spec, item)
                    policy = presentation["hint"]
                except (ValueError, TypeError, OSError):
                    continue
                title = presentation["visible_title"]
                own = title.get("visible") and title.get("owner") in ("chart", "body")
                native = title.get("visible") and title.get("owner") == "widget"
                if not own and not item.get("show_title", native):
                    _hidden_title(path + "/show_title", add)
                _widget_copy(item, path, add, hint=item.get("hint", policy.get("text")))
                if policy.get("enabled") and policy.get("owner") == "widget":
                    hint = item.get("hint", policy.get("text"))
                    if not isinstance(hint, str) or not hint.strip():
                        _missing_hint(path, add)
            elif item.get("kind") == "chart_group":
                if item.get("show_title") is False:
                    _hidden_title(path + "/show_title", add)
                for k, chart in enumerate(_array(item.get("charts"))):
                    hint = _mapping(chart).get("hint")
                    _widget_copy(_mapping(chart), f"{path}/charts/{k}", add, hint=hint)
                    if not isinstance(hint, str) or not hint.strip():
                        _missing_hint(f"{path}/charts/{k}", add)
