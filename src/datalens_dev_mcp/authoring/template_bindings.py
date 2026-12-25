"""Data roles for the packaged Editor renderers."""

from __future__ import annotations

import json
from collections.abc import Mapping
from copy import deepcopy
from datetime import date as calendar_date
from functools import lru_cache
from importlib.resources import files
from typing import Any

from datalens_dev_mcp.api.errors import InputContractError

# Legacy Editor bindings accept project-specific metadata. A chart body or an
# arbitrary tab cannot take the place of a recipe's packaged renderer.
_RENDER_KEYS = {"renderer", "renderer_js", "render", "tooltip_js", "tabs", "controls_js", "config_js",
                "activities_js", "prepare_js", "sources_js", "params_js"}
_DIRECTIONS = ("higher_is_better", "lower_is_better", "neutral")
_AGGREGATIONS = ("sum", "first", "last", "min", "max")
_STEPS = ("auto", "day", "week", "month", "quarter", "year")
# A week can span two months, quarters or calendar years.
SOURCE_STEPS = {
    "day": _STEPS,
    "week": ("auto", "week"),
    "month": ("auto", "month", "quarter", "year"),
    "quarter": ("auto", "quarter", "year"),
    "year": ("auto", "year"),
}


def step_options(options: Any) -> tuple:
    if not isinstance(options, list):
        return ()
    return tuple(o.get("value") if isinstance(o, Mapping) else o for o in options)


@lru_cache(maxsize=1)
def _catalog() -> dict[str, dict]:
    """Private package data. Return owned copies for every caller-visible branch."""
    resource = files("datalens_dev_mcp.assets.recipes").joinpath("templates.json")
    return json.loads(resource.read_text(encoding="utf-8"))


def template_layouts(family: str) -> dict[str, dict]:
    """Expose the same structural choices the compiler makes for a selected family."""
    return {key: deepcopy(preset["layout"]) for key, preset in _catalog().get(family, {}).items()}


def template_names() -> dict[str, list[str]]:
    return {family: list(presets) for family, presets in _catalog().items()}


def family_examples(family: str) -> dict[str, dict]:
    return {slug: {"bindings": {"template": slug, **deepcopy(item["example"])}}
            for slug, item in _catalog()[family].items()}


def editor_examples() -> dict[str, dict]:
    """Examples are runnable inputs, never a fallback data source."""
    return {family: family_examples(family) for family in _catalog()}


def _fixed(target: dict, key: str, value: Any, path: str = "") -> None:
    if key in target and target[key] != value:
        raise InputContractError(f"/bindings/{path}{key} conflicts with the selected template")
    target[key] = value


def _mapping(bindings: dict, key: str) -> dict:
    value = bindings.setdefault(key, {})
    if not isinstance(value, dict):
        raise InputContractError(f"/bindings/{key}: expected an object for a named template")
    return value


def select_template(family: str, supplied: Mapping, locale: str) -> tuple[dict, dict]:
    """Only the layout is applied. Never inherit sample rows, columns, labels, IDs or query text."""
    bindings = deepcopy(dict(supplied))
    if "template" not in bindings:
        return bindings, {}
    slug = bindings["template"]
    choices = _catalog().get(family, {})
    if not isinstance(slug, str) or slug not in choices:
        raise InputContractError(f"/bindings/template: choose a template of {family}: {', '.join(choices)}")
    layout = deepcopy(choices[slug]["layout"])
    if family == "heatmap":
        bindings.setdefault("rows", ["row"])
        bindings.setdefault("columns", ["column"])
    if "view" in layout:
        _fixed(bindings, "view", layout["view"])
    if "window" in layout:
        _fixed(_mapping(bindings, "calendar_window"), "window", layout["window"], "calendar_window/")
    elif "calendar_window" in bindings:
        raise InputContractError("/bindings/calendar_window: choose a matching calendar template")
    if layout.get("group") and isinstance(bindings.get("columns"), list) and bindings["columns"]:
        first = bindings["columns"][0]
        if isinstance(first, dict):
            first.setdefault("group", True)
    if "series_type" in layout:
        date = _mapping(bindings, "date")
        _fixed(date, "series_type", layout["series_type"], "date/")
        _fixed(date, "cumulative", layout.get("cumulative", False), "date/")
        if "aggregation" in date and date.get("mode") != "ordinal":
            date.setdefault("step_parameter", "time_step")
        bindings.setdefault("comparison", {"method": "explicit"})
    if layout.get("time_step"):
        parameter = _mapping(bindings, "parameter")
        en = locale == "en"
        parameter.setdefault("name", "time_step")
        parameter.setdefault("label", "Time step" if en else "Шаг")
        parameter.setdefault("default", "auto")
        titles = (("Auto", "Day", "Week", "Month", "Quarter", "Year") if en else
                  ("Авто", "День", "Неделя", "Месяц", "Квартал", "Год"))
        captions = dict(zip(_STEPS, titles, strict=True))
        bindings.setdefault("options", list(_STEPS[:4]))
        choices = step_options(bindings["options"])
        if not choices or choices != tuple(step for step in _STEPS if step in choices):
            raise InputContractError("/bindings/options: choose ordered steps from auto, day, week, month, quarter, year")
        bindings["options"] = [option if isinstance(option, Mapping) else {"title": captions[option], "value": option}
                               for option in bindings["options"]]
    elif bindings.get("template") == "static-selector" and locale == "ru" and isinstance(bindings.get("options"), list):
        # A title/value pair is a deliberate caption. Keep the parameter itself unchanged.
        for index, option in enumerate(bindings["options"]):
            if not isinstance(option, str) or len(option) != 10:
                continue
            try:
                day = calendar_date.fromisoformat(option)
            except ValueError:
                continue
            if day.isoformat() == option:
                bindings["options"][index] = {"title": day.strftime("%d.%m.%Y"), "value": option}
    return bindings, layout


def _check_data_code(code: str, path: str) -> None:
    """Catch accidental renderer code and broken fragments. This is a static check, not a sandbox."""
    from datalens_dev_mcp.editor.analysis import syntax_error, tree

    root = tree(code)
    if error := syntax_error(root, code):
        raise InputContractError(f"{path}: supply a complete JavaScript data transform. {error}")
    forbidden = {b"wrapFn", b"generateHtml", b"setRawData", b"generateMarkdown"}
    pending = [root]
    while pending:
        node = pending.pop()
        if node.type in {"member_expression", "subscript_expression"}:
            owner = node.child_by_field_name("object")
            key = node.child_by_field_name("property") or node.child_by_field_name("index")
            if owner and owner.text == b"Editor" and key and key.text.strip(b"\"'") in forbidden:
                raise InputContractError(f"{path}: the packaged renderer owns rendering, tooltips and export")
        if node.type == "assignment_expression":
            left, right = node.child_by_field_name("left"), node.child_by_field_name("right")
            target = b"".join(left.text.split()) if left else b""
            keys = {b"render", b"tooltip", b"renderer", b"controls", b"onClick"}
            if target == b"module.exports" and right and right.type == "object" and any(
                key.text.strip(b"\"'") in keys for pair in right.named_children
                if (key := pair.child_by_field_name("key") or pair.child_by_field_name("name"))
            ):
                raise InputContractError(f"{path}: export prepared data only")
            if target.startswith(b"module.exports.") and target.split(b".")[2] in keys:
                raise InputContractError(f"{path}: export prepared data only")
        pending.extend(node.named_children)


def row_roles(recipe: Mapping, bindings: Mapping) -> set[str]:
    family = recipe["id"]
    if family == "heatmap":
        return {"row", "column", "value"}
    if family == "editor_table":
        columns = bindings["columns"]
        names = [col["key"] for col in columns]
        if len(set(names)) != len(names):
            raise InputContractError("/bindings/columns: duplicate column key")
        if any("signals" in col and col.get("kind") != "status" for col in columns):
            raise InputContractError("/bindings/columns: signals only apply to status columns")
        if any(col.get("data_bar") and col.get("kind", "text") in {"text", "status"} for col in columns):
            raise InputContractError("/bindings/columns: data_bar requires a numeric column")
        if any("link" in col and col.get("kind", "text") != "text" for col in columns):
            raise InputContractError("/bindings/columns: link requires a text column")
        return set(names) | {col["link"]["field"] for col in columns if "field" in col.get("link", {})}
    if family == "selector_group":
        controls = bindings["controls"]
        names = set()
        required = set()
        for item in controls:
            date = item["type"] == "range-datepicker"
            if not item.get("multiple") and len(item.get("default", [])) > 1:
                raise InputContractError("/bindings/controls: single selector has multiple defaults")
            if not date and "default_to" in item:
                raise InputContractError("/bindings/controls: default_to requires a date range")
            if date:
                if not item.get("param_to") or any(k in item for k in ("field", "title_field", "options", "multiple")):
                    raise InputContractError("/bindings/controls: range-datepicker needs param_to and no options")
            else:
                if bool(item.get("field")) == bool(item.get("options")) or "param_to" in item:
                    raise InputContractError("/bindings/controls: select requires either field or options")
                if item.get("title_field") and not item.get("field"):
                    raise InputContractError("/bindings/controls: title_field requires field")
                required.update(item[k] for k in ("field", "title_field") if k in item)
            for name in (item["name"], item.get("param_to")):
                if name is None:
                    continue
                if name in names:
                    raise InputContractError("/bindings/controls: parameter names must be distinct")
                names.add(name)
        return required
    if family in {"period_series", "kpi_sparkline"}:
        return {"date", "value"}
    key = bindings.get("view", family)
    if not isinstance(key, str) or key not in recipe["row_shapes"]:
        raise InputContractError(f"/bindings/view: unsupported view for {family}")
    shape = recipe["row_shapes"][key]
    return set(shape["required"])


def _supports_sum(bindings: Mapping, contract: Mapping) -> bool:
    metric = bindings.get("metric")
    if (not isinstance(metric, Mapping) or metric.get("additive") is not True or
            not contract["table"]["totals_additive"] or contract["labels"]["unit"] == "%" or
            metric.get("value_scale") in ("fraction", "percent")):
        return False
    guid = bindings.get("row_fields", {}).get("value")
    field = next((f for f in bindings.get("fields", []) if f.get("guid") == guid), {})
    if field.get("aggregation") and str(field["aggregation"]).lower() not in {"sum", "count", "none"}:
        return False
    series = bindings.get("prepared_data", {}).get("series") or []
    return not any(isinstance(item, Mapping) and (
        item.get("unit") == "%" or item.get("format") in ("fraction", "percent")) for item in series)


def category_order(bindings: Mapping, contract: Mapping) -> str:
    view = bindings["view"]
    requested = bindings.get("category_order")
    if view == "normalized_column":
        if requested not in (None, "source"):
            raise InputContractError("/bindings/category_order: keep the ordered periods from the source")
        return "source"
    if view not in ("horizontal_bar", "bullet", "grouped_bar", "stacked_100"):
        if requested is not None:
            raise InputContractError("/bindings/category_order: choose horizontal, bullet or grouped bars")
        return "source"
    if bindings.get("sort") and requested not in (None, "source"):
        raise InputContractError("/bindings/category_order conflicts with Dataset sort")
    if requested in ("source", "label"):
        return requested
    if not requested and ("row_fields" not in bindings or bindings.get("sort")):
        return "source"
    if view in ("grouped_bar", "stacked_100") and not _supports_sum(bindings, contract):
        if requested:
            raise InputContractError("/bindings/category_order: group totals need additive amounts and metric.additive=true")
        return "label"
    return "value_desc"


def check_template_inputs(recipe: Mapping, bindings: Mapping, layout: Mapping, contract: Mapping) -> None:
    family = recipe["id"]
    extra = _RENDER_KEYS.intersection(bindings)
    metric = bindings.get("metric")
    if isinstance(metric, Mapping) and metric.get("direction", "neutral") not in _DIRECTIONS:
        raise InputContractError("/bindings/metric/direction must be higher_is_better, lower_is_better or neutral")
    if extra:
        raise InputContractError(f"/bindings/{min(extra)}: packaged renderer is fixed. Bind data in source or row_fields")
    routes = {"source", "prepared_data", "direct_source", "dataset_source", "row_fields"}.intersection(bindings)
    if bindings.get("sort") and routes and "row_fields" not in routes:
        raise InputContractError("/bindings/sort: use row_fields or set the order in the source")
    if len(routes) > 1:
        raise InputContractError("/bindings: choose one source route, got " + ", ".join(sorted(routes)))
    for route in ("source", "direct_source", "dataset_source"):
        config = bindings.get(route, {})
        if route == "direct_source" and config and bindings.get("template") and not config.get("prepare_js"):
            raise InputContractError("/bindings/direct_source/prepare_js: map sourceEvents to the template data shape")
        for slot in ("prepare_js", "sources_js"):
            if slot in config:
                _check_data_code(config[slot], f"/bindings/{route}/{slot}")
    if layout.get("group") and (len(bindings["columns"]) < 2 or bindings["columns"][0].get("kind", "text") != "text"):
        raise InputContractError("/bindings/columns: grouped table needs a leading dimension and a value")
    if layout.get("status") and not any(c.get("kind") == "status" for c in bindings["columns"]):
        raise InputContractError("/bindings/columns: select a status column")
    if layout.get("control") in {"dynamic", "range"}:
        controls = bindings["controls"]
        kind = "select" if layout["control"] == "dynamic" else "range-datepicker"
        if len(controls) != 1 or controls[0]["type"] != kind or kind == "select" and not controls[0].get("field"):
            raise InputContractError(f"/bindings/controls: expected one {kind} control for this template")
    if "calendar_window" in bindings:
        if family != "kpi_sparkline" or not _supports_sum(bindings, contract):
            raise InputContractError("/bindings/calendar_window requires kpi_sparkline and metric.additive=true")
        if not routes or "periods" in bindings:
            raise InputContractError("/bindings/calendar_window requires daily rows, separate from aggregate periods")
    date = bindings.get("date")
    if family == "period_series" and isinstance(date, Mapping):
        if "source_grain" in date:
            source = date["source_grain"]
            step = date.get("default_step", "auto") if "step_parameter" in date else date.get("granularity", source)
            if (not isinstance(source, str) or step not in SOURCE_STEPS.get(source, ())
                    or date.get("mode") == "ordinal" or bindings.get("comparison", {}).get("alignment") == "ordinal"):
                raise InputContractError("/bindings/date/source_grain requires a compatible calendar step")
            if step not in ("auto", source) and date.get("aggregation") not in _AGGREGATIONS:
                raise InputContractError("/bindings/date/aggregation is required to regroup source periods")
        if "step_parameter" in date and (
                not isinstance(date["step_parameter"], str) or not date["step_parameter"].strip()
                    or date.get("default_step", "auto") not in _STEPS
                    or date.get("aggregation") not in _AGGREGATIONS or date.get("mode") == "ordinal"):
            raise InputContractError("/bindings/date/step_parameter needs a calendar, supported default_step and aggregation")
        if type(date.get("cumulative", False)) is not bool:
            raise InputContractError("/bindings/date/cumulative must be boolean")
        needs_sum = date.get("cumulative") or date.get("aggregation") == "sum" and (
            date.get("step_parameter") or date.get("source_grain"))
        if needs_sum and not _supports_sum(bindings, contract):
            raise InputContractError("/bindings/metric/additive must be true to accumulate or re-sum values")
    if family == "selector":
        if routes:
            raise InputContractError("/bindings: static selector requires options. Use selector_group for data sources")
        return
    if "row_fields" in bindings and not (recipe.get("row_shapes") or "calendar_window" in bindings
                                         or family in {"period_series", "heatmap"}):
        raise InputContractError("/bindings/row_fields requires a row template or a KPI calendar window")
    normalized_rows = family in {"period_series", "heatmap"} and bindings.get("template") and (
        "rows" in bindings.get("prepared_data", {}))
    if not recipe.get("row_shapes") and not bindings.get("calendar_window") and "row_fields" not in bindings and not normalized_rows:
        return
    needed = row_roles(recipe, bindings)
    if family == "category_chart" and bindings.get("view") == "normalized_column" and not _supports_sum(bindings, contract):
        raise InputContractError("/bindings/metric/additive: normalized columns require additive=true and summable values")
    if "row_fields" in bindings:
        missing = needed.difference(bindings["row_fields"])
        if missing:
            raise InputContractError(f"/bindings/row_fields: missing role {min(missing)}")
        optional = {"series", "previous", "target"} if family == "period_series" else set()
        if recipe.get("row_shapes"):
            optional.update(recipe["row_shapes"][bindings.get("view", family)]["optional"])
        unknown = set(bindings["row_fields"]) - needed - optional
        if unknown:
            raise InputContractError(f"/bindings/row_fields: unexpected role {min(unknown)}")
        if family == "period_series" and "target" in bindings["row_fields"] and layout.get("series_type") != "combo":
            raise InputContractError("/bindings/row_fields/target: choose combo-time-series")
    if "prepared_data" in bindings:
        data = bindings["prepared_data"]
        if data.get("state", "ready") != "ready":
            return
        rows = data.get("rows")
        if not isinstance(rows, list):
            raise InputContractError("/bindings/prepared_data/rows: expected a list of records")
        for i, row in enumerate(rows):
            if not isinstance(row, Mapping) or not needed.issubset(row):
                raise InputContractError(f"/bindings/prepared_data/rows/{i}: required roles {', '.join(sorted(needed))}")


def template_params(bindings: Mapping[str, Any]) -> dict:
    """Native dashboard controls update chart parameters. The chart owns no duplicate switch."""
    period = bindings.get("calendar_window")
    if isinstance(period, Mapping):
        return {period.get("parameter", "as_of"): [period["as_of"]] if period.get("as_of") else []}
    date = bindings.get("date")
    if isinstance(date, Mapping) and "step_parameter" in date:
        return {date["step_parameter"]: [date.get("default_step", "auto")]}
    return {}


def control_params(controls: list[dict]) -> dict:
    params = {}
    for control in controls:
        params[control["name"]] = control.get("default", [])
        if control["type"] == "range-datepicker":
            params[control["param_to"]] = [control["default_to"]] if control.get("default_to") else []
    return params
