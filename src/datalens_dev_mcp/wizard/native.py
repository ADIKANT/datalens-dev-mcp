"""Closed Wizard v3 extensions layered on the SDK's projection of verified fields."""
from __future__ import annotations

import math
import re
from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from datalens_dev_mcp.api.schemas import OperationRegistry, ProviderValidator, resolve
from datalens_dev_mcp.assets.hints import hint_text
from datalens_dev_mcp.objects.values import json_equal
from datalens_dev_mcp.wizard.roundtrip import validate_layer_ids

WIZARD_VISUALIZATIONS = frozenset({
    "area", "area_100p", "bar", "bar_100p", "column", "column_100p", "combined_chart",
    "donut", "flat_table", "funnel", "geolayer", "indicator", "line", "pie", "pivot_table",
    "scatter", "treemap",
})
NATIVE_SETTINGS = frozenset({
    "metricComparison", "metric_comparison", "direction", "line_settings", "shapes",
    "bar_overlap", "bar_mode", "bar_padding", "group_padding", "tooltip_sum", "stack_totals", "labels",
    "legend_position", "legendPosition",
    "chartSettings", "gradient", "layers", "filters", "axis_visibility", "axis_settings", "formats",
    "palette", "row_count", "description", "area_fill", "point_label_precision",
    "indicator_style", "dimension_colors", "point_size_range", "column_styles", "series_titles", "measure_dashes",
    "selected_layer_id", "expected_sources", "dimension_shapes", "additional_values", "measure_markers",
})
WIRE_TYPES = {
    "indicator": "metric", "bar_100p": "bar100p", "column_100p": "column100p",
    "area_100p": "area100p", "flat_table": "flatTable", "pivot_table": "pivotTable",
    "combined_chart": "combined-chart",
}
DIRECTIONS = {"higher_is_better", "lower_is_better", "neutral"}
FORMATS = {"format", "precision", "unit", "prefix", "postfix", "show_rank_delimiter"}
JSON = dict[str, Any]
# Named styles from the DataLens UI LineShapeType. The API schema only says "string".
_LINE_STYLES = frozenset({
    "Solid", "Dash", "Dot", "DashDot", "ShortDash", "ShortDot", "ShortDashDot",
    "ShortDashDotDot", "LongDash", "LongDashDot", "LongDashDotDot", "auto",
})


def _check_dashes(styles: Mapping, previous: Mapping | None = None, *, path="shapes.settings.mountedShapes") -> None:
    if not isinstance(styles, Mapping):
        raise TypeError(f"wizard/{path}: expected a map of series to line styles")
    for name, line in styles.items():
        if isinstance(previous, Mapping) and name in previous and line == previous[name]:
            continue
        if not isinstance(name, str) or not name.strip() or not isinstance(line, str) or line not in _LINE_STYLES:
            raise ValueError(f"wizard/{path}: named series require a supported style ({', '.join(sorted(_LINE_STYLES))})")


def _measure_shapes(spec: Mapping, fields: Mapping | None, settings: JSON, kind: str) -> dict:
    if "measure_dashes" not in spec and "measure_markers" not in spec:
        return {}
    path = "measure_dashes" if "measure_dashes" in spec else "measure_markers"
    if "measure_dashes" in spec and "mountedShapes" not in settings.get("properties", {}):
        raise ValueError("native_feature_unavailable: wizard/measure_dashes needs shapes.settings.mountedShapes")
    roles = spec.get("roles", {})
    if kind != "line" or roles.get("shapes") or roles.get("colors") or "gradient" in spec:
        raise ValueError(f"wizard/{path}: use a line with Measure Names and no split dimension or gradient")
    measures = [guid for axis in ("y", "y2") for guid in roles.get(axis, ())]
    assigned = set(measures)
    if len(assigned) < 2 or len(assigned) != len(measures):
        raise ValueError(f"wizard/{path}: assign two or more distinct y/y2 measures")
    styles = spec.get("measure_dashes", {})
    markers = spec.get("measure_markers", {})
    if "measure_dashes" in spec:
        _check_dashes(styles, path="measure_dashes")
        if set(styles) != assigned:
            raise ValueError("wizard/measure_dashes: assign each y/y2 measure once")
    if "measure_markers" in spec and (not isinstance(markers, Mapping) or not markers or set(markers) - assigned):
        raise ValueError("wizard/measure_markers: select one or more assigned y/y2 measures by GUID")
    if any(style == {} for style in markers.values()):
        raise ValueError("wizard/measure_markers: supply at least one setting per series")
    titles = spec.get("series_titles", {})
    # Unbound validation still checks the marker values. Only a bound chart is serialized.
    names = {}
    for guid in measures:
        _measure(guid, fields, path)
        title = titles.get(guid, fields[guid]["title"] if fields else guid)
        if not isinstance(title, str) or not title.strip():
            raise ValueError(f"wizard/{path}: distinct displayed measure names required")
        names[guid] = title
    if len(set(names.values())) != len(names):
        raise ValueError(f"wizard/{path}: distinct displayed measure names required")
    result = {}
    if styles:
        result["mountedShapes"] = {names[k]: v for k, v in styles.items()}
    if markers:
        result["lineSettings"] = {names[k]: {"markers": deepcopy(v)} for k, v in markers.items()}
    return result


def closed(value: Any, fields: set[str], path: str) -> JSON:
    if not isinstance(value, Mapping):
        raise TypeError(f"wizard/{path}: expected an object")
    extra = set(value) - fields
    if extra:
        raise ValueError(f"wizard/{path}/{min(extra)}: unsupported field")
    return dict(value)


def _branch(registry: OperationRegistry, kind: str, *, layer: bool = False) -> JSON:
    types = registry.schemas.get("WizardV1CombinedChartLayerSchema" if layer else "WizardV1ConfigSchema", {})
    if not layer:
        types = types.get("properties", {}).get("visualization", {})
    for branch in types.get("oneOf", []):
        candidate = resolve(branch, registry.schemas)
        field = candidate.get("properties", {}).get("type", {})
        if kind in field.get("enum", ()) or field.get("const") == kind:
            return candidate
    return {}


def _path(schema: JSON, path: str, registry: OperationRegistry) -> JSON:
    for field in path.split("."):
        node = resolve(schema, registry.schemas)
        schema = node.get("additionalProperties", {}) if field == "*" else node.get("properties", {}).get(field, {})
        if not isinstance(schema, dict):
            return {}
    return resolve(schema, registry.schemas)


def _line_fields(settings: JSON, value: JSON, registry: OperationRegistry) -> None:
    """Close the nested property maps. The parent validator checks all values once."""
    def markers(style, contract, path):
        if "markers" not in style:
            return
        supported = _path(contract, "markers", registry)
        if not supported:
            raise ValueError(f"native_feature_unavailable: wizard/{path}/markers")
        marker = closed(style["markers"], set(supported["properties"]), path + "/markers")
        if any(isinstance(v, float) and not math.isfinite(v) for v in marker.values()):
            raise ValueError(f"wizard/{path}/markers: supply a marker setting with valid values")

    markers(value, settings, "shapes.settings")
    if not isinstance(value.get("lineSettings"), dict):
        return
    line = _path(settings, "lineSettings.*", registry)
    path = "shapes.settings/lineSettings"
    for name, style in value["lineSettings"].items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"wizard/{path} requires a nonempty series name")
        if isinstance(style, dict):
            markers(style, line, path)
        closed(style, set(line.get("properties", {})), path)


def _check(schema: JSON, path: str, value: Any, registry: OperationRegistry) -> None:
    target = _path(schema, path, registry)
    if not target:
        raise ValueError(f"native_feature_unavailable: wizard/{path} is not in this visualization contract")
    if path.startswith("chartSettings.barSettings.") and isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"wizard/{path}: expected a finite percentage or auto")
    if path == "colors.settings.fill":
        value = closed(value, {"type", "opacity"}, path)
        opacity = value.get("opacity")
        if type(opacity) not in (int, float) or not 0 <= opacity <= 100:
            raise ValueError(f"wizard/{path}/opacity: expected a percentage from 0 to 100")
    if isinstance(value, dict) and not path.endswith(".settings.axisModeMap"):
        closed(value, set(target.get("properties", {})), path)
        if path == "shapes.settings":
            _line_fields(target, value, registry)
    validator = ProviderValidator({"components": {"schemas": registry.schemas}, "allOf": [target]})
    error = next(validator.iter_errors(value), None)
    if error:
        suffix = "".join("/" + str(k) for k in error.absolute_path)
        if path == "labels.settings.labelsPosition" and target.get("enum"):
            raise ValueError(f"wizard/{path}{suffix}: expected one of {', '.join(target['enum'])}")
        raise ValueError(f"wizard/{path}{suffix}: invalid {error.validator}")


def _measure(guid: str, fields: Mapping[str, JSON] | None, path: str) -> None:
    if fields is None:
        return
    field = fields.get(guid)
    if not field or str(field.get("type", "")).upper() != "MEASURE":
        raise ValueError(f"wizard/{path}: a confirmed measure is required. Aggregate dimensions first")


def _comparison(value: Any, specification: Mapping, fields: Mapping[str, JSON] | None) -> JSON:
    path = "metricComparison"
    value = closed(value, {"items", "settings"}, path)
    settings = closed(value.get("settings", {}), {
        "period", "days", "dateField", "comparisonType", "valueMode", "labelMode", "labelText",
        "position", "positiveColor", "negativeColor", "background", "arrow",
    }, path + "/settings")
    dataset = specification.get("dataset_id")
    items = value.get("items", [])
    if not isinstance(items, list) or len(items) > 1:
        raise ValueError("wizard/metricComparison/items: expected at most one comparison measure")
    for item in items:
        ref = closed(item, {"guid", "datasetId"}, path + "/items")
        if not isinstance(ref.get("guid"), str) or ref.get("datasetId") != dataset:
            raise ValueError("wizard/metricComparison/items: invalid dataset reference")
        _measure(ref["guid"], fields, path + "/items")
    roles = specification.get("roles", {})
    main = roles.get("measures", roles.get("y", []))
    if len(main) != 1:
        raise ValueError("wizard/metricComparison: expected a single main measure")
    _measure(main[0], fields, path)
    date = settings.get("dateField")
    if not items and not date:
        raise ValueError("wizard/metricComparison: specify a second measure or a dateField")
    if date is not None:
        ref = closed(date, {"guid", "datasetId"}, path + "/settings/dateField")
        if ref.get("datasetId") != dataset or not isinstance(ref.get("guid"), str):
            raise ValueError("wizard/metricComparison/settings/dateField: expected matching dataset and GUID")
        if fields is not None:
            field = fields.get(ref["guid"], {})
            if str(field.get("data_type", "")).lower() not in {"date", "datetime", "genericdatetime"}:
                raise ValueError("wizard/metricComparison/settings/dateField: date or datetime required")
    elif any(key in settings for key in ("days", "period", "comparisonType")):
        raise ValueError("wizard/metricComparison/settings/dateField: required for period comparison")
    if ("days" in settings) != (settings.get("period") == "days"):
        raise ValueError("wizard/metricComparison/settings/days: required only for period=days")
    if (settings.get("comparisonType") in ("today-week-ago", "yesterday-week-ago")
            and settings.get("period") != "day"):
        raise ValueError("wizard/metricComparison/settings/comparisonType: same weekday comparisons require period=day")
    if settings.get("labelMode") == "text" and not str(settings.get("labelText") or "").strip():
        raise ValueError("wizard/metricComparison/settings/labelText: nonempty text required")
    settings.setdefault("background", False)
    direction = specification.get("direction")
    if direction is not None and direction not in DIRECTIONS:
        raise ValueError("wizard/metricComparison: unknown metric direction")
    if direction:
        pair = {"higher_is_better": ("positive", "negative"), "lower_is_better": ("negative", "positive"),
                "neutral": ("primary", "primary")}[direction]
        for side, token in zip(("positiveColor", "negativeColor"), pair):
            settings.setdefault(side, {"type": token})
    for side in ("positiveColor", "negativeColor"):
        if side in settings:
            color = closed(settings[side], {"type", "color", "palette", "colorIndex"}, path + "/" + side)
            if color.get("type") == "custom" and not (
                color.get("color") or (color.get("palette") and "colorIndex" in color)
            ):
                raise ValueError(f"wizard/metricComparison/settings/{side}: custom color requires HEX or palette")
    return {"items": items, "settings": settings}


def _gradient(raw: Any) -> JSON:
    value = closed(raw, {"palette", "minimum", "maximum", "midpoint", "reversed"}, "gradient")
    start, end = value.get("minimum"), value.get("maximum")
    if type(value.get("reversed", False)) is not bool:
        raise ValueError("wizard/gradient/reversed: expected a boolean")
    if not isinstance(value.get("palette", "blue"), str) or not value.get("palette", "blue").strip():
        raise ValueError("wizard/gradient/palette: expected a palette ID")
    for number in (start, end, value.get("midpoint")):
        if number is not None and (type(number) not in (int, float) or not math.isfinite(number)):
            raise ValueError("wizard/gradient: expected finite numeric thresholds")
    if (start is not None or end is not None) and (
        type(start) not in (int, float) or type(end) not in (int, float) or start >= end
    ):
        raise ValueError("wizard/gradient: expected a complete increasing scale")
    middle = value.get("midpoint")
    if middle is not None and (start is None or type(middle) not in (int, float) or not start < middle < end):
        raise ValueError("wizard/gradient/midpoint: expected a value within the scale")
    settings = {
        "gradientMode": "3-point" if middle is not None else "2-point",
        "gradientPalette": value.get("palette", "blue"),
        "colorMode": "gradient", "reversed": value.get("reversed", False),
        "thresholdsMode": "auto" if start is None else "manual",
    }
    if start is not None:
        settings.update(leftThreshold=str(start), rightThreshold=str(end))
    if middle is not None:
        settings["middleThreshold"] = str(middle)
    return {"items": [{"title": "Measure Values", "type": "PSEUDO", "data_type": "float"}], "settings": settings}


def _label_selection(settings: Mapping) -> None:
    mode = settings.get("labelsDisplayMode")
    rules = settings.get("labelsSelectionRules")
    if mode == "selective":
        if (not isinstance(rules, list) or not rules or not all(isinstance(r, str) for r in rules)
                or len(set(rules)) != len(rules)):
            raise ValueError("wizard/labels/settings/labelsSelectionRules: select one or more distinct rules")
    elif "labelsSelectionRules" in settings:
        raise ValueError("wizard/labels/settings/labelsSelectionRules: requires labelsDisplayMode=selective")


def _measure_names() -> JSON:
    return {"title": "Measure Names", "type": "PSEUDO", "data_type": "string"}


def _comparison_slots(spec: Mapping, visual: JSON, options: JSON, schema: JSON, registry: OperationRegistry) -> None:
    """DataLens stacks measures in one slot. Use a separate slot per compared measure."""
    kind = visual["type"]
    roles = spec.get("roles", {})
    horizontal = kind in {"bar", "bar100p"}
    axis, category = ("x", "y") if horizontal else ("y", "x")
    measures = roles.get(axis, []) + roles.get("y2", [])
    if kind == "funnel":
        stages = visual.get("measures", {}).get("items", [])
        if len(stages) > 1 and not visual.get("dimensions", {}).get("items"):
            options["dimensions.items"] = [_measure_names()]
    elif len(set(measures)) > 1 and "off" in _path(schema, "chartSettings.tooltipSum", registry).get("enum", ()):
        options.setdefault("chartSettings.tooltipSum", "off")

    comparable = (kind in {"bar", "column"} and len(set(measures)) > 1
                  and len(roles.get(category, [])) == 1 and not roles.get("y2")
                  and not any(roles.get(key) for key in ("colors", "shapes", "segments")))
    mode = spec.get("bar_mode")
    if "bar_mode" in spec and (mode not in ("grouped", "stacked") or not comparable):
        raise ValueError("wizard/bar_mode: grouped or stacked requires bar or column with one category, "
                         "multiple measures and no separate split")
    if not comparable or mode == "stacked":
        return
    overlap = options.get("chartSettings.barSettings.overlap")
    if options.get("labels.settings.totals") == "on" or (isinstance(overlap, Mapping) and overlap.get("enabled")):
        if mode == "grouped":
            raise ValueError("wizard/bar_mode: grouped conflicts with stack totals or overlapping bars")
        return
    if category in visual:
        options[category + ".items"] = [*visual[category]["items"], _measure_names()]


_POINT_LABEL_TYPES = frozenset({"line", "area", "area100p", "bar", "bar100p", "column", "column100p", "funnel"})


def _point_labels(spec: Mapping, visual: JSON, options: JSON) -> None:
    """An array of ordinary label fields binds the first field to every series."""
    kind = visual["type"]
    axis = "measures" if kind == "funnel" else ("x" if kind in {"bar", "bar100p"} else "y")
    if "point_label_precision" in spec:
        digits = spec["point_label_precision"]
        roles = spec.get("roles") or {}
        guids = roles.get(axis, roles.get("y", []) if kind == "funnel" else []) + roles.get("y2", [])
        if (kind not in _POINT_LABEL_TYPES or type(digits) is not int or digits < 0
                or len(guids) < 2 or roles.get("labels") != guids):
            raise ValueError("wizard/point_label_precision: use a nonnegative integer with visible "
                             "labels bound to all measures in order")
    if kind not in _POINT_LABEL_TYPES:
        return
    labels = visual.get("labels", {}).get("items", [])
    if len(labels) < 2:
        return
    measures = visual.get(axis, {}).get("items", []) + visual.get("y2", {}).get("items", [])
    # A custom label binding may refer to different fields. Leave it untouched.
    if [item.get("guid") for item in labels] != [item.get("guid") for item in measures]:
        return
    point = {"title": "Measure Values", "type": "PSEUDO", "data_type": "float"}
    common = labels[0].get("formatting")
    if common and all(field.get("formatting") == common for field in labels):
        point["formatting"] = deepcopy(common)
    if "point_label_precision" in spec:
        point.setdefault("formatting", {})["precision"] = spec["point_label_precision"]
    options["labels.items"] = [point]


def _options(spec: Mapping) -> dict:
    """Accept the provider's exact nesting and the concise authoring spelling."""
    options = {}

    def add(key, value):
        if key in options:
            raise ValueError(f"wizard/{key}: supply a single spelling")
        options[key] = deepcopy(value)

    for field, path in {
        "metricComparison": "metricComparison", "metric_comparison": "metricComparison",
        "line_settings": "shapes.settings", "stack_totals": "labels.settings.totals",
        "bar_padding": "chartSettings.barSettings.barPadding", "group_padding": "chartSettings.barSettings.groupPadding",
        "bar_overlap": "chartSettings.barSettings.overlap", "legendPosition": "chartSettings.legendPosition",
        "legend_position": "chartSettings.legendPosition", "tooltip_sum": "chartSettings.tooltipSum",
    }.items():
        if field in spec:
            add(path, spec[field])
    if "shapes" in spec:
        add("shapes.settings", closed(spec["shapes"], {"settings"}, "shapes").get("settings"))
    if "labels" in spec:
        value = closed(spec["labels"], {"settings"}, "labels")
        settings = closed(value.get("settings"), {
            "totals", "overlap", "labelsDisplayMode", "labelsSelectionRules",
        }, "labels/settings")
        if not settings:
            raise ValueError("wizard/labels/settings: expected at least one setting")
        _label_selection(settings)
        for key, setting in settings.items():
            add("labels.settings." + key, setting)
    if "chartSettings" in spec:
        chart = closed(spec["chartSettings"], {"legendPosition", "barSettings", "tooltipSum"}, "chartSettings")
        if "tooltipSum" in chart:
            add("chartSettings.tooltipSum", chart["tooltipSum"])
        if "legendPosition" in chart:
            add("chartSettings.legendPosition", chart["legendPosition"])
        if "barSettings" in chart:
            bar = closed(chart["barSettings"], {"overlap", "groupPadding", "barPadding"}, "chartSettings/barSettings")
            if not bar:
                raise ValueError("wizard/chartSettings/barSettings: expected at least one setting")
            for key, value in bar.items():
                add("chartSettings.barSettings." + key, value)
    if "gradient" in spec:
        kind = spec.get("visualization")
        roles = spec.get("roles", {})
        if kind not in {"line", "column", "bar"} or spec.get("measure_colors") or roles.get("colors"):
            raise ValueError("wizard/gradient: requires a line, column or bar without categorical colors")
        colors = _gradient(spec["gradient"])
        if kind in {"column", "bar"}:
            measures = roles.get("x" if kind == "bar" else "y", [])
            if len(measures) != 1 or roles.get("y2"):
                raise ValueError("wizard/gradient: select a single numeric measure for bar coloring")
            colors["items"] = [{"datasetId": spec["dataset_id"], "guid": measures[0]}]
            colors["settings"]["fieldGuid"] = measures[0]
            colors["settings"]["nullMode"] = "ignore"
        add("colors", colors)
    return options


def hex_color(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise ValueError("wizard: expected a six-digit HEX color")
    return value


def _series_titles(spec, visual, fields, options):
    titles = spec.get("series_titles", {})
    if "series_titles" not in spec:
        return {}
    if (not isinstance(titles, Mapping) or not titles or visual["type"] not in {"bar", "column", "line", "area"}
            or not all(isinstance(v, str) and v.strip() for v in titles.values())):
        raise ValueError("wizard/series_titles: expected a measure GUID to display title mapping")
    axes = ("x",) if visual["type"] == "bar" else ("y", "y2")
    guids = [guid for axis in axes for guid in spec["roles"].get(axis, [])]
    if set(titles) - set(guids) or len(set(titles.values())) != len(titles):
        raise ValueError("wizard/series_titles: expected distinct titles for assigned measures")
    if fields:
        for guid in titles:
            _measure(guid, fields, "series_titles")
        names = {titles.get(guid, fields[guid]["title"]) for guid in guids}
        if len(names) != len(guids):
            raise ValueError("wizard/series_titles: ambiguous series titles")
        for axis in axes:
            if axis not in visual:
                continue
            projected = deepcopy(visual[axis])
            for item in projected["items"]:
                if item.get("guid") in titles:
                    item["fakeTitle"] = titles[item["guid"]]
            options[axis] = projected
    return titles


def _manual_categories(spec, fields, kind, schema, registry, options):
    """A category hidden by a filter still has its own name. Never infer it from row position."""
    additional = closed(spec.get("additional_values", {}), {"colors", "shapes"}, "additional_values")
    for role, values in additional.items():
        styles = spec.get("dimension_" + role)
        if (not isinstance(styles, Mapping) or not isinstance(values, list) or not values
                or any(not isinstance(v, str) or v not in styles for v in values) or len(set(values)) != len(values)):
            raise ValueError(f"wizard/additional_values/{role}: choose distinct names from dimension_{role}")
        key = "paletteManualValues" if role == "colors" else "manualValues"
        _check(schema, role + ".settings." + key, values, registry)
        if role == "colors" and "colors" in options:
            options["colors"]["settings"][key] = list(values)
    if "dimension_shapes" not in spec:
        return {}
    assignments = spec["dimension_shapes"]
    guids = spec.get("roles", {}).get("shapes", [])
    if (kind != "line" or not isinstance(assignments, Mapping) or not assignments or len(guids) != 1
            or fields and fields.get(guids[0], {}).get("type") != "DIMENSION" or "measure_dashes" in spec):
        raise ValueError("wizard/dimension_shapes: assign one line dimension without measure_dashes")
    styles, lines = {}, {}
    for name, setting in assignments.items():
        item = closed(setting, {"dash", "line_width", "markers"}, "dimension_shapes")
        if not isinstance(name, str) or not name.strip() or not item:
            raise ValueError("wizard/dimension_shapes: supply a category and dash, line_width or markers")
        if "dash" in item:
            styles[name] = item["dash"]
        if "line_width" in item:
            width = item["line_width"]
            if width != "auto" and (type(width) not in {int, float} or not 0 <= width < math.inf):
                raise ValueError("wizard/dimension_shapes/line_width: supply a nonnegative width or auto")
            lines[name] = {"lineWidth": width}
        if "markers" in item:
            if item["markers"] == {}:
                raise ValueError("wizard/dimension_shapes/markers: supply at least one setting")
            lines.setdefault(name, {})["markers"] = deepcopy(item["markers"])
    _check_dashes(styles, path="dimension_shapes")
    result = {"fieldGuid": guids[0]}
    if styles:
        result["mountedShapes"] = styles
    if lines:
        result["lineSettings"] = lines
    if "shapes" in additional:
        result["manualValues"] = list(additional["shapes"])
    return result


def _style_options(spec, visual, fields, options):
    titles = _series_titles(spec, visual, fields, options)
    if "indicator_style" in spec:
        style = closed(spec["indicator_style"], {"size", "color"}, "indicator_style")
        if visual["type"] != "metric" or not style:
            raise ValueError("wizard/indicator_style: expected settings for an indicator")
        if "color" in style:
            options["chartSettings.metricFontColor"] = hex_color(style["color"])
        if "size" in style:
            options["chartSettings.metricFontSize"] = style["size"]
    roles = spec.get("roles", {})
    if visual["type"] == "metric" and fields:
        ids = roles.get("measures", roles.get("y", []))
        if len(ids) == 1 and fields[ids[0]].get("data_type") == "markup":
            options["isMarkup"] = True
    if "gradient" in spec and visual["type"] in {"bar", "column"}:
        _measure(options["colors"]["items"][0]["guid"], fields, "gradient")
    if "dimension_colors" in spec:
        assigned, keys = spec["dimension_colors"], roles.get("colors", [])
        if not isinstance(assigned, Mapping) or not assigned or len(keys) != 1 or spec.get("measure_colors"):
            raise ValueError("wizard/dimension_colors: supply a value map and exactly one color dimension")
        guid = keys[0]
        if fields and fields.get(guid, {}).get("type") != "DIMENSION":
            raise ValueError("wizard/dimension_colors: not a dimension")
        if not all(isinstance(k, str) and k.strip() for k in assigned):
            raise ValueError("wizard/dimension_colors: expected nonempty category names")
        colors = deepcopy(visual.get("colors", {}))
        colors.setdefault("settings", {}).update(
            colorMode="palette", coloredByMeasure=False, fieldGuid=guid,
            mountedColors={key: hex_color(value) for key, value in assigned.items()},
        )
        if fields:
            options["colors"] = colors
    palette = spec.get("measure_colors")
    if isinstance(palette, Mapping) and palette:
        if roles.get("colors") or "gradient" in spec:
            raise ValueError("wizard/measure_colors: competing color assignments")
        for guid, color in palette.items():
            if len(palette) == 1:
                hex_color(color)
            _measure(guid, fields, "measure_colors")
        if fields:
            # The v3 palette for Measure Names is keyed by displayed values. The SDK
            # emits field IDs for multiple measures, which silently uses default colors.
            named = {titles.get(guid, fields[guid]["title"]): color for guid, color in palette.items()}
            if len(named) != len(palette):
                raise ValueError("wizard/measure_colors: ambiguous series titles")
            options["colors"] = {
                "items": [_measure_names()],
                "settings": {"colorMode": "palette", "mountedColors": named},
            }
    styles = spec.get("column_styles", {})
    if not isinstance(styles, Mapping) or not all(isinstance(row, Mapping) for row in styles.values()):
        raise ValueError("wizard/column_styles: expected a column mapping")
    hints = {guid: hint_text(row["hint"]) for guid, row in styles.items() if "hint" in row}
    if fields and hints:
        columns = deepcopy(visual["columns"])
        for item in columns["items"]:
            if item.get("guid") in hints:
                item["hintSettings"] = {"enabled": True, "text": hints[item["guid"]]}
        options["columns"] = columns


def _axis_options(spec: Mapping, visual: JSON, dataset_fields: Mapping | None) -> dict:
    """Format scale ticks independently of point labels and unrounded source values."""
    axes = closed(spec.get("axis_settings", {}), {"x", "y", "y2"}, "axis_settings")
    options = {}
    for axis, settings in axes.items():
        path = f"axis_settings/{axis}"
        fields = {"title", "precision", "postfix", "limits", "date_format", "labels_view", "mode"}
        style = closed(settings, fields, path)
        if not style or not spec["roles"].get(axis):
            raise ValueError(f"wizard/{path}: settings require an assigned axis")
        prefix = axis + ".settings."
        for key in ("title", "date_format", "postfix"):
            if key in style and (not isinstance(style[key], str) or not style[key].strip()):
                raise ValueError(f"wizard/{path}/{key}: expected nonempty text")
        if "mode" in style:
            guids = spec["roles"][axis]
            if len(guids) != 1 or ("limits" in style and style["mode"] == "discrete"):
                raise ValueError(f"wizard/{path}/mode: use one assigned field and continuous numeric limits")
            guid = guids[0]
            options[prefix + "axisModeMap"] = {guid: style["mode"]}
            if "date_format" in style and dataset_fields:
                data_type = dataset_fields.get(guid, {}).get("data_type", "")
                if str(data_type).lower() not in {"date", "datetime", "genericdatetime"}:
                    raise ValueError(f"wizard/{path}/date_format: expected a date or datetime field")
                if style["mode"] == "discrete":
                    # Discrete ticks use the field format. Continuous ticks use the scale.
                    items = deepcopy(visual[axis]["items"])
                    if len(items) != 1 or items[0].get("guid") != guid:
                        raise ValueError(f"wizard/{path}/mode: axis field mismatch")
                    items[0]["format"] = style["date_format"]
                    options[axis + ".items"] = items
        if "labels_view" in style:
            options[prefix + "labelsView"] = style["labels_view"]
        if "title" in style:
            options[prefix + "title"] = "manual"
            options[prefix + "titleValue"] = style["title"]
        if "date_format" in style:
            if set(style) & {"limits", "precision", "postfix"}:
                raise ValueError(f"wizard/{path}: date labels conflict with numeric settings")
            options[prefix + "axisFormatMode"] = "manual"
            options[prefix + "axisLabelDateFormat"] = style["date_format"]
        if "precision" in style or "postfix" in style:
            if type(style.get("precision")) is not int or style["precision"] < 0:
                raise ValueError(f"wizard/{path}/precision: expected a nonnegative integer")
            numbers = {"format": "number", "showRankDelimiter": True, "precision": style["precision"]}
            if "postfix" in style:
                numbers["postfix"] = style["postfix"]
            options[prefix + "axisFormatMode"] = "manual"
            options[prefix + "axisLabelFormatting"] = numbers
        if "limits" in style:
            pair = style["limits"]
            if (not isinstance(pair, list) or len(pair) != 2
                    or any(type(n) not in {int, float} or not -math.inf < n < math.inf for n in pair)
                    or pair[0] >= pair[1]):
                raise ValueError(f"wizard/{path}/limits: expected two increasing finite numbers")
            options[prefix + "scale"] = "manual"
            options[prefix + "scaleValue"] = [str(n) for n in pair]
    return options


def apply_native(specification: Mapping, registry: OperationRegistry, visual: JSON,
                 *, fields: Mapping[str, JSON] | None = None, layer: bool = False) -> bool:
    """Validate a closed patch against the selected visualization, even before fields are loaded."""
    kind = visual["type"]
    options = _options(specification)
    schema = _branch(registry, kind, layer=layer)
    if not layer:
        _style_options(specification, visual, fields, options)
        options.update(_axis_options(specification, visual, fields))
        _comparison_slots(specification, visual, options, schema, registry)
        _point_labels(specification, visual, options)
    # Apply after a full colors section, so a palette cannot replace the fill.
    if "area_fill" in specification:
        options["colors.settings.fill"] = deepcopy(specification["area_fill"])
    settings = _path(schema, "shapes.settings", registry)
    if kind in {"line", "area", "area100p"} and "interpolation" in settings.get("properties", {}):
        options.setdefault("shapes.settings", {})
        if isinstance(options["shapes.settings"], Mapping):
            options["shapes.settings"].setdefault("interpolation", "linear")
    mounted = _measure_shapes(specification, fields, settings, kind)
    categories = _manual_categories(specification, fields, kind, schema, registry, options)
    if categories:
        options.setdefault("shapes.settings", {})
    if mounted:
        options["shapes.items"] = [_measure_names()]
        options.setdefault("shapes.settings", {})
    for path, value in options.items():
        if path == "metricComparison":
            value = _comparison(value, specification, fields)
        if path == "shapes.settings":
            value = closed(value, {"lineWidth", "linecap", "linejoin", "interpolation", "markers"}, path)
            value.update(categories)
            value.update(mounted)
            unsupported = set(value) - set(settings.get("properties", {}))
            if unsupported:
                raise ValueError(f"native_feature_unavailable: wizard/{path}/{min(unsupported)}")
            width = value.get("lineWidth", "auto")
            if width != "auto" and (type(width) not in (int, float) or width < 0):
                raise ValueError("wizard/shapes/settings/lineWidth: expected a nonnegative width or auto")
        if path == "labels.settings.totals" and value == "on":
            if specification.get("presentation", {}).get("table", {}).get("totals_additive") is False:
                raise ValueError("wizard/labels/settings/totals: non-additive measure")
            if fields:
                roles = specification.get("roles", {})
                measures = roles.get("x" if kind == "bar" else "y", [])
                for guid in measures:
                    field = fields.get(guid, {})
                    if str(field.get("aggregation", "")).lower() not in {"sum", "count"}:
                        raise ValueError("wizard/labels/settings/totals: additive measure required")
        _check(schema, path, value, registry)
        parent = visual
        *ancestors, key = path.split(".")
        for name in ancestors:
            parent = parent.setdefault(name, {})
        if path == "shapes.settings":
            parent[key] = {**parent.get(key, {}), **value}
        else:
            parent[key] = value
    changed = bool(options)
    # SDK 3.4 emits a placeholder even when the installation has no comparison section.
    # Use the raw converter for this projection so the builder cannot reinsert it.
    if visual.get("metricComparison") == {"items": []} and _metric_without_comparison(visual, registry):
        del visual["metricComparison"]
        changed = True
    if kind == "combined-chart":
        for index, item in enumerate(specification.get("layers", [])):
            target = visual["layers"][index] if "layers" in visual else {"type": item["type"]}
            layer_spec = {**item, "roles": {"y": [item["y"]]} if "y" in item else {}}
            changed |= apply_native(layer_spec, registry, target, fields=fields, layer=True)
    return changed


def _metric_without_comparison(visual: JSON, registry: OperationRegistry) -> bool:
    if visual.get("type") != "metric":
        return False
    measures = visual.get("measures")
    items = measures.get("items") if isinstance(measures, dict) else None
    schema = _branch(registry, "metric")
    return (isinstance(items, list) and len(items) == 1 and bool(schema)
            and "metricComparison" not in schema.get("properties", {}))


def compare_metric_default(actual: JSON, expected: JSON, registry: OperationRegistry) -> tuple[list[JSON], list[JSON]]:
    """Compare only the SDK placeholder on private copies. Other fields use normal readback checks."""
    path = ""
    keys = ("entry", "data", "visualization") if "entry" in expected else ("data", "visualization")
    for key in keys:
        actual, expected = actual.get(key), expected.get(key)
        if not isinstance(actual, dict) or not isinstance(expected, dict):
            return [], []
        path += "/" + key
    field = "metricComparison"
    empty = {"items": []}
    if (actual.get("type") != "metric" or expected.get(field, empty) != empty
            or not _metric_without_comparison(expected, registry)):
        return [], []
    path += "/" + field
    if field in actual and actual[field] != empty:
        # Subset matching alone would accept unexpected settings alongside items=[].
        expected.pop(field, None)
        return [], [{"path": path, "expected": empty, "observed": "unexpected_comparison",
                     "classification": "content_mismatch"}]
    if field in expected and field not in actual:
        return [{"path": path, "expected": expected.pop(field), "observed": None,
                 "classification": "omitted_empty_metric_comparison",
                 "next_action": "Keep the saved metric. The installation omits the empty SDK comparison."}], []
    return [], []


def _check_mode_update(
    axis: str, previous: Mapping, proposed: Mapping, schema: JSON, registry: OperationRegistry,
) -> None:
    """Validate new field bindings while retaining untouched provider extensions."""
    current = proposed.get(axis)
    settings = current.get("settings") if isinstance(current, Mapping) else None
    if not isinstance(settings, Mapping) or "axisModeMap" not in settings:
        return
    path = axis + ".settings.axisModeMap"
    old = previous.get(axis) if previous.get("type") == proposed.get("type") else None
    before = old.get("settings") if isinstance(old, Mapping) else None
    modes = settings["axisModeMap"]
    prior = before.get("axisModeMap", object()) if isinstance(before, Mapping) else object()
    if modes == prior:
        return
    if not isinstance(modes, Mapping):
        raise TypeError(f"wizard/{path}: expected an axis field map")
    known = prior if isinstance(prior, Mapping) else {}
    changed = {k: v for k, v in modes.items() if k not in known or known[k] != v}
    assigned = {item.get("guid") for item in (current.get("items") or []) if isinstance(item, Mapping)}
    if changed.keys() - assigned:
        raise ValueError(f"wizard/{path}: select a field assigned to the axis")
    _check(schema, path, changed, registry)


def _line_changes(current, previous):
    """Validate new series settings without reinterpreting untouched vendor extensions."""
    if not isinstance(current, dict) or not isinstance(previous, dict):
        return current
    edits = {}
    for key, value in current.items():
        if key in previous and json_equal(value, previous[key]):
            continue
        edit = _line_changes(value, previous.get(key))
        if edit != {} or not isinstance(previous.get(key), dict):
            edits[key] = edit
    return edits


def validate_native_change(before: JSON, after: JSON, registry: OperationRegistry, *,
                           load_fields: Any = None) -> None:
    """Validate only edited structure. An opaque future field can survive a metadata edit."""
    original = before.get("entry", before).get("data", {})
    saved = after.get("entry", after).get("data", {})
    current = original.get("visualization") or {}
    target = saved.get("visualization") or {}

    def at(node: JSON, key: str):
        for token in key.split("."):
            if not isinstance(node, Mapping):
                return None
            node = node.get(token)
        return node

    datasets = at(saved, "sources.datasetsIds")
    rebound = datasets != at(original, "sources.datasetsIds")
    if not isinstance(target, dict) or (not rebound and json_equal(current, target)):
        return
    if any(at(current, key) != at(target, key) for key in ("type", "layers", "selectedLayerId")):
        validate_layer_ids(target)

    def check(prev: JSON, proposed: JSON, *, layer: bool = False) -> None:
        schema = _branch(registry, proposed.get("type", ""), layer=layer)
        # A sort can still point at the old dataset after replacing both axes.
        # Inspect documented sections only. Preserve opaque provider extensions.
        if isinstance(datasets, list):
            for section in schema.get("properties", {}):
                items = at(proposed, section + ".items")
                if not isinstance(items, list) or (not rebound and items == at(prev, section + ".items")):
                    continue
                for index, item in enumerate(items):
                    source = at(item, "datasetId")
                    if source and source not in datasets:
                        raise ValueError(
                            f"wizard/{section}/items/{index}/datasetId: dataset missing from sources.datasetsIds"
                        )
        # Validate explicit values (including null) only when newly assigned.
        # An untouched extension can survive edits to a neighboring setting.
        for path in ("chartSettings.barSettings.groupPadding", "chartSettings.barSettings.barPadding",
                     "colors.settings.fill", "chartSettings.tooltipSum", "labels.settings.labelsPosition", "x.settings.labelsView",
                     "y.settings.labelsView", "y2.settings.labelsView"):
            parent, key = path.rsplit(".", 1)
            settings, previous = at(proposed, parent), at(prev, parent)
            if isinstance(settings, Mapping) and key in settings and (
                proposed.get("type") != prev.get("type") or not isinstance(previous, Mapping)
                or key not in previous or not json_equal(previous[key], settings[key])
            ):
                _check(schema, path, settings[key], registry)
        for axis in ("x", "y", "y2"):
            _check_mode_update(axis, prev, proposed, schema, registry)
        selection = ("labels.settings.labelsDisplayMode", "labels.settings.labelsSelectionRules")
        if any(at(proposed, key) != at(prev, key) for key in selection):
            _label_selection(at(proposed, "labels.settings") or {})
        for path in ("chartSettings.legendPosition", "chartSettings.barSettings.overlap",
                     *selection, "labels.settings.overlap", "labels.settings.totals", "metricComparison", "shapes.settings"):
            value = at(proposed, path)
            old = at(prev, path)
            if value is None or (json_equal(value, old) and not (rebound and path == "metricComparison")):
                continue
            if path == "shapes.settings":
                if not isinstance(value, dict):
                    raise ValueError("wizard/shapes.settings: expected an object")
                prior = old if isinstance(old, Mapping) else {}
                changes = {k: v for k, v in value.items() if k not in prior or not json_equal(prior[k], v)}
                if "mountedShapes" in changes:
                    _check_dashes(changes["mountedShapes"], prior.get("mountedShapes"))
                for key in ("lineSettings", "markers"):
                    if key in changes:
                        changes[key] = _line_changes(changes[key], prior.get(key))
                if "commonLineSettings" in changes:
                    raise ValueError("wizard/shapes.settings: edit the current fields instead of commonLineSettings")
                value = changes
            if path == "metricComparison":
                measures = at(proposed, "measures.items") or []
                if not measures or not isinstance(measures[0], Mapping):
                    raise ValueError("wizard/metricComparison: main measure required")
                dataset = measures[0].get("datasetId")
                if not dataset or dataset not in (at(saved, "sources.datasetsIds") or []):
                    raise ValueError("wizard/metricComparison: dataset reference mismatch")
                fields = load_fields(dataset) if load_fields else None
                spec = {"dataset_id": dataset, "roles": {"measures": [measures[0]["guid"]]}}
                _comparison(value, spec, fields)
            _check(schema, path, value, registry)
        if not layer and proposed.get("type") == "combined-chart":
            old_layers = {at(item, "layerSettings.id"): item for item in prev.get("layers", [])}
            for item in proposed.get("layers", []):
                check(old_layers.get(at(item, "layerSettings.id"), {}), item, layer=True)

    check(current, target)


def wizard_features(kind: str, registry: OperationRegistry) -> JSON:
    wire_type = WIRE_TYPES.get(kind, kind)
    schema = _branch(registry, wire_type)
    if not schema:
        return {"type": kind, "status": "not_in_schema"}
    settings = {}
    for field in ("metricComparison", "metricComparison.settings.comparisonType", "metricComparison.settings.period",
                  "metricComparison.settings.days", "metricComparison.settings.valueMode",
                  "colors.settings.fill", "colors.settings.fill.type", "shapes.settings.lineWidth", "shapes.settings.linecap",
                  "shapes.settings.linejoin", "shapes.settings.interpolation", "shapes.settings.mountedShapes",
                  "shapes.settings.markers", "shapes.settings.lineSettings", "shapes.settings.lineSettings.*.markers",
                  "shapes.settings.manualValues",
                  "colors.settings.paletteManualValues",
                  "x.settings.axisModeMap", "y.settings.axisModeMap", "y2.settings.axisModeMap",
                  "x.settings.labelsView", "y.settings.labelsView", "y2.settings.labelsView", "labels.settings.totals",
                  "labels.settings.labelsPosition", "labels.settings.overlap",
                  "labels.settings.labelsDisplayMode", "labels.settings.labelsSelectionRules",
                  "chartSettings.barSettings.barPadding", "chartSettings.barSettings.groupPadding",
                  "chartSettings.barSettings.overlap", "chartSettings.legendPosition", "chartSettings.legend",
                  "chartSettings.tooltipSum",
                  "x.settings.axisLabelFormatting", "y.settings.axisLabelFormatting", "y2.settings.axisLabelFormatting"):
        value = _path(schema, field, registry)
        if value:
            mapping = value.get("additionalProperties")
            settings[field] = (value.get("enum") or value.get("items", {}).get("enum")
                               or (mapping.get("enum") if isinstance(mapping, Mapping) else None)
                               or sorted(value.get("properties", {})) or value.get("type") or deepcopy(value.get("anyOf")))
    result = {"type": wire_type, "status": "schema_available", "settings": settings,
              "sections": sorted(schema.get("properties", {}))}
    if "shapes.settings.mountedShapes" in settings:
        result["measure_dashes"] = sorted(_LINE_STYLES)
    if "shapes.settings.lineSettings.*.markers" in settings:
        result["measure_markers"] = deepcopy(_path(schema, "shapes.settings.lineSettings.*.markers", registry)["properties"])
    if wire_type in {"bar", "column"}:
        result["bar_mode"] = ["grouped", "stacked"]
    if wire_type in _POINT_LABEL_TYPES and "labels" in result["sections"]:
        result["point_label_precision"] = "nonnegative integer for shared Measure Values labels"
    return result
