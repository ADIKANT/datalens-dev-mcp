"""Small Dataset-to-matrix binding compiler; no network or model-generated JS."""

from __future__ import annotations

import json
from collections.abc import Mapping
from importlib.resources import files
from typing import Any

from datalens_dev_mcp.editor.analysis import comment_value, sql_literal

_FILTER_OPERATIONS = frozenset({"IN", "NIN", "EQ", "NE", "BETWEEN", "GT", "GTE", "LT", "LTE"})


def _filter_operation(value: Any) -> str:
    operation = str(value or "IN").upper()
    return "NIN" if operation == "NOT_IN" else operation


def _field_index(bindings: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    fields = bindings.get("fields")
    if not isinstance(fields, list) or not fields:
        raise ValueError("Dataset binding requires fields from Dataset readback")
    result: dict[str, dict[str, Any]] = {}
    for field in fields:
        if not isinstance(field, Mapping) or not isinstance(field.get("guid"), str) or not field["guid"]:
            raise ValueError("Dataset readback fields require nonempty GUIDs")
        result[field["guid"]] = dict(field)
    return result


def _dataset_query(
    bindings: Mapping[str, Any], guids: list[str], titles: list[str], *, source_alias: str = "source",
    coverage_probe: bool = False,
) -> dict[str, Any]:
    limit = bindings.get("source_limit", 1000)
    if type(limit) is not int or not 1 <= limit <= 100000:
        raise ValueError("source_limit must be an integer from 1 to 100000")
    requested_limit = min(limit + 1, 100000) if coverage_probe else limit
    selectors = bindings.get("selectors") or []
    if not isinstance(selectors, list):
        raise TypeError("selectors must be a list")
    selector_contracts: list[dict[str, Any]] = []
    params: dict[str, list[str]] = {}
    by_guid = _field_index(bindings)
    filters = []
    for item in bindings.get("filters") or []:
        guid, operation = item.get("field_guid"), _filter_operation(item.get("operation"))
        if guid not in by_guid or operation not in _FILTER_OPERATIONS or not isinstance(item.get("values"), list):
            raise ValueError("Dataset filters require known field_guid, supported operation and values")
        filters.append({"column": by_guid[guid]["title"], "type": "title", "operation": operation,
                        "values": item["values"]})
    order_by = []
    for item in bindings.get("sort") or []:
        guid, direction = item.get("field_guid"), item.get("direction")
        if guid not in by_guid or direction not in {"asc", "desc"}:
            raise ValueError("Dataset sort requires known field_guid and asc/desc direction")
        order_by.append({"column": by_guid[guid]["title"], "direction": direction.upper()})
    for selector in selectors:
        if not isinstance(selector, Mapping):
            raise TypeError("selector binding must be an object")
        name = selector.get("param_name")
        guid = selector.get("field_guid")
        empty = selector.get("empty_selection")
        operation = _filter_operation(selector.get("operation"))
        if not isinstance(name, str) or not name or not isinstance(guid, str) or guid not in by_guid:
            raise ValueError("selector binding requires param_name and a known field_guid")
        if empty not in {"all", "none", "error"}:
            raise ValueError("selector empty_selection must be all, none or error")
        if operation not in _FILTER_OPERATIONS:
            raise ValueError(f"unsupported Dataset filter operation: {operation}")
        window = selector.get("window")
        date_input = selector.get("date_input")
        # The range picker emits UTC boundaries, including 23:59:59.999Z.
        # Only infer calendar semantics from a confirmed date column. An
        # explicit timestamp/zone contract remains authoritative.
        if (date_input is None and selector.get("time_zone") is None and operation in {"GTE", "LTE", "BETWEEN"}
                and by_guid[guid].get("data_type") == "date"):
            date_input = "utc_calendar_date"
        if date_input is not None and date_input not in {"utc_calendar_date", "iso_datetime", "project_calendar_date"}:
            raise ValueError("date_input must be utc_calendar_date, project_calendar_date or iso_datetime")
        zone = selector.get("time_zone")
        if date_input == "project_calendar_date":
            if not isinstance(zone, str) or not zone.strip():
                raise ValueError("project_calendar_date requires time_zone")
        elif zone is not None:
            raise ValueError("time_zone requires date_input=project_calendar_date")
        if window is not None and date_input == "iso_datetime":
            raise ValueError("rolling windows require UTC calendar dates; use date_input=utc_calendar_date")
        if window is not None and (not isinstance(window, Mapping) or operation != "BETWEEN" or empty != "error"
                                   or type(window.get("days")) is not int or window["days"] < 1
                                   or type(window.get("offset_days", 0)) is not int):
            raise ValueError("Dataset window requires positive days, integer offset_days, BETWEEN and empty_selection=error")
        default = selector.get("default")
        values = default if isinstance(default, list) else ([] if default is None else [default])
        params[name] = [str(value).lower() if isinstance(value, bool) else str(value)
                        for value in values if value is not None and value != ""]
        selector_contracts.append(
            {
                "param_name": name,
                "column": str(by_guid[guid].get("title") or ""),
                "type": "title",
                "operation": operation,
                "empty_selection": empty,
                **({"window": dict(window)} if window is not None else {}),
                **({"date_input": date_input} if date_input is not None else {}),
                **({"time_zone": zone} if zone is not None else {}),
            }
        )
    dataset_parameters = bindings.get("dataset_parameters") or []
    if not isinstance(dataset_parameters, list):
        raise TypeError("dataset_parameters must be a list")
    parameter_contracts: list[dict[str, str]] = []
    for parameter in dataset_parameters:
        if not isinstance(parameter, Mapping):
            raise TypeError("Dataset parameter binding must be an object")
        identifier = parameter.get("id")
        name = parameter.get("param_name")
        if not isinstance(identifier, str) or not identifier or not isinstance(name, str) or not name:
            raise ValueError("Dataset parameter binding requires id and param_name")
        default = parameter.get("default")
        values = default if isinstance(default, list) else ([] if default is None else [default])
        values = [value for value in values if value is not None and value != ""]
        if len(values) > 1:
            raise ValueError(f"Dataset parameter requires one default value: {name}")
        params[name] = [str(value).lower() if isinstance(value, bool) else str(value) for value in values]
        parameter_contracts.append({"id": identifier, "param_name": name})
    sources = "// Из связанного датасета dataset выбираем только поля для этого представления.\n"
    for fixed in filters:
        sources += f"// Фильтр {comment_value(fixed['column'])} ограничивает исходные строки до агрегации.\n"
    for selector in selector_contracts:
        label = comment_value(selector["param_name"])
        column = comment_value(selector["column"])
        empty = {"all": "без ограничения", "none": "нет строк", "error": "нужен выбор"}[selector["empty_selection"]]
        sources += f"// Фильтр {label} по полю {column}. Пустой выбор — {empty}.\n"
    sources += "const {buildSource} = require('libs/dataset/v2');\n"
    sources += "const params = Editor.getParams();\nconst where = " + json.dumps(filters, ensure_ascii=False) + ";\n"
    sources += "const selectorContracts = " + json.dumps(selector_contracts, ensure_ascii=False) + ";\n"
    if any(selector.get("time_zone") for selector in selector_contracts):
        sources += files("datalens_dev_mcp.assets.recipes").joinpath("project_day.js").read_text(encoding="utf-8")
    if any(selector.get("date_input") for selector in selector_contracts):
        sources += r"""// Приводим обе границы к выбранному календарю и проверяем порядок дат.
const normalizeDateInput = (values, selector) => {
  const localDay = selector.time_zone ? projectDay(selector.time_zone) : null;
  const fail = () => { throw new Error('Date control ' + selector.param_name +
    ' expects YYYY-MM-DD, ISO datetime with timezone, or one native __interval_ value; mode=' + selector.date_input); };
  if (values.length === 1 && values[0].startsWith('__interval_')) {
    if (selector.operation !== 'BETWEEN') fail();
    const interval = Editor.resolveInterval(values[0]);
    if (!interval || typeof interval.from !== 'string' || typeof interval.to !== 'string') fail();
    values = [interval.from, interval.to];
  }
  values = values.map(value => {
    if (value.startsWith('__relative_')) value = Editor.resolveRelative(value);
    if (typeof value !== 'string') fail();
    const day = /^\d{4}-\d{2}-\d{2}$/.test(value);
    const instant = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/.test(value);
    if ((!day && !instant) || !Number.isFinite(Date.parse(value))) fail();
    const datePart = value.slice(0, 10);
    if (new Date(datePart).toISOString().slice(0, 10) !== datePart) fail();
    if (localDay) return localDay(value);
    return selector.date_input === 'utc_calendar_date' ? new Date(value).toISOString().slice(0, 10) : value;
  });
  if (selector.operation === 'BETWEEN' && values.length &&
      (values.length !== 2 || Date.parse(values[0]) > Date.parse(values[1]))) fail();
  return values;
};
"""
    sources += "// Передаем фильтры только после очистки пустых значений.\n"
    sources += "for (const selector of selectorContracts) {\n"
    sources += "  const rawValue = params[selector.param_name];\n"
    sources += (
        "  const rawValues = Array.isArray(rawValue) ? rawValue : [rawValue];\n"
        "  let values = rawValues.filter(value => value !== null && value !== undefined && value !== '')"
        ".map(String);\n"
    )
    sources += "  if (!values.length && selector.empty_selection === 'error') throw new Error('selector value is required: ' + selector.param_name);\n"
    if any(selector.get("date_input") for selector in selector_contracts):
        sources += "  if (selector.date_input) values = normalizeDateInput(values, selector);\n"
    if any(selector.get("window") for selector in selector_contracts):
        sources += """  if (selector.window) {
    if (values.length !== 2 || values.some(v => !/^\\d{4}-\\d{2}-\\d{2}$/.test(v) || !Number.isFinite(Date.parse(v)) || new Date(v).toISOString().slice(0,10) !== v) || values[0] > values[1])
      throw new Error('window selector requires two ordered ISO dates: ' + selector.param_name);
    const end = Date.parse(values[1]) + (selector.window.offset_days || 0) * 86400000;
    values = [end - (selector.window.days - 1) * 86400000, end].map(t => new Date(t).toISOString().slice(0,10));
  }
"""
    sources += "  if (values.length || selector.empty_selection === 'none') where.push({column: selector.column, type: selector.type, operation: selector.operation, values});\n}\n"
    sources += "const datasetParameters = " + json.dumps(parameter_contracts, ensure_ascii=False) + ".map(item => {\n"
    sources += "  const raw = params[item.param_name];\n"
    sources += "  const values = (Array.isArray(raw) ? raw : [raw]).filter(value => value !== null && value !== undefined && value !== '');\n"
    sources += "  if (values.length > 1) throw new Error('Dataset parameter requires one value: ' + item.param_name);\n"
    sources += "  return values.length ? {id: item.id, value: String(values[0])} : null;\n}).filter(Boolean);\n"
    query = {
        "columns": titles,
        "limit": requested_limit,
    }
    alias = json.dumps(source_alias)
    sources += "module.exports = {" + alias + ": buildSource({id: Editor.getId('dataset'), columns: "
    sources += json.dumps(query["columns"], ensure_ascii=False) + ", where, parameters: datasetParameters, limit: "
    sources += str(query["limit"])
    if order_by:
        sources += ", order_by: " + json.dumps(order_by, ensure_ascii=False)
    sources += "})};\n"
    prelude = "// Ошибка источника и пустая выборка требуют разных состояний виджета.\n"
    prelude += "const loaded = Editor.getLoadedData();\n"
    prelude += "if (!loaded || !Object.prototype.hasOwnProperty.call(loaded, " + alias + ")) throw new Error('source alias is missing: ' + " + alias + ");\n"
    prelude += "const sourceEvents = loaded[" + alias + "];\n"
    prelude += "if (Array.isArray(sourceEvents) && sourceEvents.some(item => item && item.event === 'error')) throw new Error('source failed: ' + " + alias + ");\n"
    return {
        "meta": {"links": {"dataset": bindings["dataset_id"]}},
        "sources_js": sources,
        "params": params,
        "prepare_prelude": prelude,
        "source_plan": {"kind": "dataset", "dependencies": "declared", "upstream_cost": "unverified", "queries": [{
            "dataset_alias": "dataset", "dataset_id": bindings["dataset_id"],
            "alias": source_alias, "role": bindings.get("source_role", source_alias),
            "fields": [{"field_guid": guid, "title": by_guid[guid]["title"],
                        "aggregation": by_guid[guid].get("aggregation", "unknown")} for guid in guids],
            "filters": [{**item, "field_guid": raw["field_guid"]}
                        for item, raw in zip(filters, bindings.get("filters") or [])],
            "selectors": [{**item, "field_guid": raw["field_guid"]}
                          for item, raw in zip(selector_contracts, selectors)],
            "dataset_parameters": parameter_contracts,
            "sort": order_by, "limit": requested_limit,
            **({"coverage": "limit_plus_one" if limit < 100000 else "bounded_at_provider_cap",
                "output_limit": limit} if coverage_probe else {}),
        }]},
    }


def _row_overflow(bindings: Mapping, variable: str) -> str:
    """Match the extra row requested by coverage_probe. At the cap we cannot prove completeness."""
    limit = bindings.get("source_limit", 1000)
    return f"{variable}.length {'>=' if limit == 100000 else '>'} {limit}"


def _incomplete_guard(bindings: Mapping, variable: str, empty: str) -> str:
    return (f"if ({_row_overflow(bindings, variable)}) {{ module.exports = {{{empty}, state: 'incomplete', "
            "coverage: {complete: false, reason: 'source_row_limit'}}; } else {\n")


def matrix_dataset_source(bindings: Mapping[str, Any]) -> dict[str, Any]:
    by_guid = _field_index(bindings)
    rows = bindings.get("rows")
    if not isinstance(rows, list) or not rows:
        raise ValueError("matrix Dataset binding requires row fields")
    metric, comparison = bindings.get("metric"), bindings.get("comparison")
    references = [*rows, metric, comparison]
    guids, titles = [], []
    for reference in references:
        if not isinstance(reference, Mapping) or reference.get("field_guid") not in by_guid:
            raise ValueError("matrix binding must reference known Dataset field GUIDs, including comparison")
        guid = reference["field_guid"]
        title = by_guid[guid].get("title")
        if not isinstance(title, str) or not title:
            raise ValueError("Dataset field readback must include title")
        guids.append(guid)
        titles.append(title)
    if len(set(titles)) != len(titles):
        raise ValueError("matrix Dataset binding requires distinct field titles")
    query = _dataset_query(bindings, guids, titles, coverage_probe=True)
    prepare = (
        query["prepare_prelude"]
        + "const Dataset = require('libs/dataset/v2');\nconst names = "
        + json.dumps(titles, ensure_ascii=False)
        + ";\n"
    )
    prepare += "const rows = Dataset.getDatasetRows({datasetName: 'source'});\n"
    prepare += _incomplete_guard(bindings, "rows", "rows: []")
    prepare += """// Пропуски и нечисловые значения остаются пустыми. Ноль участвует в сравнении.
const number = value => value === null || value === undefined || value === '' ? null :
  (Number.isFinite(Number(value)) ? Number(value) : null);
const preparedRows = rows.map(row => ({
  label: names.slice(0, -2).map(name => row[name] == null ? '—' : String(row[name])).join(' / '),
  current: number(row[names[names.length - 2]]),
  previous: number(row[names[names.length - 1]])
}));
module.exports = {rows: preparedRows, state: preparedRows.length ? 'ready' : 'no_data'};
"""
    prepare += "}\n"
    return {"meta": query["meta"], "sources_js": query["sources_js"], "params": query["params"],
            "prepare_js": prepare, "source_plan": query["source_plan"]}


def kpi_dataset_source(bindings: Mapping[str, Any], presentation: Mapping[str, Any] | None = None) -> dict[str, Any]:
    if "periods" in bindings:
        return _period_kpi_source(bindings, presentation)
    mode = bindings.get("value_mode")
    if mode not in {"last", "sum"}:
        raise ValueError("KPI Dataset binding requires explicit value_mode: last or sum")
    if mode == "sum" and (bindings.get("metric") or {}).get("additive") is not True:
        raise ValueError("sum requires an explicitly additive metric")
    comparison = (presentation or {}).get("comparison", {}).get("enabled") is not False
    sparkline = (presentation or {}).get("kpi", {}).get("sparkline", True)
    by_guid = _field_index(bindings)
    roles = ["date", "metric"] + (["comparison"] if comparison else [])
    guids = []
    for role in roles:
        reference = bindings.get(role)
        if not isinstance(reference, Mapping) or reference.get("field_guid") not in by_guid:
            raise ValueError(f"KPI {role} requires a known Dataset field_guid")
        guids.append(reference["field_guid"])
    titles = [by_guid[guid].get("title") for guid in guids]
    if any(not isinstance(title, str) or not title for title in titles) or len(set(titles)) != len(titles):
        raise ValueError("KPI requires distinct Dataset titles")
    query = _dataset_query(bindings, guids, titles, coverage_probe=True)
    source = {key: query[key] for key in ("meta", "sources_js", "params", "source_plan")}
    source["prepare_js"] = query["prepare_prelude"] + "const Dataset = require('libs/dataset/v2');\n"
    source["prepare_js"] += "const names = " + json.dumps(titles, ensure_ascii=False) + ";\n"
    source["prepare_js"] += """// Пустое значение пропускаем. Ошибочный формат числа прерывает расчет.
const number = value => {
  if (value === null || value === undefined || value === '') return null;
  if (!Number.isFinite(Number(value))) throw new Error('KPI metric must be numeric');
  return Number(value);
};
const sourceRows = Dataset.getDatasetRows({datasetName: 'source'});
"""
    source["prepare_js"] += _incomplete_guard(bindings, "sourceRows", "value: null, points: []")
    source["prepare_js"] += "const rows = sourceRows.map(row => ({label: row[names[0]], timestamp: Date.parse(row[names[0]]), current: number(row[names[1]])"
    if comparison:
        source["prepare_js"] += ", previous: number(row[names[2]])"
    source["prepare_js"] += "}));\n"
    source["prepare_js"] += "const mode = " + json.dumps(mode) + ";\n"
    source["prepare_js"] += """if (rows.some(row => !Number.isFinite(row.timestamp))) throw new Error('KPI dates must be parseable dates');
rows.sort((a, b) => a.timestamp - b.timestamp);
if (new Set(rows.map(row => row.timestamp)).size !== rows.length) throw new Error('KPI requires one row per date');
// В режиме last берем последнее наблюдение. Для суммы нужны значения во всех полученных строках.
const summary = key => {
  if (!rows.length) return null;
  if (mode === 'last') return rows[rows.length - 1][key];
  if (rows.some(row => row[key] === null)) return null;
  return rows.reduce((total, row) => total + row[key], 0);
};
"""
    source["prepare_js"] += "const value = summary('current');\nmodule.exports = {value, "
    if comparison:
        # A separate measure on the same row can be a target, not a prior observation.
        label = ((presentation or {}).get("comparison", {}).get("label")
                 or bindings["comparison"].get("label") or titles[2])
        source["prepare_js"] += "previous: summary('previous'), previous_period: " + json.dumps(label, ensure_ascii=False) + ", "
    if sparkline:
        source["prepare_js"] += "points: rows.map(row => ({date: row.label, value: row.current})), "
    source["prepare_js"] += """current_period: !rows.length ? '' : mode === 'sum' && rows.length > 1 ?
  rows[0].label + ' – ' + rows[rows.length - 1].label : rows[rows.length - 1].label,
state: value === null ? 'no_data' : 'ready'};
}
"""
    return source


def _period_kpi_source(bindings: Mapping[str, Any], presentation: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Use the same Dataset/filter compiler for both totals and the current trend."""
    from datalens_dev_mcp.dataset.contracts import calculation_level

    if bindings.get("value_mode") != "aggregate":
        raise ValueError("period KPI requires value_mode=aggregate; Dataset owns period totals")
    comparison = (presentation or {}).get("comparison", {}).get("enabled") is not False
    sparkline = (presentation or {}).get("kpi", {}).get("sparkline", True)
    by_guid = _field_index(bindings)
    roles = [bindings.get("date"), bindings.get("metric")]
    if any(not isinstance(role, Mapping) or role.get("field_guid") not in by_guid for role in roles):
        raise ValueError("period KPI requires known date and metric field GUIDs")
    date_guid, metric_guid = [role["field_guid"] for role in roles]
    titles = [by_guid[guid].get("title") for guid in (date_guid, metric_guid)]
    if any(not isinstance(title, str) or not title for title in titles) or titles[0] == titles[1]:
        raise ValueError("period KPI requires distinct date and metric titles from Dataset readback")
    if calculation_level(by_guid[metric_guid]) != "aggregate":
        raise ValueError("period KPI requires a Dataset aggregate measure; row, window and LOD totals need explicit source semantics")
    if comparison and (bindings.get("comparison") or {}).get("field_guid", metric_guid) != metric_guid:
        raise ValueError("period KPI compares the same Dataset measure across both periods")
    periods = bindings["periods"]
    required_periods = ["current", "previous"] if comparison else ["current"]
    if not isinstance(periods, Mapping) or any(name not in periods for name in required_periods):
        raise ValueError("periods requires " + " and ".join(required_periods) + " selector bindings")
    common_selectors = bindings.get("selectors") or []
    if not isinstance(common_selectors, list):
        raise TypeError("selectors must be a list")
    used = {item.get("param_name") for item in [*common_selectors, *(bindings.get("dataset_parameters") or [])]
            if isinstance(item, Mapping)}
    selectors = {}
    for name in required_periods:
        period = periods[name]
        if (not isinstance(period, Mapping) or not isinstance(period.get("param_name"), str)
                or not period["param_name"] or period["param_name"] in used):
            raise ValueError("period selectors require distinct param_name values, separate from common filters and Dataset parameters")
        used.add(period["param_name"])
        selectors[name] = {**period, "field_guid": date_guid, "operation": "BETWEEN", "empty_selection": "error"}
    queries = {}
    needs = ([("source", "current", [date_guid, metric_guid], titles)] if sparkline else [])
    needs.append(("current_total", "current", [metric_guid], [titles[1]]))
    if comparison:
        needs.append(("previous_total", "previous", [metric_guid], [titles[1]]))
    for alias, period, guids, columns in needs:
        # The independent period total must contain at most one row. Request a second to detect drift.
        limit = bindings.get("source_limit", 1000) if alias == "source" else 1
        queries[alias] = _dataset_query(
            {**bindings, "source_limit": limit, "selectors": [*common_selectors, selectors[period]]},
            guids, columns, source_alias=alias, coverage_probe=True,
        )
    params = {key: value for query in queries.values() for key, value in query["params"].items()}
    if any(len(params[period["param_name"]]) != 2 for period in selectors.values()):
        raise ValueError("period defaults require two range boundaries")
    sources = "module.exports = Object.assign({},\n" + ",\n".join(
        "(() => { const module = {exports: {}};\n" + query["sources_js"] + "\nreturn module.exports; })()"
        for query in queries.values()
    ) + ");\n"
    prepare = "\n".join("{\n" + query["prepare_prelude"] + "}\n" for query in queries.values())
    prepare += "const Dataset = require('libs/dataset/v2');\n"
    prepare += "const names = " + json.dumps(titles, ensure_ascii=False) + ";\n"
    prepare += "const periodParams = " + json.dumps([selectors[key]["param_name"] for key in required_periods]) + ";\n"
    prepare += """// Пустое значение пропускаем. Ошибочный формат числа прерывает расчет.
const number = value => {
  if (value === null || value === undefined || value === '') return null;
  if (!Number.isFinite(Number(value))) throw new Error('KPI metric must be numeric');
  return Number(value);
};
// Итог запрошен без группировки. Несколько строк означают, что источник вернул другой уровень детализации.
const total = alias => {
  const rows = Dataset.getDatasetRows({datasetName: alias});
  if (rows.length > 1) throw new Error('KPI period total requires one aggregate row: ' + alias);
  return rows.length ? number(rows[0][names[1]]) : null;
};
"""
    if sparkline:
        prepare += "const rows = Dataset.getDatasetRows({datasetName: 'source'});\n"
        prepare += f"const trendIncomplete = {_row_overflow(bindings, 'rows')};\n"
        prepare += """const points = trendIncomplete ? [] : rows.map(row => ({date: row[names[0]], value: number(row[names[1]])}));
points.sort((a, b) => Date.parse(a.date) - Date.parse(b.date));
if (points.some(point => !Number.isFinite(Date.parse(point.date))) ||
    new Set(points.map(point => Date.parse(point.date))).size !== points.length)
  throw new Error('KPI requires one row per parseable date');
"""
    prepare += """const params = Editor.getParams();
// В подпись попадает сам выбор периода, включая обе границы диапазона.
const periodLabel = name => (Array.isArray(params[name]) ? params[name] : [params[name]]).join(' — ');
const value = total('current_total');
"""
    prepare += "module.exports = {value, current_period: periodLabel(periodParams[0]), "
    if comparison:
        prepare += "previous: total('previous_total'), previous_period: periodLabel(periodParams[1]), "
    if sparkline:
        # Non-ready states prevent a raw export from silently switching from a series to a total.
        prepare += "points, state: value === null ? 'no_data' : trendIncomplete ? 'trend_incomplete' : 'ready'};\n"
    else:
        prepare += "state: value === null ? 'no_data' : 'ready'};\n"
    plan = {**queries["current_total"]["source_plan"], "queries": []}
    for alias, period, _, _ in needs:
        item = queries[alias]["source_plan"]["queries"][0]
        item.update(role="trend" if alias == "source" else alias, period=period)
        plan["queries"].append(item)
    return {"meta": queries["current_total"]["meta"], "sources_js": sources, "prepare_js": prepare, "params": params,
            "source_plan": plan}


def named_dataset_source(bindings: Mapping[str, Any]) -> dict[str, Any]:
    """Compile explicit per-consumer projections; the caller owns calculation semantics.

    Each alias has its own filters, including deliberately unfiltered denominators.
    No dependencies are inferred from arbitrary SQL or the supplied Prepare code.
    """
    by_guid = _field_index(bindings)
    specification = bindings["dataset_source"]
    queries, params = {}, {}
    for item in specification["queries"]:
        alias, guids = item["alias"], item["field_guids"]
        if alias in queries:
            raise ValueError("Dataset source aliases must be distinct")
        if any(guid not in by_guid for guid in guids):
            raise ValueError(f"Dataset query {alias} requires known field GUIDs")
        titles = [by_guid[guid].get("title") for guid in guids]
        if any(not isinstance(title, str) or not title for title in titles) or len(set(titles)) != len(titles):
            raise ValueError("Dataset queries require distinct field titles")
        query = _dataset_query(
            {"dataset_id": bindings["dataset_id"], "fields": bindings["fields"],
             "selectors": item.get("selectors", []), "filters": item.get("filters", []),
             "dataset_parameters": item.get("dataset_parameters", []), "sort": item.get("sort", []),
             "source_limit": item.get("limit", 1000), "source_role": item["role"]},
            guids, titles, source_alias=alias,
        )
        for name, default in query["params"].items():
            if name in params and params[name] != default:
                raise ValueError(f"Dataset query parameter defaults conflict: {name}")
            params[name] = default
        queries[alias] = query
    sources = "module.exports = Object.assign({},\n" + ",\n".join(
        "(() => { const module = {exports: {}};\n" + query["sources_js"] + "\nreturn module.exports; })()"
        for query in queries.values()
    ) + ");\n"
    prepare = "\n".join("{\n" + query["prepare_prelude"] + "}\n" for query in queries.values())
    return {"meta": {"links": {"dataset": bindings["dataset_id"]}}, "sources_js": sources,
            "prepare_js": prepare + specification["prepare_js"], "params": params,
            "source_plan": {**next(iter(queries.values()))["source_plan"], "prepare_dependencies": "explicit_custom",
                            "queries": [item for query in queries.values() for item in query["source_plan"]["queries"]]}}


def weekly_dataset_source(bindings: Mapping[str, Any]) -> dict[str, Any]:
    by_guid = _field_index(bindings)
    references = [bindings.get("group"), bindings.get("date"), bindings.get("metric")]
    guids, titles = [], []
    for reference in references:
        if not isinstance(reference, Mapping) or reference.get("field_guid") not in by_guid:
            raise ValueError("weekly Dataset binding requires known group, date and metric field GUIDs")
        guid = reference["field_guid"]
        title = by_guid[guid].get("title")
        if not isinstance(title, str) or not title:
            raise ValueError("Dataset field readback must include title")
        guids.append(guid)
        titles.append(title)
    if len(set(titles)) != len(titles):
        raise ValueError("weekly Dataset binding requires distinct field titles")
    metric = bindings["metric"]
    field = by_guid[metric["field_guid"]]
    aggregations = [
        str(value).lower() for value in (field.get("aggregation"), metric.get("aggregation"))
        if value is not None
    ]
    if (
        len(set(aggregations)) != 1
        or aggregations[0] not in {"sum", "count"}
        or metric.get("additive") is False
    ):
        raise ValueError(
            "weekly Dataset auto-sum requires known sum/count aggregation across group/date rows; "
            "use explicit source or prepared_data with source-computed totals for non-additive or unknown measures"
        )
    missing = metric.get("missing_combinations", "unknown")
    if missing not in {"unknown", "zero"} or (missing == "zero" and aggregations[0] != "count"):
        raise ValueError("weekly missing_combinations must be unknown, or zero for a count measure")
    query = _dataset_query(bindings, guids, titles, coverage_probe=True)
    prepare = query["prepare_prelude"] + "const Dataset = require('libs/dataset/v2');\n"
    prepare += "const missingValue = " + ("0" if missing == "zero" else "null") + ";\n"
    prepare += "const names = " + json.dumps(titles, ensure_ascii=False) + ";\n"
    prepare += "const sourceRows = Dataset.getDatasetRows({datasetName: 'source'});\n"
    prepare += _incomplete_guard(bindings, "sourceRows", "weeks: [], rows: [], total_values: [], grand_total: null")
    prepare += """const isoDate = date => date.toISOString().slice(0, 10);
// В ISO-календаре неделя начинается в понедельник, а год недели определяется по четвергу.
const isoWeek = value => {
  const date = new Date(value);
  if (value == null || !Number.isFinite(date.getTime())) throw new Error('weekly dates must be parseable dates');
  const monday = new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth(), date.getUTCDate()));
  const weekday = monday.getUTCDay() || 7;
  monday.setUTCDate(monday.getUTCDate() - weekday + 1);
  const thursday = new Date(monday);
  thursday.setUTCDate(thursday.getUTCDate() + 3);
  const firstThursday = new Date(Date.UTC(thursday.getUTCFullYear(), 0, 4));
  const firstWeekday = firstThursday.getUTCDay() || 7;
  firstThursday.setUTCDate(firstThursday.getUTCDate() - firstWeekday + 4);
  const number = 1 + Math.round((thursday - firstThursday) / 604800000);
  const key = thursday.getUTCFullYear() + '-W' + String(number).padStart(2, '0');
  const sunday = new Date(monday);
  sunday.setUTCDate(sunday.getUTCDate() + 6);
  return {key, label: key, date_from: isoDate(monday), date_to: isoDate(sunday)};
};
const weekByKey = new Map();
const valueByGroup = new Map();
for (const row of sourceRows) {
  const week = isoWeek(row[names[1]]);
  const group = row[names[0]] == null ? '—' : String(row[names[0]]);
  const raw = row[names[2]];
  const metric = raw == null || (typeof raw === 'string' && raw.trim() === '') ? null : Number(raw);
  if (metric !== null && !Number.isFinite(metric)) throw new Error('weekly metric must be numeric');
  const day = isoDate(new Date(row[names[1]]));
  const existing = weekByKey.get(week.key);
  week.observed_from = existing && existing.observed_from < day ? existing.observed_from : day;
  week.observed_to = existing && existing.observed_to > day ? existing.observed_to : day;
  weekByKey.set(week.key, week);
  if (!valueByGroup.has(group)) valueByGroup.set(group, new Map());
  const values = valueByGroup.get(group);
  const previous = values.has(week.key) ? values.get(week.key) : 0;
  values.set(week.key, previous === null || metric === null ? null : previous + metric);
}
// Если хотя бы одно слагаемое неизвестно, итог тоже неизвестен.
const sum = values => values.some(value => value === null) ? null : values.reduce((total, value) => total + value, 0);
const weeks = Array.from(weekByKey.values()).sort((a, b) => a.key.localeCompare(b.key));
const rows = Array.from(valueByGroup.entries()).sort((a, b) => a[0].localeCompare(b[0])).map(([label, values]) => {
  const aligned = weeks.map(week => values.has(week.key) ? values.get(week.key) : missingValue);
  const value_states = weeks.map(week => !values.has(week.key) ? 'missing' : values.get(week.key) === null ? 'unknown' : 'value');
  return {label, values: aligned, value_states, total: sum(aligned)};
});
const total_values = weeks.map((week, index) => sum(rows.map(row => row.values[index])));
const grand_total = sum(total_values);
module.exports = {weeks, rows, total_values, grand_total, state: rows.length ? 'ready' : 'no_data'};
"""
    prepare += "}\n"
    return {
        "meta": query["meta"],
        "sources_js": query["sources_js"],
        "params": query["params"],
        "prepare_js": prepare,
        "source_plan": query["source_plan"],
    }


def compile_direct_source(binding: Mapping[str, Any]) -> dict[str, Any]:
    kind = binding.get("kind")
    connection_id = binding.get("connection_id")
    if kind not in {"ql", "api"} or not isinstance(connection_id, str) or not connection_id:
        raise ValueError("direct_source requires kind ql/api and connection_id")
    params = binding.get("params") or {}
    if not isinstance(params, Mapping):
        raise TypeError("direct_source params must be an object")
    normalized_params: dict[str, list[str]] = {}
    for key, raw in params.items():
        if not isinstance(key, str) or not key:
            raise ValueError("direct_source parameter names must be nonempty strings")
        values = raw if isinstance(raw, list) else [raw]
        normalized_params[key] = [str(value) for value in values]
    if kind == "ql":
        query = binding.get("sql_query")
        if not isinstance(query, str) or not query.strip():
            raise ValueError("QL direct_source requires sql_query")
        source = "{qlConnectionId: Editor.getId('connection'), data: {sql_query: " + sql_literal(query) + "}}"
    else:
        path = binding.get("path")
        method = str(binding.get("method") or "GET").upper()
        if not isinstance(path, str) or not path.startswith("/") or method not in {"GET", "POST"}:
            raise ValueError("API direct_source requires absolute path and GET/POST method")
        source = "{apiConnectionId: Editor.getId('connection'), path: " + json.dumps(path)
        source += ", method: " + json.dumps(method)
        if "body" in binding:
            if not isinstance(binding["body"], Mapping):
                raise ValueError("API direct_source body must be an object")
            source += ", body: " + json.dumps(dict(binding["body"]), ensure_ascii=False)
        source += "}"
    description = ("Подключение connection выполняет SQL без изменения текста запроса."
                   if kind == "ql" else "Подключение connection получает данные из указанного пути API.")
    sources_js = "// " + description + "\n"
    for parameter in normalized_params:
        sources_js += f"// Параметр {comment_value(parameter)} передает выбор дашборда источнику.\n"
    sources_js += "module.exports = {source: " + source + "};\n"
    prelude = "// Ошибка источника и пустая выборка требуют разных состояний виджета.\n"
    prelude += "const loaded = Editor.getLoadedData();\n"
    prelude += "if (!loaded || !Object.prototype.hasOwnProperty.call(loaded, 'source')) throw new Error('source alias is missing: source');\n"
    prelude += "const sourceEvents = loaded.source;\n"
    prelude += "if (!Array.isArray(sourceEvents)) throw new Error('source response is malformed: source');\n"
    prelude += (
        "if (sourceEvents.some(item => item && item.event === 'error')) throw new Error('source failed: source');\n"
    )
    transform = binding.get("prepare_js")
    if transform is not None and (not isinstance(transform, str) or not transform.strip()):
        raise ValueError("direct_source prepare_js must be nonempty source text")
    prepare_js = prelude + (
        transform or "module.exports = {state: sourceEvents.length ? 'ready' : 'no_data', events: sourceEvents};"
    )
    return {
        "meta": {"links": {"connection": connection_id}},
        "sources_js": sources_js,
        "prepare_js": prepare_js,
        "params": normalized_params,
        "source_kind": kind,
    }


def row_dataset_source(bindings: Mapping[str, Any], *, selector: bool = False) -> dict[str, Any]:
    """Project saved field titles onto the template roles, without editing Prepare."""
    fields = _field_index(bindings)
    # JSON artifact storage sorts object keys. Query and mapping order must be
    # identical before and after materialization. Display order belongs to columns.
    roles = dict(sorted(bindings["row_fields"].items()))
    guids = list(dict.fromkeys(roles.values()))
    if any(key not in fields for key in guids):
        raise ValueError("row_fields requires known Dataset field GUIDs")
    titles = [fields[key]["title"] for key in guids]
    if any(not isinstance(name, str) or not name for name in titles) or len(set(titles)) != len(titles):
        raise ValueError("row_fields requires distinct nonempty field titles")
    query = _dataset_query(bindings, guids, titles, coverage_probe=True)
    source = {key: query[key] for key in ("meta", "sources_js", "params", "source_plan")}
    mapping = [(key, fields[guid]["title"]) for key, guid in roles.items()]
    # Only controls may display a labelled subset. Never feed partial facts to a chart or export.
    limited = f"rows.slice(0, {bindings.get('source_limit', 1000)}).map(project)" if selector else "[]"
    source["prepare_js"] = query["prepare_prelude"] + (
        "// Названия берем из сохраненного датасета. Роли остаются одинаковыми для разных источников.\n"
        "const Dataset = require('libs/dataset/v2');\n"
        "const rows = Dataset.getDatasetRows({datasetName:'source'});\n"
        "const mapping = " + json.dumps(mapping, ensure_ascii=False) + ";\n"
        "if (!Array.isArray(rows)) throw new Error('Dataset rows missing');\n"
        "// Проверяем наличие столбца отдельно от значения. Пустая ячейка допустима.\n"
        "const project = row => Object.fromEntries(mapping.map(([role, title]) => {\n"
        "  if (!Object.prototype.hasOwnProperty.call(row, title)) throw new Error('Missing column: ' + title);\n"
        "  return [role, row[title]];\n"
        "}));\n"
        + _incomplete_guard(bindings, "rows", f"rows: {limited}")
        + "module.exports = {rows: rows.map(project)};\n}\n"
    )
    return source
