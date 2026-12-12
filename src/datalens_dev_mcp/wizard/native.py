"""Closed Wizard v3 extensions layered on the SDK's projection of verified fields."""
from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from datalens_dev_mcp.api.schemas import OperationRegistry, ProviderValidator, resolve

NATIVE_SETTINGS = frozenset({
    "metricComparison", "metric_comparison", "direction", "line_settings", "shapes",
    "bar_overlap", "stack_totals", "labels", "legend_position", "legendPosition",
    "chartSettings", "gradient", "layers", "filters", "axis_visibility", "formats",
    "palette", "row_count", "description",
})
WIRE_TYPES = {
    "indicator": "metric", "bar_100p": "bar100p", "column_100p": "column100p",
    "area_100p": "area100p", "flat_table": "flatTable", "pivot_table": "pivotTable",
    "combined_chart": "combined-chart",
}
DIRECTIONS = {"higher_is_better", "lower_is_better", "neutral"}
FORMATS = {"format", "precision", "unit", "prefix", "postfix", "show_rank_delimiter"}
JSON = dict[str, Any]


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
        schema = resolve(schema, registry.schemas).get("properties", {}).get(field, {})
    return resolve(schema, registry.schemas)


def _check(schema: JSON, path: str, value: Any, registry: OperationRegistry) -> None:
    target = _path(schema, path, registry)
    if not target:
        raise ValueError(f"native_feature_unavailable: wizard/{path} is not in this visualization contract")
    if isinstance(value, dict):
        closed(value, set(target.get("properties", {})), path)
    validator = ProviderValidator({"components": {"schemas": registry.schemas}, "allOf": [target]})
    error = next(validator.iter_errors(value), None)
    if error:
        suffix = "".join("/" + str(k) for k in error.absolute_path)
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
        "bar_overlap": "chartSettings.barSettings.overlap", "legendPosition": "chartSettings.legendPosition",
        "legend_position": "chartSettings.legendPosition",
    }.items():
        if field in spec:
            add(path, spec[field])
    if "shapes" in spec:
        add("shapes.settings", closed(spec["shapes"], {"settings"}, "shapes").get("settings"))
    if "labels" in spec:
        value = closed(spec["labels"], {"settings"}, "labels")
        add("labels.settings.totals", closed(value.get("settings"), {"totals"}, "labels/settings").get("totals"))
    if "chartSettings" in spec:
        chart = closed(spec["chartSettings"], {"legendPosition", "barSettings"}, "chartSettings")
        if "legendPosition" in chart:
            add("chartSettings.legendPosition", chart["legendPosition"])
        if "barSettings" in chart:
            bar = closed(chart["barSettings"], {"overlap"}, "chartSettings/barSettings")
            add("chartSettings.barSettings.overlap", bar.get("overlap"))
    if "gradient" in spec:
        if spec.get("visualization") != "line" or spec.get("measure_colors") or spec.get("roles", {}).get("colors"):
            raise ValueError("wizard/gradient: requires a line with no categorical color assignment")
        add("colors", _gradient(spec["gradient"]))
    return options


def apply_native(specification: Mapping, registry: OperationRegistry, visual: JSON,
                 *, fields: Mapping[str, JSON] | None = None, layer: bool = False) -> bool:
    """Validate a closed patch against the selected visualization, even before fields are loaded."""
    kind = visual["type"]
    options = _options(specification)
    schema = _branch(registry, kind, layer=layer)
    settings = _path(schema, "shapes.settings", registry)
    if kind in {"line", "area", "area100p"} and "interpolation" in settings.get("properties", {}):
        options.setdefault("shapes.settings", {})
        if isinstance(options["shapes.settings"], Mapping):
            options["shapes.settings"].setdefault("interpolation", "linear")
    for path, value in options.items():
        if path == "metricComparison":
            value = _comparison(value, specification, fields)
        if path == "shapes.settings":
            value = closed(value, {"lineWidth", "linecap", "linejoin", "interpolation"}, path)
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
    if kind == "combined-chart":
        for index, item in enumerate(specification.get("layers", [])):
            target = visual["layers"][index] if "layers" in visual else {"type": item["type"]}
            layer_spec = {**item, "roles": {"y": [item["y"]]} if "y" in item else {}}
            changed |= apply_native(layer_spec, registry, target, fields=fields, layer=True)
    return changed


def validate_native_change(before: JSON, after: JSON, registry: OperationRegistry, *,
                           load_fields: Any = None) -> None:
    """Validate only edited structure. An opaque future field can survive a metadata edit."""
    original = before.get("entry", before).get("data", {})
    saved = after.get("entry", after).get("data", {})
    current = original.get("visualization") or {}
    target = saved.get("visualization") or {}
    if current == target or not isinstance(target, dict):
        return

    def at(node: JSON, key: str):
        for token in key.split("."):
            if not isinstance(node, Mapping):
                return None
            node = node.get(token)
        return node

    def check(prev: JSON, proposed: JSON, *, layer: bool = False) -> None:
        schema = _branch(registry, proposed.get("type", ""), layer=layer)
        for path in ("chartSettings.legendPosition", "chartSettings.barSettings.overlap",
                     "labels.settings.totals", "metricComparison", "shapes.settings"):
            value = at(proposed, path)
            old = at(prev, path)
            if value is None or value == old:
                continue
            if path == "shapes.settings":
                if not isinstance(value, dict):
                    raise ValueError("wizard/shapes.settings: expected an object")
                changes = {k: v for k, v in value.items() if (old or {}).get(k) != v}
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
    for field in ("metricComparison", "shapes.settings.lineWidth", "shapes.settings.linecap",
                  "shapes.settings.linejoin", "shapes.settings.interpolation", "labels.settings.totals",
                  "chartSettings.barSettings.overlap", "chartSettings.legendPosition", "chartSettings.legend"):
        value = _path(schema, field, registry)
        if value:
            settings[field] = value.get("enum") or sorted(value.get("properties", {})) or value.get("type")
    return {"type": wire_type, "status": "schema_available", "settings": settings,
            "sections": sorted(schema.get("properties", {}))}
