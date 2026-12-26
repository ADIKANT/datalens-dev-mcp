from __future__ import annotations

import json
import re
from collections.abc import Mapping
from copy import deepcopy
from functools import lru_cache
from importlib.resources import files
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from datalens_dev_mcp.api.errors import InputContractError
from datalens_dev_mcp.assets.hints import hint_text
from datalens_dev_mcp.assets.recipes import ACTUAL, TARGET
from datalens_dev_mcp.authoring.colors import series_colors, wizard_colors
from datalens_dev_mcp.authoring.models import DraftBundle
from datalens_dev_mcp.authoring.profiles import _deep_merge, get_authoring_defaults
from datalens_dev_mcp.authoring.template_bindings import (
    SOURCE_STEPS,
    check_template_inputs,
    control_params,
    family_examples,
    select_template,
    template_layouts,
    template_params,
)
from datalens_dev_mcp.authoring.visual_advice import render_check


@lru_cache(maxsize=32)
def _packaged_js(name: str) -> str:
    """Only registry-owned, complete JS statements. Never retain bindings or project source."""
    from datalens_dev_mcp.assets.recipes import expand_fragments, renderer_source
    from datalens_dev_mcp.editor.formatting import format_editor_source

    if name in {"raw_data.js", "temporal_prepare.js", "calendar_window.js", "project_day.js",
                "heatmap_prepare.js", "page_controls.js"}:
        source = expand_fragments(files("datalens_dev_mcp.assets.recipes").joinpath(name).read_text(encoding="utf-8"))
    else:
        source = renderer_source(name)
    return format_editor_source(source)


@lru_cache(maxsize=1)
def _registry() -> dict[str, Any]:
    """Read only the shipped registry. Never cache project settings, bindings or drafts."""
    resource = files("datalens_dev_mcp.assets.recipes").joinpath("registry.json")
    value = json.loads(resource.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise TypeError("recipe registry must contain an object")
    return value


def _recipe(recipe_id: str | None) -> dict[str, Any]:
    registry = _registry()
    if recipe_id not in registry["recipes"]:
        return {}
    recipe = deepcopy(registry["recipes"][recipe_id])
    recipe["id"] = recipe_id
    recipe["visual_contract"] = _deep_merge(registry["base_visual_contract"], recipe.get("visual_contract") or {})
    return recipe


def list_recipes() -> dict[str, dict[str, Any]]:
    return {key: _recipe(key) for key in _registry()["recipes"]}


def recipe_contract(recipe_id: str, *, values: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Expose and validate the same selected registry contract via defaults."""
    registry = _registry()
    if recipe_id not in registry["recipes"]:
        raise InputContractError("family must identify an existing recipe")
    recipe = registry["recipes"][recipe_id]
    schema: dict[str, Any] = {
        "type": "object", "required": list(recipe["required_bindings"]),
        "$defs": deepcopy(registry["binding_definitions"]),
        "properties": {"source": {"$ref": "#/$defs/source"},
                       "dataset_source": {"$ref": "#/$defs/dataset_source"},
                       "direct_source": {"$ref": "#/$defs/direct_source"},
                       "prepared_data": {"type": "object"},
                       "dataset_id": {"type": "string", "minLength": 1},
                       "fields": {"type": "array", "items": {"type": "object", "required": ["guid", "title"]}},
                       "metric": {"$ref": "#/$defs/field_binding"},
                       "date": {"$ref": "#/$defs/field_binding"},
                       "comparison": {"$ref": "#/$defs/comparison"},
                       "client_ref": {"type": "string", "minLength": 1},
                       "object_name": {"type": "string", "minLength": 1, "pattern": "\\S",
                                       "description": "Object name, separate from the visible title. Falls back to effective presentation/project object_name.value, then metric.label."},
                       "value_mode": {"enum": ["last", "sum", "aggregate"]}},
    }
    schema["properties"].update(deepcopy(recipe.get("binding_properties", {})))
    if recipe_id in {"kpi_sparkline", "period_series"}:
        schema["properties"]["date"]["properties"] = {
            "time_zone": {"type": "string", "minLength": 1, "pattern": "\\S",
                          "description": "Optional IANA time zone for calendar days. Plain dates stay unchanged."}
        }
    templates = family_examples(recipe_id) if recipe.get("renderer") else {}
    if templates:
        schema["properties"]["template"] = {
            "enum": list(templates), "description": "Choose a named layout without copying sample bindings.",
        }
        if "view" in schema["required"]:
            schema["required"] = [key for key in schema["required"] if key != "view"]
            schema["anyOf"] = [{"required": ["view"]}, {"required": ["template"]}]
        if recipe_id == "heatmap":
            schema["required"] = ["metric"]
            schema["anyOf"] = [{"required": ["rows", "columns"]}, {"required": ["template"]}]
        if recipe_id == "period_series":
            schema["properties"]["date"]["properties"].update({
                "series_label": {"type": "string", "minLength": 1},
                "target_label": {"type": "string", "minLength": 1},
            })
            schema["properties"]["date"]["properties"]["source_grain"] = {
                "enum": list(SOURCE_STEPS),
                "description": "One source value per calendar period starting on its first day. "
                               "Supply currentRanges and comparisonRanges for partial periods. "
                               "Omit for dated observations.",
            }
            schema["required"] = ["metric"]
            schema["anyOf"] = [{"required": ["date", "comparison"]}, {"required": ["template"]}]
        if recipe_id == "selector":
            schema["required"] = ["consumers"]
            schema["anyOf"] = [{"required": ["parameter"]}, {"required": ["template"],
                "properties": {"template": {"const": "time-step-selector"}}}]
        if recipe_id == "kpi_sparkline":
            del schema["properties"]["calendar_window"]["required"]
            schema["anyOf"] = [{"properties": {"calendar_window": {"required": ["window"]}}},
                               {"required": ["template"]}]
    if recipe["technology"] == "wizard":
        from datalens_dev_mcp.wizard.native import NATIVE_SETTINGS

        schema["properties"]["native"] = {
            "type": "object", "additionalProperties": False,
            "properties": {key: {} for key in sorted(NATIVE_SETTINGS)},
        }
    if recipe_id in _TABLE_RECIPES:
        schema["properties"]["row_count"] = {
            "type": "integer", "minimum": 0,
            "description": "Expected visible body rows before expansion. Used to budget table height.",
        }
    schema["properties"].update({
        "selectors": {"type": "array", "items": {"$ref": "#/$defs/dataset_selector"}},
        "periods": {"type": "object", "required": ["current"], "additionalProperties": False,
                    "properties": {period: {"$ref": "#/$defs/period_selector"} for period in ("current", "previous")}},
    })
    dataset_recipes = {"kpi_sparkline", "comparison_matrix", "weekly_totals_table"}
    supports_rows = bool(recipe.get("row_shapes") or recipe_id in {"period_series", "kpi_sparkline", "heatmap"})
    if supports_rows or recipe_id in dataset_recipes:
        schema["properties"]["source_limit"] = {
            "type": "integer", "minimum": 1, "maximum": 100000,
            "description": "Output row budget for a Dataset binding. Inspect summary.source_plan for the extra coverage row.",
        }
    if supports_rows:
        schema["properties"]["sort"] = {
            "type": "array", "description": "Dataset ordering for row_fields, before the coverage limit.",
            "items": {"type": "object", "required": ["field_guid", "direction"], "additionalProperties": False,
                      "properties": {"field_guid": {"type": "string", "minLength": 1},
                                     "direction": {"enum": ["asc", "desc"]}}},
        }
        if recipe_id == "category_chart":
            schema["properties"]["category_order"] = {
                "enum": ["source", "label", "value_desc"],
                "description": "Order horizontal, bullet or grouped bars. Group totals require additive values. "
                               "Omit for prepared rows in source order or automatic ranking of Dataset rows.",
            }
        schema["properties"]["row_fields"] = {
            "type": "object", "minProperties": 1, "additionalProperties": {"type": "string", "minLength": 1},
            "description": "Map output roles to saved Dataset GUIDs. KPI requires calendar_window. One record per output row.",
        }
        schema["allOf"] = [{"if": {"required": ["row_fields"]},
                            "then": {"required": ["fields", "dataset_id"]}}]
    if recipe["technology"] == "wizard":
        schema["required"] = [*schema["required"], "dataset_id"]
    elif recipe_id in dataset_recipes:
        schema.setdefault("allOf", []).append({
            "if": {"required": ["dataset_id"], "not": {"anyOf": [
                {"required": ["source"]}, {"required": ["direct_source"]}, {"required": ["prepared_data"]},
                {"required": ["dataset_source"]}, {"required": ["row_fields"]}]}},
            "then": _deep_merge({"required": ["fields", "date"] if recipe_id == "kpi_sparkline" else ["fields"], "properties": {
                "metric": {"type": "object", "required": ["field_guid"]},
                "date": {"type": "object", "required": ["field_guid"]},
            }}, recipe.get("dataset_bindings_schema", {})),
        })
    if recipe.get("name_binding") and not ((values or {}).get("object_name") or {}).get("value"):
        schema.setdefault("allOf", []).append(deepcopy(recipe["name_binding"]))
    if recipe.get("renderer") and recipe_id != "selector":
        schema.setdefault("allOf", []).append({
            "if": {"required": ["dataset_source"]}, "then": {"required": ["dataset_id", "fields"],
                "not": {"anyOf": [{"required": [key]} for key in ("source", "direct_source", "prepared_data")]}}
        })
    sources = (["dataset_id"] if recipe["technology"] == "wizard" else
               ["options"] if recipe_id == "selector" else
               ["source", "direct_source", "prepared_data", "dataset_source"] + (["dataset_id"] if recipe_id in dataset_recipes else []))
    if supports_rows:
        sources.append("row_fields")
    if recipe_id == "tab_navigation":
        sources = ["prepared_data"]
    if recipe_id == "comparison_matrix" or recipe.get("row_shapes"):
        schema.setdefault("allOf", []).append({
            "anyOf": [{"required": [route]} for route in sources],
            "description": "Provide an explicit source route: " + ", ".join(sources),
        })
    return {"recipe_id": recipe_id, "technology": recipe["technology"],
            "object_type": recipe["object_type"], "bindings_schema": schema,
            "render_check": render_check(recipe_id),
            "example": deepcopy(recipe["example"]),
            "source_routes": sources,
            **({"templates": templates, "template_layouts": template_layouts(recipe_id),
                "template_policy": {
                    "use": "Set bindings.template to a name from templates. Supply real data, bindings and labels. Samples are synthetic.",
                    "fixed": "Packaged renderer, tooltip, layout, export and runtime tabs. Validate the returned artifact.",
                    "data": "Choose one source route. source.prepare_js exports data only. Keep the selected renderer.",
                    "redesign": "Only change the visual structure at the user's request. Preserve existing custom tabs."
                }} if recipe.get("renderer") else {}),
            **({"row_shapes": deepcopy(recipe["row_shapes"])} if recipe.get("row_shapes") else {}),
            "prepared_data": ({"required": ["rows"], "rows": "Records keyed by view roles. Use columns[].key for tables or controls[].field for dynamic options."}
                              if recipe.get("row_shapes") else
                              {"rows": "One record per row,column,value. Alternatively supply row_labels, column_labels and aligned values."}
                              if recipe_id == "heatmap" else
                              {"required": ["value"],
                               "conditional": "previous when comparison is enabled; points when sparkline is enabled. With calendar_window supply rows of date,value at complete daily grain instead.",
                               "points": "Array of date/value objects; preserve null and meaningful zero"}
                              if recipe_id == "kpi_sparkline" else
                              {"required": ["categories", "series"],
                               "series": "Array of {name, type: line|bar, values}; optional comparisonValues, color, format",
                               "rows": "Alternatively map date,value and optional series,previous or a paired target for combo-time-series. A shared date.step_parameter requires date.aggregation.",
                               "comparison": "comparisonCategories or explicit ranges; source owns period boundaries"}
                              if recipe_id == "period_series" else
                              {"required": ["rows"],
                               "rows": "Prepared objects with current/previous values or cells:[{value, status?}]; label is optional. An empty array is valid. Not Dataset field bindings.",
                               "columns": "Optional version/status columns with key and ordered headers for the actual levels."}
                              if recipe_id == "comparison_matrix" else
                              {"validation": "Selected recipe's prepared-data validation applies before materialization"}),
            "dataset_binding": {"fields": "Saved Dataset field readback, including every selected/filter GUID",
                                "field_references": "Use exact field_guid; preview does not save calculated fields",
                                "kpi_value_mode": "last or additive sum; periods requires aggregate and current selector; previous only when effective comparison is enabled",
                                "kpi_needs": "Always request current total. Request trend only for a sparkline and previous total only for comparison. A named KPI selects these slots over inherited defaults. Explicit presentation or reference wins. Period filters require a date."},
            "artifact_inputs": {
                "create": {"tool": "dl_object_create", "input": "Supply typed drafts or unchanged draft_reference objects in drafts. Assign each client_ref once and bind dependencies with depends_on."},
                "static_editor": {"tool": "dl_editor_validate", "input": "Use draft for a variant with filename-keyed tabs. Send compiled draft_reference objects together in drafts."},
                "compiled_update": {"tool": "dl_object_update", "input": "changes: [{object_type, object_id, expected_revision, artifact_path, artifact_sha256}]",
                                    "artifact": "Reuse both fields of draft_reference from dl_compile_recipe. The recipe, bindings, effective config and tabs are checked together."},
            }}


def compile_recipe(
    recipe_id: str,
    bindings: Mapping[str, Any],
    presentation: Mapping[str, Any] | None = None,
    output_dir: str | Path | None = None,
    *,
    project_root: str | Path | None = None,
    reference: Mapping[str, Any] | None = None,
    user_config_path: str | Path | None = None,
    registry: Any = None,
    include_renderer_file: bool = True,
) -> DraftBundle:
    from datalens_dev_mcp.authoring.advice import advice

    result, renderer = _assemble_recipe(
        recipe_id, bindings, presentation, project_root=project_root, reference=reference,
        user_config_path=user_config_path, registry=registry,
    )
    draft = result["draft"]
    result["warnings"].extend(advice(draft, registry=registry))
    if output_dir is not None:
        from datalens_dev_mcp.authoring.artifacts import write_recipe_bundle
        from datalens_dev_mcp.config import DataLensConfig

        draft["provider_scope"] = DataLensConfig.from_env().scope_id()
        result["files"] = write_recipe_bundle(
            Path(output_dir), recipe_id, draft, renderer if include_renderer_file else None,
        )
    return result


_TABLE_RECIPES = {"editor_table", "interactive_table", "native_detail_table", "weekly_totals_table",
                  "comparison_matrix", "cross_tab_totals"}


def _table_height(bindings, contract):
    """Budget grid rows for the header, visible records, totals and navigation."""
    data = bindings.get("prepared_data") or {}
    table = contract["table"]
    columns = (data.get("columns") or data.get("column_labels") or bindings.get("columns")
               or bindings.get("measures") or [])
    wide = max(len(columns), bindings.get("column_count", 0)) >= 8
    page_size = table.get("page_size", 100)
    if type(page_size) is not int or page_size < 1:
        raise InputContractError("/presentation/table/page_size: expected a positive integer")
    count = bindings.get("row_count")
    if count is None:
        rows = data.get("rows") or data.get("row_labels")
        count = len(rows) if isinstance(rows, list) else 6
    paged = table.get("pagination") and count > page_size
    visible = max(1, min(count, 10, page_size if paged else count))
    header_px = table.get("header_height")
    header = max(2 + int(wide), len(table.get("header_rows") or []) * 2,
                 (header_px + 19) // 20 if type(header_px) is int else 0)
    footer = int(table.get("total_position", "none") != "none")
    if paged:
        footer += 2
    return max(12 if wide else 6, header + footer + 2 + (visible * 3 + 1) // 2)


def _assemble_recipe(
    recipe_id: str,
    bindings: Mapping[str, Any],
    presentation: Mapping[str, Any] | None,
    *,
    project_root: str | Path | None = None,
    reference: Mapping[str, Any] | None = None,
    user_config_path: str | Path | None = None,
    registry: Any = None,
) -> tuple[DraftBundle, str]:
    """Build the expected content without issuing files or reviewing a generated comparison copy."""
    recipe = _recipe(recipe_id)
    if not recipe:
        raise ValueError(f"unknown recipe_id: {recipe_id}")
    # Resolve the effective visual contract before deciding what data it consumes.
    defaults = get_authoring_defaults(
        project_root=project_root, family=recipe_id, explicit=presentation,
        reference=reference, user_config_path=user_config_path,
    )
    values = defaults["values"]
    bindings, layout = select_template(recipe_id, bindings, values["locale"])
    contract = _apply_profile(recipe["visual_contract"], values)
    template_notices = []
    if "presentation" in layout:
        for section, options in layout["presentation"].items():
            for key, value in options.items():
                # A named KPI explicitly selects its data consumers. A generic profile must
                # not add a query to a value-only card or remove a requested comparison.
                kpi_slot = recipe_id == "kpi_sparkline" and (section, key) in {
                    ("kpi", "sparkline"), ("comparison", "enabled")}
                inherited = key in defaults["overrides"].get(section, {})
                if kpi_slot and inherited and not any(
                    key in (source or {}).get(section, {}) for source in (presentation, reference)
                ):
                    if contract[section].get(key) != value:
                        template_notices.append({
                            "code": "kpi_template_profile_override", "path": f"presentation/{section}/{key}",
                            "message": f"Шаблон {bindings['template']} задает {section}.{key}={str(value).lower()}. "
                                       "Чтобы выбрать другое поведение для этой карточки, укажите его в presentation.",
                        })
                    contract[section][key] = value
                elif not inherited:
                    contract[section][key] = value
    if "searchable" in layout:
        contract["selector"]["searchable"] = layout["searchable"]
    contract = _bind_contract(contract, bindings, defaults["overrides"])
    metric = bindings.get("metric")
    if recipe_id == "period_series":
        annual = (bindings.get("comparison") or {}).get("method") == "year_over_year_columns"
        if annual or (bindings.get("prepared_data") or {}).get("periodLabels"):
            title = contract["visible_title"]
            override = defaults["overrides"].get("visible_title", {})
            if "owner" not in override:
                title["owner"] = "body"
            if "text" not in override:
                suffix = " vs last year" if contract["locale"] == "en" else " к прошлому году"
                title["text"] = "{metric}" + (suffix if annual else "")
    if (recipe_id == "category_chart" and bindings.get("view") in {"horizontal_bar", "bullet", "pareto"}
            and isinstance(bindings.get("prepared_data"), Mapping)
            and "height" not in defaults["overrides"].get("geometry", {})):
        rows = bindings["prepared_data"].get("rows")
        if isinstance(rows, list) and 0 < len(rows) <= 3:
            contract["geometry"]["height"] = 5 if len(rows) < 3 else 6
    if (recipe_id in {"category_chart", "part_to_whole"}
            and bindings.get("view") in {"pareto", "stacked_100", "waterfall", "donut", "pie", "treemap",
                                         "share_bars", "share_column"}
            and not contract["table"]["totals_additive"]):
        raise InputContractError("/bindings/metric: this view needs additive amounts, not rates or unit prices")
    if (recipe_id == "period_series" and isinstance(metric, Mapping) and metric.get("direction")
            and "direction" not in defaults["overrides"].get("comparison", {})):
        contract["comparison"]["direction"] = metric["direction"]
    if recipe_id == "kpi_sparkline":
        contract = _kpi_semantics(contract, bindings, defaults["overrides"])
    if recipe_id == "comparison_matrix" and not (bindings.get("prepared_data") or {}).get("columns"):
        # Four numeric columns share one header row. The hint icon can push
        # the previous-period label to a second 16px line plus cell padding.
        for key, size in (("header_height", 46), ("first_column_width", 122), ("value_column_width", 120)):
            if key not in defaults["overrides"].get("table", {}):
                contract["table"][key] = size
    color_plan = values.get("color_plan") or {}
    if color_plan and recipe_id == "kpi_sparkline":
        contract["color_plan"] = {"signals": color_plan["signals"]}
    if color_plan and (recipe_id == "period_series" or recipe.get("row_shapes")):
        # A draft can be validated later without access to the project profile.
        key = color_plan.get("series_dimension")
        contract["color_plan"] = (
            {"series_dimension": key, "dimensions": {key: color_plan["dimensions"][key]}}
            if key else {"measures": color_plan["measures"]}
        )
    if color_plan and recipe_id in {"kpi_sparkline", "heatmap"}:
        metric = bindings.get("metric")
        guid = metric.get("field_guid") if isinstance(metric, Mapping) else None
        section, key = ("kpi", "accent") if recipe_id == "kpi_sparkline" else ("heatmap", "color")
        if (isinstance(guid, str) and guid in color_plan["measures"]
                and key not in defaults["overrides"].get(section, {})):
            contract[section][key] = color_plan["measures"][guid]
    if color_plan and (recipe.get("row_shapes") or recipe_id == "period_series"):
        contract["color_plan"]["signals"] = color_plan["signals"]
    input_bindings = deepcopy(dict(bindings))
    if recipe_id == "kpi_sparkline" and contract["comparison"]["enabled"] is False:
        bindings = {key: value for key, value in bindings.items() if key != "comparison"}
        if isinstance(bindings.get("periods"), Mapping):
            bindings["periods"] = {key: value for key, value in bindings["periods"].items() if key != "previous"}
    _validate_prepared_data(recipe_id, input_bindings, contract)
    schema = defaults["recipe_contract"]["bindings_schema"]
    invalid = next(Draft202012Validator(schema).iter_errors(bindings), None)
    if invalid is not None:
        path = "/bindings" + "".join("/" + str(key) for key in invalid.absolute_path)
        if invalid.validator == "required":
            missing_key = next(key for key in invalid.validator_value if key not in invalid.instance)
            path += "/" + missing_key
        expected = ("required keys: " + ", ".join(invalid.validator_value)
                    if invalid.validator == "required" else
                    "allowed keys: " + ", ".join(invalid.schema.get("properties", {}))
                    if invalid.validator == "additionalProperties" else
                    invalid.schema.get("description") or
                    "expected " + str(invalid.validator) + ": " + str(invalid.validator_value))
        raise InputContractError(f"{path}: {expected}; dl_authoring_defaults(family={recipe_id}) returns bindings_schema")
    table_height = None
    if recipe_id in _TABLE_RECIPES:
        table_height = _table_height(bindings, contract)
        if "height" not in defaults["overrides"].get("geometry", {}):
            contract["geometry"]["height"] = table_height
    if recipe.get("renderer"):
        check_template_inputs(recipe, bindings, layout, contract)
    if "row_fields" in bindings:
        from datalens_dev_mcp.authoring.dataset_source import row_dataset_source

        bindings = {**bindings, "source": row_dataset_source(bindings, selector=recipe_id == "selector_group")}
    # Retain the input contract, not generated Sources, so validation recompiles
    # owned queries after a presentation change instead of trusting stale code.
    if "dataset_source" in bindings:
        from datalens_dev_mcp.authoring.dataset_source import named_dataset_source

        if not recipe.get("renderer") or recipe_id == "selector":
            raise ValueError("dataset_source requires an Editor renderer recipe")
        bindings = {**bindings, "source": named_dataset_source(bindings)}
    if bindings.get("direct_source") and "source" not in bindings:
        from datalens_dev_mcp.authoring.dataset_source import compile_direct_source

        bindings = {**bindings, "source": compile_direct_source(bindings["direct_source"])}
    if (recipe_id == "comparison_matrix" and bindings.get("dataset_id")
            and "source" not in bindings and "prepared_data" not in bindings):
        from datalens_dev_mcp.authoring.dataset_source import matrix_dataset_source

        bindings = {**bindings, "source": matrix_dataset_source(bindings)}
    if (recipe_id == "kpi_sparkline" and bindings.get("dataset_id")
            and "source" not in bindings and "prepared_data" not in bindings):
        from datalens_dev_mcp.authoring.dataset_source import kpi_dataset_source

        bindings = {**bindings, "source": kpi_dataset_source(bindings, contract)}
    if (
        recipe_id == "weekly_totals_table"
        and bindings.get("dataset_id")
        and "source" not in bindings
        and "prepared_data" not in bindings
    ):
        from datalens_dev_mcp.authoring.dataset_source import weekly_dataset_source

        bindings = {**bindings, "source": weekly_dataset_source(bindings)}
    missing = [key for key in recipe["required_bindings"] if key not in bindings]
    if missing:
        raise ValueError(f"missing recipe bindings: {', '.join(missing)}")
    technology = str(recipe["technology"] if defaults["technology_source"] == "generic" else values.get("technology"))
    technology = {
        "advanced-chart_node": "advanced_chart",
        "control_node": "selector",
        "table_node": "table",
        "d3_node": "gravity",
        "markdown_node": "markdown",
    }.get(technology, technology)
    if technology != recipe["technology"]:
        raise ValueError(
            f"recipe {recipe_id} does not support technology {technology}; choose a matching recipe or author an explicit custom draft"
        )
    axes = contract["axes_gridlines"]
    if (recipe_id == "period_series" and (axes["x_grid"] or axes["y_grid"])
            and (axes["x_grid"] or not isinstance(axes.get("reason"), str) or not axes["reason"].strip())):
        raise ValueError("period_series numeric grid requires axes_gridlines/reason; categorical grid must be off")
    draft: dict[str, Any] = {
        "recipe_id": recipe_id,
        "technology": technology,
        "object_type": _object_type_for(recipe, technology),
        "bindings": input_bindings,
        "config": contract,
        "visual_contract": contract,
        "example": deepcopy(recipe["example"]),
    }
    if recipe_id == "native_detail_table" and technology == "wizard":
        draft.update(_native_table_draft(bindings, contract))
    if recipe_id == "categorical_bar" and technology == "wizard":
        draft.update(_categorical_bar_draft(bindings, contract))
    if recipe_id == "cross_tab_totals" and technology == "wizard":
        draft.update(_pivot_draft(bindings, contract))
    if recipe_id == "time_comparison" and technology == "wizard":
        draft.update(_time_comparison_draft(bindings, contract))
    if "wizard" in draft:
        if color_plan:
            wizard = draft["wizard"]
            previous = wizard.pop("measure_colors", None)
            wizard_colors(wizard, color_plan)
            if previous and not wizard.get("dimension_colors"):
                # A partial project plan must not lose its one pinned measure.
                wizard.setdefault("measure_colors", series_colors(list(previous), color_plan))
        _wizard_options(draft["wizard"], bindings, contract)
        draft["wizard"]["family"] = recipe_id
        if (recipe_id == "native_detail_table" and registry is not None and registry.enterprise_wizard_v3_draft
                and draft["wizard"]["table"].get("totals") is True
                and "total_position" not in defaults["overrides"].get("table", {})):
            # Do not freeze the family's bottom total as an explicit choice.
            # Resolve after binding the actual Dataset, including on artifact replay.
            del draft["wizard"]["table"]["totals"]
            del contract["table"]["total_position"]
        draft["wizard"]["presentation"] = deepcopy(contract)
        if project_root is not None:
            draft["wizard"]["project_root"] = str(project_root)
    draft["placement"] = {"title": deepcopy(contract["visible_title"]), "hint": deepcopy(contract["hint"]),
                          "status": "pending"}
    if recipe_id in {"selector", "selector_group"} and bindings.get("consumers"):
        draft["placement"]["consumers"] = [
            consumer.get("client_ref") if isinstance(consumer, Mapping) else consumer
            for consumer in bindings["consumers"]
        ]
    if "prepared_data" in bindings and draft["object_type"] != "control_node":
        draft["placement"]["source_kind"] = "prepared"
    if recipe_id == "kpi_sparkline" and (bindings.get("calendar_window") or (
            contract["kpi"]["sparkline"] and contract["comparison"]["enabled"] is not False)):
        height = contract["geometry"]["height"]
        if type(height) is not int or height < 1:
            raise InputContractError("/presentation/geometry/height: a KPI card needs a positive grid height in whole rows")
        draft["placement"]["suggested_height"] = height
    if table_height is not None:
        draft["placement"]["suggested_height"] = table_height
    if recipe_id == "tab_navigation":
        from datalens_dev_mcp.dashboard.navigation import navigation

        menu, draft["placement"]["navigation"] = navigation(bindings)
        bindings = {**bindings, "prepared_data": menu}
    renderer_name = recipe.get("renderer")
    renderer_text = ""
    if renderer_name:
        renderer_text = _packaged_js(str(renderer_name))
        variant = draft["object_type"]
        draft["variant"] = variant
        renderer_contract = contract
        if recipe_id == "kpi_sparkline":
            renderer_contract = deepcopy(contract)
            if (isinstance(metric, Mapping) and metric.get("label")
                    and contract["kpi"].get("sparkline") is False
                    and contract["comparison"].get("enabled") is False):
                renderer_contract["kpi"]["metric_label"] = metric["label"]
            renderer_contract["hint"]["enabled"] = (
                bool(contract["hint"].get("enabled")) and contract["hint"].get("owner") == "body"
            )
        from datalens_dev_mcp.editor.formatting import format_editor_payload

        draft["tabs"], helpers = _binding_tabs(str(variant), renderer_contract, bindings, recipe_id=recipe_id)
        draft = format_editor_payload(draft, str(variant))
        # The renderer ends in a semicolon, the exporter in a function declaration.
        # Only the following complete statements contain per-chart data or JavaScript.
        main = "controls.js" if variant == "control_node" else "prepare.js"
        prefix = [renderer_text] if main == "controls.js" else [renderer_text, _packaged_js("raw_data.js")]
        draft["tabs"][main] = "\n".join([*prefix, *helpers, draft["tabs"][main]])
        draft["name"] = contract["object_name"]["value"] or str(
            (bindings.get("parameter") or {}).get("name") or recipe_id
        )
        draft["client_ref"] = str(bindings.get("client_ref") or recipe_id)
    return {
        "ok": True,
        "recipe_id": recipe_id,
        "draft": draft,
        "warnings": [*defaults.get("warnings", []), *template_notices],
        "files": {},
        "summary": {
            "technology": technology,
            "object_type": draft["object_type"],
            "visual_contract": contract,
            "renderer_reused": bool(renderer_name),
            **({"template": bindings["template"]} if bindings.get("template") else {}),
            "source_plan": (bindings.get("source") or {}).get("source_plan", {
                "kind": ((bindings.get("source") or {}).get("source_kind", "custom")
                         if bindings.get("source") else "prepared" if "prepared_data" in bindings else "native"),
                "dependencies": "unverified" if bindings.get("source") else "declared",
            }),
            "network_calls": 0,
            "datalens_writes": 0,
        },
        "defaults": defaults,
    }, renderer_text


_NON_ADDITIVE = frozenset({
    "ratio", "share", "average", "avg", "count_distinct", "countd", "distinct", "unique", "uniq", "uniqexact",
    "percent", "median", "quantile", "percentile", "nonadditive",
})


def _can_total(metric: Mapping) -> bool:
    aggregation = str(metric.get("aggregation") or metric.get("role") or "sum").lower()
    return (aggregation not in _NON_ADDITIVE and metric.get("additive") is not False and metric.get("unit") != "%"
            and not metric.get("value_scale") and metric.get("number_kind") != "unit_price")


def _number_kind(metric: Mapping) -> str | None:
    kind = metric.get("number_kind")
    if kind is None and str(metric.get("aggregation", "")).lower() in (
        "count", "count_distinct", "countd", "distinct", "unique", "uniq", "uniqexact"
    ):
        return "count"
    if kind is not None and kind not in ("count", "volume", "unit_price"):
        raise ValueError("metric/number_kind must be count, volume or unit_price")
    return kind


def _wizard_options(wizard: dict, bindings: Mapping, contract: Mapping) -> None:
    """Propagate only declared native options and explicit measure semantics."""
    wizard.update(deepcopy(bindings.get("native", {})))
    fields = [bindings.get("metric"), bindings.get("comparison"), *bindings.get("measures", []),
              *bindings.get("columns", [])]
    additive = True
    for item in fields:
        if not isinstance(item, Mapping) or not item.get("field_guid"):
            continue
        if not _can_total(item):
            additive = False
        scale = item.get("value_scale")
        if scale is None and item is bindings.get("comparison"):
            scale = (bindings.get("metric") or {}).get("value_scale")
        if scale is not None:
            if scale not in {"fraction", "percent"}:
                raise ValueError("value_scale must identify fraction or percent")
            fmt = {"format": "percent"} if scale == "fraction" else {"postfix": "%"}
            fmt["precision"] = item.get("precision", contract["labels"].get("percent_precision", 1))
            wizard.setdefault("formats", {}).setdefault(item["field_guid"], fmt)
            additive = False
        elif kind := _number_kind(item):
            # Wizard has one fixed precision per field, including its tooltip.
            digits = item.get("precision", 2 if kind == "unit_price" else 0)
            wizard.setdefault("formats", {}).setdefault(item["field_guid"], {"precision": digits})
    if "table" in wizard:
        if "row_count" in bindings:
            wizard["row_count"] = bindings["row_count"]
            wizard["table"]["pagination"] = bindings["row_count"] > wizard["table"]["page_size"]
        if not additive:
            if "totals" in wizard["table"]:
                wizard["table"]["totals"] = False
            if "subtotals" in wizard:
                wizard["subtotals"] = []


def _time_comparison_draft(bindings: Mapping[str, Any], contract: Mapping[str, Any]) -> dict[str, Any]:
    dataset_id = bindings.get("dataset_id")
    name = contract["object_name"]["value"]
    if not isinstance(dataset_id, str) or not dataset_id.strip() or not name:
        raise ValueError("time_comparison requires dataset_id and object_name or metric label")
    refs = {}
    for key in ("date", "metric", "comparison"):
        value = bindings[key]
        if not isinstance(value, Mapping) or not isinstance(value.get("field_guid"), str) or not value["field_guid"]:
            raise ValueError(f"{key} requires an explicit field_guid; comparison formulas are not inferred")
        refs[key] = value["field_guid"]
    comparison = bindings["comparison"]
    if not comparison.get("method") or not comparison.get("alignment"):
        raise ValueError("comparison requires explicit method and alignment semantics")
    if refs["comparison"] == refs["metric"]:
        raise ValueError("current and comparison must be distinct fields")
    title = contract["visible_title"]
    return {
        "name": name,
        "client_ref": str(bindings.get("client_ref") or "time_comparison"),
        "wizard": {
            "visualization": "line",
            "measure_colors": {refs["metric"]: ACTUAL, refs["comparison"]: TARGET},
            "dataset_id": dataset_id,
            "roles": {"x": [refs["date"]], "y": [refs["metric"], refs["comparison"]],
                      **({"labels": [refs["metric"], refs["comparison"]]} if contract["labels"]["visible"] else {})},
            "title": str(title.get("text") or name),
            "title_mode": "show" if title.get("visible") and title.get("owner") == "chart" else "hide",
            "grid": {"x": contract["axes_gridlines"]["x_grid"], "y": contract["axes_gridlines"]["y_grid"]},
            "legend": "hide" if contract["legend"]["mode"] == "hidden" else "show",
            "sort": deepcopy(bindings.get("sort") or [{"field_guid": refs["date"], "direction": "asc"}]),
        },
    }


def _pivot_draft(bindings: Mapping[str, Any], contract: Mapping[str, Any]) -> dict[str, Any]:
    dataset_id = bindings.get("dataset_id")
    name = contract["object_name"]["value"]
    if not isinstance(dataset_id, str) or not dataset_id.strip() or not name:
        raise ValueError("cross_tab_totals requires dataset_id and object_name")
    roles = {}
    for source, role in (("rows", "rows"), ("columns", "columns"), ("measures", "measures")):
        values = bindings[source]
        if not isinstance(values, list) or not values:
            raise ValueError(f"cross_tab_totals requires nonempty {source}")
        if any(
            not isinstance(v, Mapping) or not isinstance(v.get("field_guid"), str) or not v["field_guid"]
            for v in values
        ):
            raise ValueError(f"{source} require field_guid from Dataset readback")
        roles[role] = [v["field_guid"] for v in values]
    title, table = contract["visible_title"], contract["table"]
    if table.get("total_position") not in {"bottom_and_right", "none"}:
        raise ValueError("cross_tab_totals supports bottom_and_right or none")
    return {
        "name": name,
        "client_ref": str(bindings.get("client_ref") or "cross_tab_totals"),
        "wizard": {
            "visualization": "pivot_table",
            "dataset_id": dataset_id,
            "roles": roles,
            "title": str(title.get("text") or name),
            "title_mode": "show" if title.get("visible") and title.get("owner") == "chart" else "hide",
            "subtotals": [roles["rows"][0], roles["columns"][0]] if table.get("total_position") != "none" else [],
            "table": {
                "pagination": table.get("pagination", True),
                "page_size": table.get("page_size", 100),
                "size": table.get("size", "m"),
            },
            "sort": deepcopy(bindings.get("sort") or []),
        },
    }


def _categorical_bar_draft(bindings: Mapping[str, Any], contract: Mapping[str, Any]) -> dict[str, Any]:
    dataset_id = bindings.get("dataset_id")
    name = contract["object_name"]["value"]
    if not isinstance(dataset_id, str) or not dataset_id.strip() or not name:
        raise ValueError("categorical_bar requires dataset_id and object_name or metric label")
    refs = {}
    for key in ("category", "metric"):
        value = bindings[key]
        if not isinstance(value, Mapping) or not isinstance(value.get("field_guid"), str) or not value["field_guid"]:
            raise ValueError(f"{key} requires a field_guid from Dataset readback")
        refs[key] = value["field_guid"]
    # Horizontal bars: measure X, category Y (not the column-chart mapping).
    roles = {"x": [refs["metric"]], "y": [refs["category"]]}
    if contract["labels"].get("visible"):
        roles["labels"] = [refs["metric"]]
    title = contract["visible_title"]
    return {
        "name": name,
        "client_ref": str(bindings.get("client_ref") or "categorical_bar"),
        "wizard": {
            "visualization": "bar",
            "dataset_id": dataset_id,
            "roles": roles,
            "title": str(title.get("text") or name),
            "title_mode": "show" if title.get("visible") and title.get("owner") == "chart" else "hide",
            "grid": {"x": contract["axes_gridlines"]["x_grid"], "y": contract["axes_gridlines"]["y_grid"]},
            "legend": "hide" if contract["legend"]["mode"] in {"hidden", "dynamic_series"} else "show",
            **({"labels_position": contract["labels"].get("position", "outside")} if contract["labels"]["visible"] else {}),
            "sort": deepcopy(bindings.get("sort") or []),
        },
    }


def _native_table_draft(bindings: Mapping[str, Any], contract: Mapping[str, Any]) -> dict[str, Any]:
    dataset_id = bindings.get("dataset_id")
    name = contract["object_name"]["value"]
    if not isinstance(dataset_id, str) or not dataset_id.strip() or not name:
        raise ValueError("native_detail_table requires dataset_id and object_name")
    columns = bindings["columns"]
    if not isinstance(columns, list) or not columns:
        raise ValueError("native_detail_table requires nonempty columns with field_guid")
    guids, titles = [], {}
    for column in columns:
        if not isinstance(column, Mapping) or not isinstance(column.get("field_guid"), str) or not column["field_guid"]:
            raise ValueError("each native table column requires field_guid from Dataset readback")
        guid = column["field_guid"]
        if guid in guids:
            raise ValueError("native table columns must have distinct field GUIDs")
        guids.append(guid)
        if column.get("label"):
            titles[guid] = str(column["label"])
    title = contract["visible_title"]
    table = contract["table"]
    return {
        "name": name,
        "client_ref": str(bindings.get("client_ref") or "native_detail_table"),
        "wizard": {
            "visualization": "flat_table",
            "dataset_id": dataset_id,
            "roles": {"columns": guids},
            "column_titles": titles,
            "title": str(title.get("text") or name),
            "title_mode": "show" if title.get("visible") and title.get("owner") == "chart" else "hide",
            "table": {
                "pagination": table.get("pagination", True),
                "page_size": table.get("page_size", 100),
                "totals": table.get("total_position") == "bottom",
                "size": table.get("size", "m"),
            },
            "sort": deepcopy(bindings.get("sort") or []),
        },
    }


def _apply_profile(contract: Mapping[str, Any], values: Mapping[str, Any]) -> dict[str, Any]:
    result = deepcopy(dict(contract))
    if isinstance(values.get("visible_title"), Mapping):
        result["visible_title"] = _deep_merge(result["visible_title"], values["visible_title"])
    if isinstance(values.get("hint"), Mapping):
        result["hint"] = _deep_merge(result["hint"], values["hint"])
    result["locale"] = values["locale"]
    if values.get("theme"):
        result["states_theme"]["theme"] = values["theme"]
    if values.get("spacing") is not None:
        result["geometry"]["spacing"] = values["spacing"]
    for key in result:
        if isinstance(values.get(key), Mapping):
            result[key] = _deep_merge(result[key], values[key])
    return result


def _kpi_semantics(contract: Mapping[str, Any], bindings: Mapping[str, Any], values: Mapping[str, Any]) -> dict[str, Any]:
    """Metric semantics seed defaults; accepted profiles/reference/explicit values win."""
    result = deepcopy(dict(contract))
    metric = bindings.get("metric") if isinstance(bindings.get("metric"), Mapping) else {}
    configured = values.get("kpi") if isinstance(values.get("kpi"), Mapping) else {}
    allowed = {
        "direction": {"higher_is_better", "lower_is_better", "neutral"},
        "delta_kind": {"relative", "absolute", "percentage_points"},
        "value_scale": {"fraction", "percent", None},
    }
    for key, choices in allowed.items():
        value = configured.get(key, metric.get(key, result["kpi"].get(key)))
        if not isinstance(value, (str, type(None))) or value not in choices:
            raise ValueError(f"kpi {key} must be one of {sorted(str(item) for item in choices)}")
        result["kpi"][key] = value
    if result["kpi"]["delta_kind"] == "percentage_points" and not result["kpi"]["value_scale"]:
        raise ValueError("kpi percentage_points requires value_scale fraction or percent")
    if result["kpi"]["value_scale"]:
        result["labels"]["unit"] = "%"
        result["tooltip"]["unit"] = "%"
    if (result["kpi"]["delta_kind"] == "relative" and result["labels"]["unit"] != "%"
            and "percent_precision" not in values.get("labels", {}) and metric.get("precision") == 0):
        result["labels"]["percent_precision"] = 1
    if "height" not in values.get("geometry", {}):
        # A caption and value need five grid rows including the widget title.
        # Leave existing dashboard coordinates and explicit profile choices alone.
        comparison = result["comparison"]["enabled"] is not False
        trend = result["kpi"]["sparkline"] is not False
        if bindings.get("calendar_window"):
            result["geometry"]["height"] = 5 + int(comparison) + int(trend)
        elif comparison and trend:
            result["geometry"]["height"] = 8
    return result


def _bind_contract(contract: Mapping[str, Any], bindings: Mapping[str, Any],
                   overrides: Mapping[str, Any]) -> dict[str, Any]:
    result = deepcopy(dict(contract))
    metric = bindings.get("metric") if isinstance(bindings.get("metric"), Mapping) else {}
    object_name = bindings.get("object_name") or result["object_name"].get("value") or metric.get("label") or ""
    result["object_name"]["value"] = str(object_name)
    if metric:
        if not result["visible_title"].get("text"):
            result["visible_title"]["text"] = str(metric.get("label") or "")
        if "unit" not in overrides.get("labels", {}):
            result["labels"]["unit"] = metric.get("unit") or result["labels"].get("unit")
        result["tooltip"]["unit"] = metric.get("unit") or True
    if (result["labels"].get("compact_millions") and "precision" not in overrides.get("labels", {})
            and re.fullmatch(r"млн\s*(?:₽|руб\.?|рублей|RUB|USD|EUR|\$|€)|(?:USD|EUR|RUB)\s+million",
                             str(result["labels"].get("unit")).strip(), re.IGNORECASE)):
        result["labels"]["precision"] = 1
    labels = result["labels"]
    configured = overrides.get("labels", {})
    kind = _number_kind(metric)
    scale = metric.get("value_scale")
    if scale not in (None, "fraction", "percent"):
        raise ValueError("metric/value_scale must be fraction or percent")
    if kind == "unit_price" and "abbreviation" not in configured:
        labels["abbreviation"] = "none"
    if kind and scale:
        raise ValueError("Use either metric/number_kind or metric/value_scale")
    if "precision" not in configured and type(metric.get("precision")) is not int:
        # The source already returns thousands. A count in pieces still uses whole numbers.
        thousands = re.fullmatch(
            r"(?:тыс\.?|thousand)(?:\s+(?:[^\W\d_]+\.?|[₽$€]))?|(?:RUB|USD|EUR)\s+thousand",
            str(labels.get("unit")).strip(), re.IGNORECASE,
        )
        if thousands and not scale and kind != "unit_price":
            labels["precision"] = 1
        elif kind:
            labels["precision"] = 0 if kind == "count" else 2
            if kind == "volume":
                labels["compact_volume"] = True
    if scale or metric.get("unit") == "%":
        labels["value_scale"] = scale or "percent"
        labels["unit"] = "%"
        result["tooltip"]["unit"] = "%"
        if "percent_precision" not in configured:
            labels["percent_precision"] = 1
            labels["adaptive_percent"] = type(metric.get("precision")) is not int
        if "small_percent" not in configured:
            labels["small_percent"] = False
    if type(metric.get("precision")) is int:
        if "precision" not in overrides.get("labels", {}):
            result["labels"]["precision"] = max(0, min(10, metric["precision"]))
        if "percent_precision" in result["labels"] and "percent_precision" not in overrides.get("labels", {}):
            result["labels"]["percent_precision"] = max(0, min(6, metric["precision"]))
    if isinstance(bindings.get("hint"), str) and not result["hint"].get("text"):
        result["hint"]["text"] = bindings["hint"]
    if "text" in result["hint"]:
        result["hint"]["text"] = hint_text(result["hint"]["text"])
    group = bindings.get("group")
    if isinstance(group, Mapping) and group.get("label") and "first_column_label" not in overrides.get("table", {}):
        result["table"]["first_column_label"] = str(group["label"])
    result["table"]["totals_additive"] = _can_total(metric)
    comparison = bindings.get("comparison") if isinstance(bindings.get("comparison"), Mapping) else {}
    if comparison:
        result["comparison"] = _deep_merge(result["comparison"], comparison)
        result["comparison"] = _deep_merge(result["comparison"], overrides.get("comparison", {}))
    parameter = bindings.get("parameter") if isinstance(bindings.get("parameter"), Mapping) else {}
    if parameter:
        if not result["visible_title"].get("text"):
            result["visible_title"]["text"] = str(parameter.get("label") or parameter.get("title") or "")
        result["selector"] = _deep_merge(
            result["selector"],
            {
                "param_name": parameter.get("name", ""),
                "type": parameter.get("type", "string"),
                "default": parameter.get("default"),
            },
        )
    if isinstance(bindings.get("consumers"), list):
        result["selector"]["consumers"] = list(bindings["consumers"])
    if isinstance(bindings.get("columns"), list):
        result["table"]["columns"] = deepcopy(bindings["columns"])
        for column in result["table"]["columns"]:
            if isinstance(column, dict) and "hint" in column:
                column["hint"] = hint_text(column["hint"])
    return result


def _object_type_for(recipe: Mapping[str, Any], technology: str) -> str:
    if technology in {"advanced_chart", "advanced-chart_node"}:
        return "advanced-chart_node"
    if technology in {"selector", "control_node"}:
        return "control_node"
    if technology in {"table", "table_node"}:
        return "table_node"
    if technology in {"gravity", "d3_node"}:
        return "d3_node"
    if technology in {"markdown", "markdown_node"}:
        return "markdown_node"
    return str(recipe["object_type"])


def _binding_tabs(
    variant: str,
    contract: Mapping[str, Any],
    bindings: Mapping[str, Any],
    *,
    recipe_id: str | None = None,
) -> tuple[dict[str, str], list[str]]:
    helpers: list[str] = []
    tabs = {
        "meta.json": json.dumps({"variant": variant}, sort_keys=True),
        "params.js": "module.exports = {};\n",
    }
    if variant == "control_node" and recipe_id == "selector":
        parameter = bindings.get("parameter") or {}
        name = parameter.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError("selector requires a parameter name")
        switch = parameter.get("type") == "switch"
        options = bindings.get("options")
        if switch:
            if options is not None or contract["selector"]["mode"] == "multi":
                raise ValueError("selector switch requires two boolean states without options or multi")
            options = ["true", "false"]
        if not isinstance(options, list):
            raise ValueError("selector requires explicit options; dynamic sources need a source-backed draft")
        normalized = []
        for option in options:
            if isinstance(option, Mapping):
                if "value" not in option or "title" not in option:
                    raise ValueError("selector options require title and value")
                normalized.append({"title": str(option["title"]), "value": str(option["value"])})
            elif isinstance(option, (str, int, float)) and not isinstance(option, bool):
                normalized.append({"title": str(option), "value": str(option)})
            else:
                raise TypeError("selector option must be a scalar or title/value object")
        if len({option["value"] for option in normalized}) != len(normalized):
            raise ValueError("selector option values must be unique")
        default = parameter.get("default")
        defaults = default if isinstance(default, list) else ([] if default is None else [default])
        if switch:
            defaults = defaults or [False]
            if any(type(value) is not bool and value not in ("true", "false") for value in defaults):
                raise ValueError("selector switch requires a boolean default")
            defaults = [str(value).lower() for value in defaults]
        else:
            defaults = [str(value) for value in defaults]
        if any(value not in {option["value"] for option in normalized} for value in defaults):
            raise ValueError("selector default must be present in options")
        if contract["selector"]["mode"] != "multi" and len(defaults) > 1:
            raise ValueError("single selector cannot have multiple defaults")
        if not contract["selector"]["clear"] and not defaults:
            raise ValueError("required selector needs a default")
        tabs["meta.json"] = "{}"
        tabs["params.js"] = "// Начальное значение селектора до выбора на дашборде.\nmodule.exports = " + json.dumps({name: defaults}, ensure_ascii=False, sort_keys=True) + ";\n"
        tabs["controls.js"] = (
            "module.exports = module.exports("
            + json.dumps(normalized, ensure_ascii=False, sort_keys=True)
            + ", "
            + json.dumps(contract, ensure_ascii=False, sort_keys=True)
            + ");\n"
        )
        return tabs, helpers
    else:
        source = bindings.get("source")
        params = template_params(bindings) if recipe_id in {"kpi_sparkline", "period_series"} else {}
        if recipe_id == "tab_navigation":
            params[bindings["parameter_name"]] = []
        pagination = source.get("pagination") if isinstance(source, Mapping) else None
        if pagination and variant != "advanced-chart_node":
            raise InputContractError("source/pagination requires an advanced chart")
        if recipe_id == "selector_group":
            params = control_params(bindings["controls"])
        if isinstance(source, Mapping):
            if (
                not isinstance(source.get("meta"), Mapping)
                or not isinstance(source.get("sources_js"), str)
                or not isinstance(source.get("prepare_js"), str)
            ):
                raise TypeError("source requires meta object, sources_js and prepare_js strings")
            tabs["meta.json"] = json.dumps(source["meta"], ensure_ascii=False, sort_keys=True, indent=2)
            source_params = source.get("params") or {}
            if not isinstance(source_params, Mapping):
                raise TypeError("source params must be an object")
            for key, value in source_params.items():
                if key in params and value != params[key]:
                    raise InputContractError(f"/bindings/source/params/{key}: conflicting defaults")
                params[key] = value
            tabs["sources.js"] = source["sources_js"]
            prepared = (
                "(() => { const module = {exports: {}};\n" + source["prepare_js"] + "\nreturn module.exports; })()"
            )
        elif "prepared_data" in bindings and isinstance(bindings["prepared_data"], Mapping):
            tabs["meta.json"] = "{}"
            tabs["sources.js"] = "module.exports = {};\n"
            prepared = json.dumps(bindings["prepared_data"], ensure_ascii=False, sort_keys=True)
        else:
            raise ValueError(
                "Advanced recipe requires explicit source or prepared_data; no placeholder source is generated"
            )
        if params:
            tabs["params.js"] = ("// Начальные значения параметров. Общий селектор меняет их на дашборде.\n"
                                 "module.exports = " + json.dumps(params, ensure_ascii=False, sort_keys=True) + ";\n")
        date = dict(bindings["date"]) if isinstance(bindings.get("date"), Mapping) else {}
        zone = date.get("time_zone")
        if zone and recipe_id in {"period_series", "kpi_sparkline"}:
            helpers.append(_packaged_js("project_day.js"))
        if recipe_id == "heatmap":
            helpers.append(_packaged_js("heatmap_prepare.js"))
            prepared = "prepareMatrix(" + prepared + ")"
        if recipe_id == "kpi_sparkline" and "calendar_window" in bindings:
            helpers.append(_packaged_js("calendar_window.js"))
            prepared = ("calendarWindow(" + prepared + ", " + json.dumps(bindings["calendar_window"], sort_keys=True)
                        + ", " + json.dumps(contract["locale"]) + ", " + json.dumps(zone) + ")")
        if recipe_id == "period_series" or (recipe_id == "kpi_sparkline" and contract["kpi"]["sparkline"]):
            helpers.append(_packaged_js("temporal_prepare.js"))
            if recipe_id == "period_series":
                if "source_grain" in date:
                    date["source_steps"] = SOURCE_STEPS[date["source_grain"]]
                date["template"] = bindings.get("template")
                date["annual_columns"] = (bindings.get("comparison") or {}).get(
                    "method") == "year_over_year_columns"
                metric = bindings.get("metric")
                name = metric.get("label") if isinstance(metric, Mapping) else metric
                date.setdefault("series_label", name or contract["visible_title"]["text"])
                roles = bindings.get("row_fields", {})
                if "target" in roles:
                    date["actual_guid"] = roles["value"]
                    date["target_guid"] = roles["target"]
                date["series_unit"] = contract["labels"]["unit"]
                date["series_precision"] = contract["labels"]["precision"]
                date["locale"] = contract["locale"]
            if (bindings.get("comparison") or {}).get("alignment") == "ordinal":
                date.setdefault("mode", "ordinal")
            prepared = ("prepareTime(" + prepared + ", " + json.dumps(date, sort_keys=True)
                        + ", " + json.dumps(recipe_id) + ")")
        if recipe_id == "selector_group":
            tabs["controls.js"] = (
                "const data = " + prepared + ";\nmodule.exports = module.exports(data, "
                + json.dumps(bindings["controls"], ensure_ascii=False, sort_keys=True) + ", "
                + json.dumps(contract, ensure_ascii=False, sort_keys=True) + ");\n"
            )
            return tabs, helpers
        metric = bindings.get("metric")
        layout = {key: bindings[key] for key in ("view", "x_label", "y_label", "size_label") if key in bindings}
        if recipe_id == "category_chart":
            from datalens_dev_mcp.authoring.template_bindings import category_order

            layout["category_order"] = category_order(bindings, contract)
        if isinstance(metric, Mapping):
            layout["direction"] = metric.get("direction", "neutral")
            layout["measure"] = metric.get("field_guid", "")
            if recipe_id == "part_to_whole":
                layout["measureLabel"] = metric.get("label", "")
        extra = ""
        if recipe_id in {"category_chart", "part_to_whole", "distribution", "sankey"}:
            extra = ", " + json.dumps(layout, ensure_ascii=False, sort_keys=True)
        elif recipe_id == "heatmap":
            label = metric.get("label") if isinstance(metric, Mapping) else metric
            extra = ", " + json.dumps(label or "", ensure_ascii=False)
        tabs["prepare.js"] = (
            "// Одну и ту же выборку используем для проверки данных и для визуализации.\n"
            + "const chartData = " + prepared + ";\n"
            + "const presentation = " + json.dumps(contract, ensure_ascii=False, sort_keys=True) + ";\n"
            + "publishChartData(chartData, presentation, " + json.dumps(recipe_id) + ");\n"
            + "module.exports = module.exports(chartData, presentation" + extra + ");\n"
        )
        if variant == "table_node":
            options = {"paginator": {"enabled": contract["table"]["pagination"]}, "size": contract["table"]["size"]}
            tabs["config.js"] = "module.exports = " + json.dumps(options, sort_keys=True) + ";\n"
        else:
            tabs["controls.js"] = "module.exports = {controls: []};\n"
            if pagination:
                if pagination["parameter"] not in params:
                    raise InputContractError("source/pagination requires a matching source parameter")
                tabs["controls.js"] = (_packaged_js("page_controls.js") + "\nmodule.exports = pageControls("
                                       + json.dumps(pagination, ensure_ascii=False, sort_keys=True)
                                       + ", " + json.dumps(contract["locale"]) + ");\n")
    return tabs, helpers


def _check_interactive_rows(family, data):
    """Check literal rows at compile time. Query results are checked in the packaged renderer."""
    rows = data.get("rows")
    if not isinstance(rows, list) or not all(isinstance(row, Mapping) for row in rows):
        raise InputContractError(f"{family} needs a list of rows")
    if family == "geo_bubbles":
        limits = data.get("thresholds")
        if (not isinstance(limits, list) or len(limits) != 2
                or not all(type(n) in (float, int) for n in limits) or not limits[0] < limits[1]):
            raise InputContractError("geo_bubbles needs two increasing thresholds")
        if any(not {"label", "value", "size"} <= set(row) for row in rows):
            raise InputContractError("geo_bubbles requires a label, value and size per row")
        return
    columns = data.get("columns")
    if not isinstance(columns, list) or not columns or not all(
        isinstance(col, Mapping) and col.get("label") and
        col.get("direction", "neutral") in ("higher_is_better", "lower_is_better", "neutral") for col in columns
    ):
        raise InputContractError(f"{family} needs named columns and known directions")
    ranking = family == "diverging_bars"
    count = data.get("bands", len(columns)) if ranking else data.get("dimensions", 1)
    if type(count) is not int or not 1 <= count <= len(columns) - int(not ranking):
        raise InputContractError(f"{family} needs valid bands or leading dimensions")
    for row in rows:
        values = row.get("values")
        if not isinstance(values, list) or len(values) != len(columns):
            raise InputContractError(f"{family} needs one value per column")
        if ranking and (row.get("label") is None or any(type(v) not in (int, float) for v in values if v is not None)):
            raise InputContractError("diverging_bars needs a label and numeric measures")
        if not ranking and "text" in row and (not isinstance(row["text"], list) or len(row["text"]) != len(columns)):
            raise InputContractError("interactive_table needs one display string per column")


def _validate_prepared_data(recipe_id: str, bindings: Mapping[str, Any],
                            contract: Mapping[str, Any] | None = None) -> None:
    prepared = bindings.get("prepared_data")
    if recipe_id in ("interactive_table", "diverging_bars", "geo_bubbles") and isinstance(prepared, Mapping):
        _check_interactive_rows(recipe_id, prepared)
        return
    if not isinstance(prepared, Mapping) or not prepared or bindings.get("calendar_window"):
        return
    if recipe_id == "heatmap":
        if "rows" in prepared and bindings.get("template"):
            return
        rows, columns, values = (prepared.get(key) for key in ("row_labels", "column_labels", "values"))
        if (not isinstance(rows, list) or not isinstance(columns, list) or not isinstance(values, list)
                or len(values) != len(rows) or len(rows) * len(columns) > 10000
                or any(not isinstance(row, list) or len(row) != len(columns) for row in values)):
            raise ValueError("heatmap requires aligned row_labels, column_labels and values, at most 10000 cells")
        return
    if recipe_id == "weekly_totals_table":
        metric = bindings.get("metric") or {}
        if not _can_total(metric) and (
            "total_values" not in prepared or "grand_total" not in prepared or any(
                "total" not in row for row in prepared.get("rows", [])
            )
        ):
            raise ValueError("non-additive weekly measures require source-computed totals")
        return
    if recipe_id == "period_series":
        if "rows" in prepared:
            if not isinstance(prepared["rows"], list):
                raise ValueError("period_series rows must be an array")
            return
        categories, series = prepared.get("categories"), prepared.get("series")
        if not isinstance(categories, list) or not isinstance(series, list):
            raise ValueError("period_series requires aligned categories and series")
        for item in series:
            if not isinstance(item, Mapping) or item.get("type") not in {"line", "bar"}:
                raise ValueError("period_series requires line/bar series")
            for key in ("values", "comparisonValues", "counts"):
                if (key == "values" or key in item) and (
                    not isinstance(item.get(key), list) or len(item[key]) != len(categories)
                ):
                    raise ValueError("period_series values must be aligned with categories")
        if "periodLabels" in prepared and (
            not isinstance(prepared["periodLabels"], list) or len(prepared["periodLabels"]) != len(series)
            or not all(isinstance(label, str) and label.strip() for label in prepared["periodLabels"])
        ):
            raise ValueError("periodLabels requires one label per series")
        for key in ("comparisonCategories", "currentRanges", "comparisonRanges"):
            if key in prepared and (not isinstance(prepared[key], list) or len(prepared[key]) != len(categories)):
                raise ValueError("period_series periods must be aligned with categories")
        return
    if recipe_id == "kpi_sparkline":
        comparison = (contract or {}).get("comparison", {}).get("enabled") is not False
        sparkline = (contract or {}).get("kpi", {}).get("sparkline", True)
        required = {"value"} | ({"previous"} if comparison else set()) | ({"points"} if sparkline else set())
        if not required.issubset(prepared):
            names = [key for key in ("value", "previous", "points") if key in required]
            expected = ", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else names[0]
            raise ValueError("kpi_sparkline prepared_data requires " + expected)
        points = prepared.get("points", []) if sparkline else []
        if not isinstance(points, list) or any(
            not isinstance(point, Mapping) or "date" not in point or "value" not in point for point in points
        ):
            raise ValueError("kpi_sparkline prepared_data points must contain date/value objects")
        return
    if recipe_id != "comparison_matrix":
        return
    rows = prepared.get("rows")
    if not isinstance(rows, list):
        raise TypeError("comparison_matrix prepared_data rows must be a list")
    if any(not isinstance(row, Mapping) for row in rows):
        raise ValueError("comparison_matrix prepared_data rows must contain objects")
    columns = prepared.get("columns") or []
    if not isinstance(columns, list) or any(not isinstance(column, Mapping) for column in columns):
        raise ValueError("comparison_matrix prepared_data columns must contain objects")
    for column in columns:
        if not isinstance(column.get("key"), str) or not column["key"] or not isinstance(column.get("headers"), list):
            raise ValueError("comparison_matrix prepared_data columns require key and headers")
    for row in rows:
        if "cells" in row:
            cells = row["cells"]
            if not isinstance(cells, list) or any(
                not isinstance(cell, Mapping) or "value" not in cell for cell in cells
            ):
                raise ValueError("comparison_matrix prepared_data cells must contain value objects")
        elif not {"current", "previous"}.issubset(row):
            raise ValueError("comparison_matrix prepared_data rows require cells or current/previous values")
