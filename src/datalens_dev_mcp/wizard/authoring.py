from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from datalens_sdk import Dataset, WizardLocalField

from datalens_dev_mcp.api.sdk_adapter import SDK_VERSION, WIZARD_VARIANTS
from datalens_dev_mcp.authoring.colors import series_colors, wizard_colors
from datalens_dev_mcp.authoring.profiles import get_authoring_defaults
from datalens_dev_mcp.authoring.series import SERIES_CHARTS, measure_axis, series_legend
from datalens_dev_mcp.dataset.contracts import (
    TECHNICAL_MEASURES,
    formula_references,
    validate_visualization_fields,
)
from datalens_dev_mcp.dataset.system_parameters import SYSTEM_PARAMETERS, UNKNOWN, reserved
from datalens_dev_mcp.wizard.native import FORMATS, NATIVE_SETTINGS, apply_native, closed, hex_color
from datalens_dev_mcp.wizard.roundtrip import project_layers, project_sources


def wizard_builder(client: Any, dataset: Dataset, specification: Mapping[str, Any], *, name: str, location: Any) -> Any:
    """Configure the official builder using GUIDs resolved from Dataset readback.

    Returning a builder is local work; only its caller may invoke build().
    Role names are deliberately not arbitrary SDK method names.
    """
    if {"layers", "selected_layer_id", "expected_sources"}.intersection(specification):
        return prepare_wizard_create(client, dataset, specification, name=name, location=location)[0]
    specification, profile = resolve_wizard_presentation(specification)
    return _configure_wizard(client, dataset, _slice_roles(specification), profile, name=name, location=location)


def _slice_roles(specification: Mapping) -> Mapping:
    """A single category in both slots produces a repeated legend label on v3."""
    roles = specification.get("roles")
    if specification.get("visualization") not in {"pie", "donut"} or not isinstance(roles, dict):
        return specification
    if "x" in roles and "dimensions" in roles:
        return specification  # Preserve the normal conflicting-role diagnostic.
    key = "dimensions" if "dimensions" in roles else "x"
    slices = roles.get(key)
    if isinstance(slices, list) and len(slices) == 1 and slices == roles.get("colors"):
        return {**specification, "roles": {role: ids for role, ids in roles.items() if role != key}}
    return specification


def _local_fields(dataset, specification):
    """Bind each expression to existing columns or earlier chart fields, never to a source write."""
    entries = specification.get("local_fields", [])
    if not isinstance(entries, list):
        raise TypeError("wizard/local_fields: expected an array")
    schema = dataset.result_schema if dataset is not None else ()
    titles = {f.get("title") or f.get("name") for f in schema}
    guids = {f["guid"] for f in schema}
    keys = {"guid", "title", "type", "data_type", "formula"}
    handles = {}
    for index, entry in enumerate(entries):
        path = f"local_fields/{index}"
        item = closed(entry, keys, path)
        if any(not isinstance(item.get(k), str) or not item[k].strip() for k in keys):
            raise ValueError(f"wizard/{path}: expected guid, title, type, data_type and formula")
        title, guid = item["title"], item["guid"]
        if (title in titles or guid in guids or title in guids or guid in titles
                or {title.lower(), guid.lower()} & TECHNICAL_MEASURES):
            raise ValueError(f"wizard/{path}: duplicate or reserved title or GUID")
        refs = set(formula_references(item["formula"])) - SYSTEM_PARAMETERS
        if any(map(reserved, refs)):
            raise ValueError(f"wizard/{path}/formula: {UNKNOWN}")
        if dataset is not None and refs - titles:
            raise ValueError(f"wizard/{path}/formula: unknown or forward field reference")
        point = item["type"] == "DIMENSION" and item["data_type"] == "geopoint"
        if not point and item["data_type"] not in {"integer", "float", "string", "date", "genericdatetime", "boolean", "markup"}:
            raise ValueError(f"wizard/{path}/data_type: unsupported formula result")
        factory = {"MEASURE": WizardLocalField.measure, "DIMENSION": WizardLocalField.dimension}.get(item["type"])
        if not factory:
            raise ValueError(f"wizard/{path}/type: expected MEASURE or DIMENSION")
        handles[guid] = factory(guid=guid, title=title, formula=item["formula"], cast=item["data_type"])
        titles.add(title)
        guids.add(guid)
    return handles


def validate_unbound_wizard(spec: Mapping) -> None:
    """Check draft structure before a dataset reference is resolved by the write backend."""
    _local_fields(None, spec)
    _configure_layers(None, None, spec)
    project_layers(spec)
    project_sources(spec)
    _style_builder(None, spec, None)


def _style_builder(builder, spec, lookup):
    if "point_size_range" in spec:
        radii = closed(spec["point_size_range"], {"minimum", "maximum"}, "point_size_range")
        lower, upper = radii.get("minimum"), radii.get("maximum")
        if (spec["visualization"] != "scatter" or not spec["roles"].get("size")
                or not all(type(n) in {int, float} for n in (lower, upper)) or not 0 < lower < upper < float("inf")):
            raise ValueError("wizard/point_size_range: expected increasing positive radii on a sized scatter")
        if builder is not None:
            builder.point_size_range(min_radius=lower, max_radius=upper)
    columns = spec.get("column_styles", {})
    if not isinstance(columns, Mapping) or (columns and spec["visualization"] != "flat_table"):
        raise ValueError("wizard/column_styles: expected a flat_table column mapping")
    for guid, raw in columns.items():
        if guid not in spec["roles"].get("columns", []):
            raise ValueError("wizard/column_styles: column is not present in table")
        style = closed(raw, {"bars", "hint"}, "column_styles")
        if not style:
            raise ValueError("wizard/column_styles: empty column style")
        if "hint" in style and (not isinstance(style["hint"], str) or not style["hint"].strip()):
            raise ValueError("wizard/column_styles/hint: expected a nonempty string")
        if "bars" in style:
            field = lookup(guid) if lookup else None
            if field is not None and field.type != "MEASURE":
                raise ValueError("wizard/column_styles/bars: expected a measure")
            bars = dict(closed(style["bars"], {"color", "positive", "negative", "show_labels"}, "column_styles/bars"))
            show_labels = bars.pop("show_labels", True)
            if type(show_labels) is not bool:
                raise ValueError("wizard/column_styles/bars/show_labels: expected a boolean")
            if set(bars) == {"color"}:
                settings = {"color": hex_color(bars["color"])}
            elif set(bars) == {"positive", "negative"}:
                settings = {"color_type": "two-color", "color_positive": hex_color(bars["positive"]),
                            "color_negative": hex_color(bars["negative"])}
            else:
                raise ValueError("wizard/column_styles/bars: supply color or both positive and negative")
            if builder is not None:
                builder.column_bars(field, show_labels=show_labels, **settings)


def _format_roles_only(visualization, registry) -> bool:
    # The v3 SDK decorates display slots. A filter or sort still needs field validation.
    # Layers can own visible fields outside roles and have their own projection.
    return (visualization not in {"combined_chart", "geolayer"} and registry is not None
            and registry.metadata.get("api_version") == "3")


def _layer_format_guids(spec):
    """Only explicit formats extend to v3 layer measures. Preserve unstyled layers."""
    requested = spec.get("formats")
    if not isinstance(requested, Mapping) or not requested:
        return set()
    slots = {"combined_chart": ("y", "y2"), "geolayer": ("size", "color", "tooltips", "labels")}
    visible = set()
    for layer in spec["layers"]:
        for key in slots[spec["visualization"]]:
            field = layer.get(key)
            if field is not None:
                visible.update(field if isinstance(field, list) else [field])
    return visible.intersection(requested)


def _configure_wizard(client, dataset, specification, profile, *, name, location, registry=None):
    visualization = str(specification.get("visualization") or "")
    if visualization not in WIZARD_VARIANTS:
        raise ValueError(f"unsupported Wizard visualization: {visualization}")
    allowed = {
        "dataset_id",
        "visualization",
        "roles",
        "local_fields",
        "title",
        "title_mode",
        "table",
        "sort",
        "column_titles",
        "grid",
        "legend",
        "labels_position",
        "subtotals",
        "family", "project_root", "presentation", "grid_reason", "measure_colors",
    }
    allowed.update(NATIVE_SETTINGS)
    if set(specification) - allowed:
        raise ValueError(f"unsupported Wizard settings: {sorted(set(specification) - allowed)}")
    roles = specification.get("roles", {})
    if not isinstance(roles, dict) or (not roles and visualization != "geolayer"):
        raise ValueError("wizard.roles must contain explicit field GUID assignments")
    placed = [guid for guids in roles.values() if isinstance(guids, list) for guid in guids]
    used_guids = [*placed, *(order["field_guid"] for order in specification.get("sort", [])),
                  *(item["field_guid"] for item in specification.get("filters", []))]
    local = _local_fields(dataset, specification)
    schema = [*dataset.result_schema, *specification.get("local_fields", [])]

    def lookup(guid):
        return local[guid] if guid in local else dataset.fields.by_guid(guid)

    report = validate_visualization_fields(schema, used_guids)
    if not report["ok"]:
        raise ValueError(report["issues"][0]["message"])
    builder = getattr(client.create.wizard_chart, visualization)(name=name, location=location).dataset(dataset)
    for handle in local.values():
        _setter(builder, "add_local_field")(handle)
    for role, guids in roles.items():
        if role not in {"x", "y", "y2", "columns", "rows", "measures", "colors", "labels", "size",
                        "shapes", "points", "dimensions", "segments"}:
            raise ValueError(f"unsupported Wizard field role: {role}")
        target = role
        if role == "dimensions" and visualization in {"pie", "donut", "funnel", "treemap"}:
            target = "x"
        if role == "measures" and visualization in {"indicator", "pie", "donut", "funnel", "treemap"}:
            target = "y"
        if role == "colors":
            measure = any(field["guid"] in guids and field.get("type") == "MEASURE" for field in schema)
            target = "color_by_measure" if measure else "color_by_dimension"
        elif role == "shapes":
            target = "shape_by_dimension"
        method = getattr(builder, target, None)
        if not callable(method) or not isinstance(guids, list) or not guids or (target != role and target in roles):
            raise ValueError(f"{visualization} requires a supported nonempty field role: {role}")
        resolved = []
        for guid in guids:
            if not isinstance(guid, str) or guid.lower() in TECHNICAL_MEASURES:
                raise ValueError("Wizard field roles require Dataset GUIDs, not technical measures")
            resolved.append(lookup(guid))
        if role in {"colors", "shapes"}:
            if len(resolved) != 1:
                raise ValueError(f"wizard/roles/{role}: expected exactly one field")
            method(resolved[0])
        else:
            method(resolved)
    _configure_layers(builder, lookup, specification)
    _configure_filters(builder, lookup, specification)
    if "description" in specification:
        _setter(builder, "description")(specification["description"])
    if "palette" in specification:
        _setter(builder, "palette")(id=specification["palette"])
    for axis, visibility in specification.get("axis_visibility", {}).items():
        if axis not in {"x", "y", "y2"} or visibility not in {"show", "hide"}:
            raise ValueError("wizard/axis_visibility: expected show or hide for x/y/y2")
        _setter(builder, "axis_visibility")(axis, mode=visibility)
    if specification.get("title") or "title_mode" in specification:
        mode = specification.get("title_mode", "show")
        if mode not in {"show", "hide"}:
            raise ValueError("title_mode must be show or hide")
        if visualization == "indicator":
            builder.measure_title_mode(mode="hide" if mode == "hide" else "by-field")
        else:
            _setter(builder, "chart_title")(text=str(specification.get("title") or ""), mode=mode)
    for order in specification.get("sort", []):
        if order.get("direction") not in {"asc", "desc"}:
            raise ValueError("sort direction must be asc or desc")
        _setter(builder, "add_sort")(lookup(order["field_guid"]), direction=order["direction"])
    table = specification.get("table")
    if table is not None:
        if visualization not in {"flat_table", "pivot_table"} or not isinstance(table, dict):
            raise ValueError("table settings require flat_table or pivot_table")
        if set(table) - {"pagination", "page_size", "totals", "size", "freeze_columns"}:
            raise ValueError("unsupported native table setting")
        page_size = table.get("page_size", 100)
        if type(page_size) is not int or page_size < 1:
            raise ValueError("page_size must be a positive integer")
        builder.pagination(enabled=bool(table.get("pagination", True)), limit=page_size)
        if visualization == "flat_table":
            builder.totals(enabled=bool(table.get("totals", False)))
        elif "totals" in table:
            raise ValueError("pivot totals are per-dimension subtotals, not flat table totals")
        size = table.get("size", "m")
        if size not in {"s", "m", "l"}:
            raise ValueError("table size must be s, m or l")
        builder.table_size(size=size)
        if "freeze_columns" in table:
            count = table["freeze_columns"]
            if type(count) is not int or count < 0:
                raise ValueError("freeze_columns must be a nonnegative integer")
            builder.freeze_columns(count=count)
    for guid in specification.get("subtotals", []):
        if visualization != "pivot_table" or guid not in roles.get("rows", []) + roles.get("columns", []):
            raise ValueError("subtotals require a pivot row or column field")
        builder.subtotals(lookup(guid), enabled=True)
    for guid, title in specification.get("column_titles", {}).items():
        if visualization != "flat_table":
            raise ValueError("column_titles require flat_table")
        builder.column_title(lookup(guid), title=str(title))
    for axis, enabled in specification.get("grid", {}).items():
        if axis not in {"x", "y", "y2"} or type(enabled) is not bool or not callable(getattr(builder, "grid", None)):
            raise ValueError("grid requires a supported x/y/y2 axis and boolean value")
        builder.grid(axis, enabled=enabled)
    if "legend" in specification:
        if specification["legend"] not in {"show", "hide"}:
            raise ValueError("legend must be show or hide")
        _setter(builder, "legend")(mode=specification["legend"])
    if "labels_position" in specification:
        if specification["labels_position"] not in {"inside", "outside", "auto"}:
            raise ValueError("labels_position must be inside, outside or auto")
        _setter(builder, "labels_position")(mode=specification["labels_position"])
    labels = profile["values"]["labels"]
    format_guids = set(placed if _format_roles_only(visualization, registry) else used_guids)
    if (visualization in {"combined_chart", "geolayer"} and registry is not None
            and registry.metadata.get("api_version") == "3"):
        format_guids = set(placed) | _layer_format_guids(specification)
    formats = specification.get("formats", {})
    if not isinstance(formats, Mapping) or set(formats) - {
        field.get("guid") for field in schema
        if field.get("type") == "MEASURE" and field.get("guid") in format_guids
    }:
        raise ValueError("wizard/formats: expected referenced measure GUIDs")
    for field in schema:
        if str(field.get("type", "")).upper() != "MEASURE" or field.get("guid") not in format_guids:
            continue
        formatting = {"show_rank_delimiter": True}
        if type(labels.get("precision")) is int:
            formatting["precision"] = labels["precision"]
        if labels.get("unit") == "%":
            formatting.update(postfix="%", precision=formatting.get("precision", 0))
        elif labels.get("unit") not in {None, "", "from_field", "count"}:
            formatting["postfix"] = " " + str(labels["unit"])
        custom = closed(formats.get(field["guid"], {}), FORMATS, "formats")
        if custom.get("format") == "percent":
            formatting.pop("postfix", None)
            formatting.setdefault("precision", 0)
        formatting.update(custom)
        _setter(builder, "measure_format")(lookup(field["guid"]), **formatting)
    colors = specification.get("measure_colors")
    if colors is not None:
        if not isinstance(colors, Mapping) or not colors:
            raise ValueError("wizard/measure_colors must map measure GUIDs to stable colors")
        axis = "measures" if visualization == "funnel" and "measures" in roles else measure_axis(visualization)
        measures = set(roles.get(axis, []) + roles.get("y2", []))
        if set(colors) != measures:
            axes = "y/y2" if axis == "y" else axis
            raise ValueError(f"wizard/measure_colors must assign every {axes} measure GUID exactly once")
        if visualization == "funnel" and len(colors) > 1 and not (roles.get("dimensions") or roles.get("x")):
            # The native v3 section uses the displayed stage names. There is
            # no SDK color_by_measure_name setter for this visualization.
            for color in colors.values():
                hex_color(color)
        elif len(colors) > 1:
            _setter(builder, "color_by_measure_name")(colors_map={lookup(k): v for k, v in colors.items()})
        elif visualization not in SERIES_CHARTS:
            raise ValueError("wizard/measure_colors: unsupported single-measure chart")
    _style_builder(builder, specification, lookup)
    return builder


def _flat_table_grain(spec: Mapping, dataset_fields) -> str:
    """Only selected field roles establish grain. Numeric dimensions and filters are distinct."""
    roles = spec["roles"]
    columns = roles.get("columns")
    if not columns or set(roles) - {"columns", "colors"}:
        return "unknown"
    # A sort by a dimension outside the visible columns can change the grouping.
    used = {*columns, *roles.get("colors", []), *(order["field_guid"] for order in spec.get("sort", []))}
    kinds = {}
    for field in (*dataset_fields, *spec.get("local_fields", [])):
        guid = field.get("guid")
        if guid in used:
            if guid in kinds:
                return "unknown"
            kinds[guid] = field.get("type")
    if "DIMENSION" in kinds.values():
        return "grouped"
    if used and all(kinds.get(guid) == "MEASURE" for guid in used):
        return "measures"
    return "unknown"


def flat_table_totals(spec: Mapping, dataset_fields, profile: Mapping | None = None) -> tuple[bool, str | None]:
    """Apply a grain-aware default only to the reviewed Enterprise create contract."""
    table = spec.get("table", {})
    if "totals" in table:
        enabled = table["totals"]
        if type(enabled) is not bool:
            raise ValueError("wizard/table/totals: expected a boolean")
        explicit = True
    else:
        if profile is None:
            profile = get_authoring_defaults(project_root=spec.get("project_root"),
                                             family=spec.get("family") or "native_detail_table",
                                             explicit=spec.get("presentation"))
        enabled = profile["values"].get("table", {}).get("total_position") == "bottom"
        explicit = "total_position" in profile["overrides"].get("table", {})
    if not enabled:
        return False, None
    grain = _flat_table_grain(spec, dataset_fields)
    if grain == "measures":
        if not explicit:
            return False, None
        return True, "flat_table_totals_redundant"
    return True, "flat_table_totals_unverified" if grain == "unknown" else None


def resolve_wizard_presentation(
    specification: Mapping[str, Any], *, registry=None, dataset_fields=(),
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Apply the same effective contract to recipes and direct new Wizard objects."""
    result = deepcopy(dict(specification))
    visualization = result.get("visualization")
    family = result.get("family") or {"bar": "categorical_bar", "line": "time_comparison",
                                     "flat_table": "native_detail_table", "pivot_table": "cross_tab_totals"}.get(visualization)
    profile = get_authoring_defaults(project_root=result.get("project_root"), family=family,
                                     explicit=result.get("presentation"))
    values = profile["values"]
    wizard_colors(result, values.get("color_plan", {}))
    title = values["visible_title"]
    roles = result.get("roles") or {}
    result.setdefault("title", title.get("text", ""))
    result.setdefault("title_mode", "show" if title.get("visible") and title.get("owner") == "chart" else "hide")
    if visualization not in {"flat_table", "pivot_table", "indicator", "treemap"}:
        mode = values.get("legend", {}).get("mode", "dynamic_series")
        automatic = series_legend(visualization, roles, gradient="gradient" in result)
        # Other chart types retain their existing SDK projection. A single y
        # field there does not establish that a visible key would be redundant.
        if (visualization not in SERIES_CHARTS and isinstance(roles, Mapping)
                and isinstance(roles.get("y"), list) and len(roles["y"]) == 1
                and not any(roles.get(key) for key in ("y2", "colors", "color", "shapes"))):
            automatic = "hide"
        if values.get("legend") or automatic:
            hide = mode == "hidden" or (mode == "dynamic_series" and automatic == "hide")
            result.setdefault("legend", "hide" if hide else "show")
    if visualization in {"flat_table", "pivot_table"} and values.get("table"):
        table = values["table"]
        settings = {key: table[key] for key in ("pagination", "page_size", "size", "freeze_columns") if key in table}
        if "row_count" in result:
            count = result["row_count"]
            if type(count) is not int or count < 0:
                raise ValueError("wizard/row_count: nonnegative integer required")
            settings["pagination"] = count > table.get("page_size", 100)
        if visualization == "flat_table":
            if _format_roles_only(visualization, registry):
                roles = specification["roles"]
                columns = set(roles.get("columns", []))
                titles = specification.get("column_titles", {})
                if not isinstance(titles, Mapping) or set(titles) - columns:
                    raise ValueError("wizard/column_titles: use a GUID from roles.columns")
            if registry is not None and registry.enterprise_wizard_26_10:
                settings["totals"], _ = flat_table_totals(specification, dataset_fields, profile)
            else:
                settings["totals"] = table.get("total_position") == "bottom"
        elif table.get("total_position") == "bottom_and_right":
            roles = result.get("roles") or {}
            result.setdefault("subtotals", roles.get("rows", [])[:1] + roles.get("columns", [])[:1])
        result["table"] = {**settings, **result.get("table", {})}
        if isinstance(table.get("widths"), Mapping):
            raise ValueError("wizard/presentation/table/widths: explicit column widths require a supported Editor table family")
    if visualization == "funnel" and isinstance(roles, dict):
        stages = roles.get("measures", roles.get("y", []))
        if (isinstance(stages, list) and len(stages) > 1 and not roles.get("dimensions") and not roles.get("x")
                and all(isinstance(g, str) for g in stages) and _format_roles_only(visualization, registry)):
            if len(stages) != len(set(stages)):
                raise ValueError("wizard/roles/measures: distinct stage measures required")
            result.setdefault("legend", "show")
            if values["labels"].get("visible"):
                roles.setdefault("labels", list(stages))
            else:
                roles.pop("labels", None)
            if not roles.get("colors") and not any(k in result for k in ("palette", "measure_colors", "gradient")):
                result["measure_colors"] = series_colors(stages, values.get("color_plan") or {})
    native_settings = result.get("chartSettings", {})
    if ((visualization in SERIES_CHARTS or visualization == "funnel") and result.get("legend") == "show"
            and "legendPosition" not in result and isinstance(native_settings, Mapping)
            and "legendPosition" not in native_settings):
        result.setdefault("legend_position", "top")
    if visualization in SERIES_CHARTS:
        roles = result.get("roles")
        if isinstance(roles, dict):
            if any(not isinstance(guids, list) or any(not isinstance(guid, str) or not guid for guid in guids)
                   for guids in roles.values()):
                raise ValueError("wizard/roles: fields must be nonempty GUID strings in arrays")
            measures = roles.get(measure_axis(visualization), []) + roles.get("y2", [])
            if (len(measures) > 1 and visualization in {"line", "column", "bar", "area"}
                    and not roles.get("colors") and not any(k in result for k in ("palette", "measure_colors", "gradient"))):
                result["measure_colors"] = series_colors(measures, values.get("color_plan") or {})
                if len(result["measure_colors"]) > 8:
                    profile.setdefault("advisories", []).append(
                        "More than eight measures. Label the main series or split the chart.")
            # A normalized stack can display the original amounts against a
            # percentage scale. Preserve explicit bindings and profile choices.
            normalized_split = visualization.endswith("_100p") and roles.get("colors")
            show = not normalized_split or "visible" in profile["overrides"].get("labels", {})
            if show and values["labels"].get("visible") and "labels" not in roles:
                roles["labels"] = deepcopy(measures)
            if not values["labels"].get("visible"):
                roles.pop("labels", None)
            if roles.get("labels") and visualization in {"bar", "column"}:
                result.setdefault("labels_position", values["labels"].get("position", "outside"))
        grid = values["axes_gridlines"]
        result["grid"] = {"x": grid["x_grid"], "y": grid["y_grid"], **result.get("grid", {})}
        if visualization == "line":
            result["grid"].setdefault("y2", False)
    if _format_roles_only(visualization, registry) and "formats" in result:
        # Resolve labels first. A profile can add or hide an otherwise visible measure.
        roles = result["roles"]
        placed = ({*roles.get("columns", []), *roles.get("colors", [])} if visualization == "flat_table"
                  else {guid for guids in roles.values() for guid in guids})
        formats = result["formats"]
        if not isinstance(formats, Mapping) or set(formats) - placed:
            raise ValueError("wizard/formats: use measure GUIDs assigned to display roles. "
                             "Remove formats for fields used only in filters or sorting.")
    return result, profile


def inspect_wizard_shape(data: Mapping[str, Any]) -> dict[str, Any]:
    partial = data.get("datasetsPartialFields")
    if not isinstance(partial, list):
        shape = "missing"
    elif not partial:
        shape = "empty"
    elif all(isinstance(item, list) for item in partial):
        shape = "nested"
    elif all(isinstance(item, Mapping) for item in partial):
        shape = "flat"
    else:
        shape = "mixed"
    current = isinstance(data.get("sources"), Mapping) and isinstance(data["sources"].get("datasetsIds"), list)
    return {
        "sdk_version": SDK_VERSION,
        "document_schema": "V1" if current else "legacy_or_unknown",
        "partial_fields_shape": shape,
        "update_safe": current and shape == "missing",
        "policy": "preserve_v1_guid_handles_and_slot_order; re-export_legacy_via_api_v3",
    }


def _setter(builder: Any, name: str) -> Any:
    method = getattr(builder, name, None)
    if not callable(method):
        raise ValueError(f"SDK {SDK_VERSION} does not support {name} for this Wizard visualization")  # noqa: TRY004
    return method


_GEO_GEOMETRY = {
    "geopoint": "geopoint", "geopoint-with-cluster": "geopoint", "heatmap": "geopoint",
    "geopolygon": "polygon", "polyline": "polyline",
}


def _configure_layers(builder: Any, lookup, specification: Mapping[str, Any]) -> None:
    """Validate the same layer structure before and after Dataset resolution."""
    kind = specification["visualization"]
    layers = specification.get("layers", [])
    if kind in {"combined_chart", "geolayer"}:
        if not isinstance(layers, list) or not layers:
            raise ValueError(f"wizard/layers: {kind} requires at least one layer")
    elif "layers" in specification:
        raise ValueError("wizard/layers: only combined_chart and geolayer support layers")
    if kind == "combined_chart" and {"y", "y2"}.intersection(specification.get("roles", {})):
        raise ValueError("wizard/layers: move y or y2 from shared roles to the individual layer")

    def field(guid: Any, path: str) -> Any:
        if not isinstance(guid, str) or not guid.strip() or guid.lower() in TECHNICAL_MEASURES:
            raise ValueError(f"wizard/{path}: expected a field GUID")
        return lookup(guid) if lookup is not None else guid

    for index, item in enumerate(layers):
        path = f"layers/{index}"
        if kind == "combined_chart":
            layer = closed(item, {"type", "id", "y", "y2", "name", "line_settings", "stack_totals", "shapes",
                                  "labels", "area_fill"}, path)
            if layer.get("type") not in ("line", "column", "area") or ("y" in layer) == ("y2" in layer):
                raise ValueError(f"wizard/{path}: expected a layer type and exactly one y or y2 measure")
            kwargs = {key: field(layer[key], f"{path}/{key}") for key in ("y", "y2") if key in layer}
            if builder is not None:
                builder.add_layer(layer["type"], name=layer.get("name"), **kwargs)
        else:
            geo = {"geopoint", "polygon", "polyline", "grouping", "size", "color", "sort_by"}
            attrs = {"color_mode", "color_palette", "color_reversed", "alpha", "name", "sort_direction"}
            layer = closed(item, geo | attrs | {"type", "id", "tooltips", "labels"}, path)
            kind_name = layer.get("type")
            if not isinstance(kind_name, str) or kind_name not in _GEO_GEOMETRY:
                raise ValueError(f"wizard/{path}: unsupported geo layer")
            expected = _GEO_GEOMETRY[kind_name]
            if {"geopoint", "polygon", "polyline"}.intersection(layer) != {expected}:
                raise ValueError(f"wizard/{path}: {kind_name} requires exactly one geometry field ({expected})")
            settings = {key: layer[key] for key in attrs if key in layer}
            settings.update({key: field(layer[key], f"{path}/{key}") for key in geo if key in layer})
            for key in ("tooltips", "labels"):
                if not isinstance(layer.get(key, []), list):
                    raise TypeError(f"wizard/{path}/{key}: expected an array of field GUIDs")
                settings[key] = [field(guid, f"{path}/{key}") for guid in layer.get(key, [])]
            if builder is not None:
                builder.add_layer(layer["type"], **settings)


def _configure_filters(builder: Any, lookup, specification: Mapping[str, Any]) -> None:
    for index, raw in enumerate(specification.get("filters", [])):
        item = closed(raw, {"field_guid", "operation", "values"}, f"filters/{index}")
        field = lookup(item["field_guid"])
        operation = item["operation"]
        values = item.get("values", [])
        if operation not in {"IN", "EQ", "NE", "GT", "GTE", "LT", "LTE", "BETWEEN", "ISNULL",
                             "ISNOTNULL", "STARTSWITH", "CONTAINS"}:
            raise ValueError(f"wizard/filters/{index}/operation: unsupported condition")
        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            raise ValueError(f"wizard/filters/{index}/values: expected an array of strings")
        count = {"BETWEEN": 2, "ISNULL": 0, "ISNOTNULL": 0}.get(operation, 1)
        if (not values if operation == "IN" else len(values) != count):
            raise ValueError(f"wizard/filters/{index}/values: expected values for {operation}")
        _setter(builder, "add_filter")(field, operation=operation, values=values)


def prepare_wizard_create(client: Any, dataset: Dataset, specification: Mapping[str, Any], *,
                          name: str, location: Any, capabilities: Any = None,
                          registry: Any = None) -> tuple[Any, dict]:
    """Use the same SDK conversion for static validation, batch preflight and dispatch."""
    from datalens_sdk.converter.wizard import WizardChartConverter
    from datalens_sdk.domain.specs.raw_resource import RawCreateSpec
    from datalens_sdk.errors import DataLensConfigurationError
    from datalens_sdk.serialization.artifacts import ChartSnapshotView

    from datalens_dev_mcp.api.schemas import OperationRegistry

    if capabilities is not None:
        capabilities.require("createWizardChart")
        registry = capabilities.registry
    elif registry is None:
        registry = OperationRegistry.load(client.INSTALLATION)
    resolved, profile = resolve_wizard_presentation(
        specification, registry=registry, dataset_fields=dataset.result_schema,
    )
    legacy = registry.get("createWizardChart").get("legacy_format")
    projected = resolved if legacy else _slice_roles(resolved)
    if legacy and resolved.get("local_fields"):
        raise ValueError("native_feature_unavailable: local_fields require a verified v3 Wizard contract")
    if legacy and resolved["visualization"] == "treemap":
        projected = {k: v for k, v in resolved.items() if k != "legend"}
    try:
        builder = _configure_wizard(client, dataset, projected, profile, name=name, location=location, registry=registry)
        payload = WizardChartConverter.from_domain_create(builder.to_spec()).to_payload()
    except DataLensConfigurationError:
        # Local SDK diagnostics can echo caller-supplied fields and settings.
        raise ValueError("Wizard SDK rejected the chart settings. Check the field roles, formats and palette.") from None
    visual = payload["data"]["visualization"]
    fields = {field["guid"]: field for field in (*dataset.result_schema, *resolved.get("local_fields", []))}
    if legacy:
        from datalens_dev_mcp.wizard.legacy import legacy_wizard_payload

        wire = legacy_wizard_payload(payload, dataset, resolved)
        registry.validate("createWizardChart", wire)
        # Only the historical adapter may dispatch this request.
        return None, wire
    changed = project_layers(resolved, visual)
    changed |= apply_native(resolved, registry, visual, fields=fields)
    changed |= project_sources(resolved, payload["data"], dataset)
    if not changed:
        return builder, payload
    # Raw creation accepts a complete, converted v3 document. The synthetic source
    # identity is for decoding only and never enters the request or the receipt.
    snapshot = {**payload, "entryId": "wizard-template", "type": visual["type"] + "_wizard_node"}
    request = RawCreateSpec(response_snapshot=snapshot, name=name, location=location)
    source = ChartSnapshotView.from_raw(snapshot, expected_category="wizard")
    wire = WizardChartConverter.from_raw_create(request, source=source).to_payload()
    registry.validate("createWizardChart", wire)
    return client.raw.create.wizard_chart(response_snapshot=snapshot, name=name, location=location), wire
