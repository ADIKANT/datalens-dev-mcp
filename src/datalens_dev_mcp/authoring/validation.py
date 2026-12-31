"""Pure batch validation for typed authoring drafts."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from copy import deepcopy
from datetime import UTC
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from datalens_dev_mcp.api.errors import InputContractError
from datalens_dev_mcp.authoring.advice import advice, unique
from datalens_dev_mcp.authoring.artifacts import resolve_artifact
from datalens_dev_mcp.authoring.models import ValidationResult
from datalens_dev_mcp.authoring.template_bindings import SOURCE_STEPS, step_options
from datalens_dev_mcp.dashboard.composition import object_references, validate_dashboard_contract
from datalens_dev_mcp.dataset.contracts import TECHNICAL_MEASURES, extract_dataset_fields, validate_dataset_fields
from datalens_dev_mcp.editor.analysis import exported_parameters, parameter_reads
from datalens_dev_mcp.editor.validation import validate_editor_contract
from datalens_dev_mcp.wizard.native import NATIVE_SETTINGS, WIRE_TYPES, WIZARD_VISUALIZATIONS, apply_native
from datalens_dev_mcp.wizard.roundtrip import WizardProjectionError

# DataLens US verifyEntryName / KEY_REG; confirmed by the cloud provider.
# Explicit ASCII ranges preserve JavaScript \w semantics, unlike Python \w.
_ENTRY_EDGE = r"A-Za-zА-Яа-яЁё0-9_@()%"
_ENTRY_INNER = _ENTRY_EDGE + r".,:;'\u00A0\u180E\u2000-\u200B\u202F\u205F\u3000\uFEFF| \-–—−$*&"
_CLOUD_ENTRY_TYPES = frozenset({
    "dataset", "connection", "wizard_chart", "editor_chart", "ql_chart", "dashboard", "report",
    "advanced-chart_node", "advanced_chart", "table_node", "d3_node", "markdown_node", "control_node",
})


def validate_entry_name(name: str, object_type: str, *, installation: str, base_url: str) -> None:
    """Check only the verified cloud entry route, not workbook or custom servers."""
    if (installation != "yacloud" or urlparse(base_url).hostname != "api.datalens.tech"
            or object_type not in _CLOUD_ENTRY_TYPES):
        return
    if not isinstance(name, str) or not name:
        raise InputContractError("entry name must be a nonempty string")
    for index, character in enumerate(name):
        boundary = index in {0, len(name) - 1}
        allowed = _ENTRY_EDGE if boundary else _ENTRY_INNER
        if re.fullmatch(f"[{allowed}]", character) is None:
            position = " at the start/end" if boundary else ""
            raise InputContractError(
                f"entry name contains invalid character {character!r} (U+{ord(character):04X}){position}; "
                "choose an allowed entry name before provider dispatch. "
                "Start/end: A-Za-zА-Яа-яЁё0-9_@()%; interior also permits "
                "spaces and .,:;'|-–—−$*&. The name was not changed."
            )

EDITOR_OBJECT_TYPES = frozenset(
    {"editor_chart", "advanced-chart_node", "table_node", "d3_node", "markdown_node", "control_node"}
)
WIZARD_SETTINGS = NATIVE_SETTINGS | frozenset(
    {
        "dataset_id",
        "visualization",
        "roles",
        "title",
        "title_mode",
        "table",
        "sort",
        "column_titles",
        "grid",
        "legend",
        "labels_position",
        "subtotals",
        "family", "project_root", "presentation", "grid_reason", "measure_colors", "local_fields",
    }
)
SUPPORTED_OBJECT_TYPES = frozenset({"workbook", "dataset", "wizard_chart", "dashboard", "report", *EDITOR_OBJECT_TYPES})
KNOWN_NOT_CHECKED_TYPES = frozenset({"connection", "ql_chart", "html_page"})


def workbook_title(draft: Mapping[str, Any]) -> str:
    """Resolve a workbook label without applying the Cloud entry key alphabet."""
    if "name" in draft and "title" in draft and draft["name"] != draft["title"]:
        raise InputContractError("Workbook name and title disagree. Supply one title.")
    if "name" in draft or "title" in draft:
        value = draft.get("name", draft.get("title"))
    else:
        contract = draft.get("visual_contract") or draft.get("config")
        label = contract.get("object_name") if isinstance(contract, Mapping) else None
        value = label.get("value") if isinstance(label, Mapping) else None
    if not isinstance(value, str) or not value.strip():
        raise InputContractError("Workbook requires a nonempty name or title")
    return value


def validate_drafts(
    drafts: Sequence[Mapping[str, Any]], *, installation: str = "", base_url: str = "",
    destination: dict[str, Any] | None = None, output_dir: str | None = None, registry: Any = None,
    project_selectors: bool = False,
    clickhouse_columns: dict[str, dict[str, dict[str, str]]] | None = None,
    prepare_queries: bool = False,
    wizard_groupings: dict[str, list[str]] | None = None,
) -> ValidationResult:
    """Validate a concrete authoring batch without contacting DataLens."""
    if not isinstance(drafts, Sequence) or isinstance(drafts, (str, bytes, bytearray)):
        raise TypeError("drafts must be a sequence of inline objects or artifact references")
    if not drafts:
        return {
            "ok": False,
            "items": [],
            "errors": [
                {
                    "code": "batch_empty",
                    "path": "drafts",
                    "message": "validate_drafts requires at least one draft",
                }
            ],
            "provider_writes": 0,
            "proof_level": "static_validity_only",
        }

    if not isinstance(project_selectors, bool):
        raise TypeError("project_selectors requires a boolean")
    if not isinstance(prepare_queries, bool):
        raise TypeError("prepare_queries requires a boolean")
    if wizard_groupings is not None:
        if not prepare_queries:
            raise ValueError("wizard_groupings requires prepare_queries")
        if not isinstance(wizard_groupings, dict) or not all(
            isinstance(k, str) and isinstance(v, list) and all(isinstance(x, str) for x in v)
            for k, v in wizard_groupings.items()
        ):
            raise TypeError("wizard_groupings requires parameter GUIDs mapped to closed lists of strings")
    project_selectors = project_selectors or prepare_queries
    if clickhouse_columns is not None:
        if not project_selectors:
            raise ValueError("clickhouse_columns requires project_selectors")
        if not (isinstance(clickhouse_columns, dict) and all(
                isinstance(tables, dict) and all(isinstance(cols, dict) and
                all(isinstance(t, str) for t in cols.values()) for cols in tables.values())
                for tables in clickhouse_columns.values())):
            raise TypeError("Expected connection, table, column and ClickHouse type mappings")
    if project_selectors:
        if destination is not None or not output_dir or not Path(output_dir).expanduser().is_absolute():
            raise ValueError("project_selectors requires an absolute output_dir and no destination")
    elif (destination is None) != (output_dir is None):
        raise ValueError("wire preparation requires both destination and output_dir")
    advice_registry = registry
    if advice_registry is None and installation == "enterprise":
        from datalens_dev_mcp.api.schemas import OperationRegistry

        advice_registry = OperationRegistry.load(installation)
    resolved: list[dict[str, Any] | None] = []
    items: list[dict[str, Any]] = []
    for index, raw in enumerate(drafts):
        fallback_ref = f"draft-{index}"
        raw_ref = raw.get("client_ref") if isinstance(raw, Mapping) else None
        item = {
            "index": index,
            "client_ref": str(raw_ref or fallback_ref),
            "object_type": "unknown",
            "status": "invalid",
            "checks": [],
            "errors": [],
            "warnings": [],
            "proof_level": "static_validity_only",
        }
        items.append(item)
        if not isinstance(raw, Mapping):
            item["errors"].append(_error("draft_shape_invalid", f"drafts/{index}", "draft must be an object"))
            resolved.append(None)
            continue
        try:
            draft = resolve_artifact(dict(raw))
        except (OSError, ValueError, TypeError) as exc:
            item["errors"].append(_error("artifact_unreadable", f"drafts/{index}/artifact_path", _compact_error(exc)))
            resolved.append(None)
            continue
        if "artifact_path" in raw:
            item["checks"].append("artifact_resolved")
        resolved.append(draft)
        client_ref = draft.get("client_ref")
        if not isinstance(client_ref, str) or not client_ref.strip():
            item["errors"].append(
                _error("client_ref_missing", f"drafts/{index}/client_ref", "draft requires a nonempty client_ref")
            )
        else:
            item["client_ref"] = client_ref
        object_type = draft.get("object_type")
        if isinstance(object_type, str) and object_type.strip():
            item["object_type"] = object_type
        else:
            item["errors"].append(
                _error("object_type_missing", f"drafts/{index}/object_type", "draft requires object_type")
            )

    _validate_client_refs(resolved, items)
    dependency_graph = _validate_dependencies(resolved, items)
    for ref in _cycle_refs(dependency_graph):
        for index, draft in enumerate(resolved):
            if draft is not None and draft.get("client_ref") == ref:
                items[index]["errors"].append(
                    _error("dependency_cycle", f"drafts/{index}/depends_on", "dependency cycle in draft batch")
                )

    for draft, item in zip(resolved, items, strict=True):
        if draft is None:
            continue
        object_type = item["object_type"]
        contract = draft.get("visual_contract")
        object_name = contract.get("object_name") if isinstance(contract, Mapping) else None
        name = draft.get("name") or (object_name.get("value") if isinstance(object_name, Mapping) else None)
        if name is not None:
            try:
                validate_entry_name(name, object_type, installation=installation, base_url=base_url)
            except InputContractError as exc:
                item["errors"].append(_error("entry_name_invalid", f"drafts/{item['index']}/name", str(exc)))
        if object_type in SUPPORTED_OBJECT_TYPES or (
                object_type == "connection" and "connection" in draft) or (object_type == "ql_chart" and "ql" in draft):
            item["warnings"].extend(advice(draft, registry=advice_registry, prefix=f"drafts/{item['index']}/"))
            errors, checks = _validate_supported_draft(draft, object_type, installation=installation, registry=registry)
            item["errors"].extend(errors)
            item["checks"].extend(checks)
            item["status"] = "invalid" if item["errors"] else "valid"
        elif object_type in KNOWN_NOT_CHECKED_TYPES:
            item["status"] = "invalid" if item["errors"] else "not_checked"
            item["warnings"].append(
                _error(
                    "object_type_not_checked",
                    f"drafts/{item['index']}/object_type",
                    f"no static draft validator is available for {object_type}",
                )
            )
        else:
            item["status"] = "unsupported"
            item["errors"].append(
                _error(
                    "object_type_unsupported",
                    f"drafts/{item['index']}/object_type",
                    f"unsupported draft object type: {object_type}",
                )
            )

    _validate_selector_consumers(resolved, items)
    for item in items:
        if item["errors"] and item["status"] == "valid":
            item["status"] = "invalid"

    if project_selectors:
        from datalens_dev_mcp.editor.selector_projection import prepare_selectors

        directory = Path(output_dir).expanduser()
        prepare_selectors(resolved, items, directory, advice_registry)
        if wizard_groupings and sum(i["object_type"] == "dataset" for i in items) != 1:
            raise ValueError("wizard_groupings requires exactly one Dataset and its associated charts")
        for draft, item in zip(resolved, items, strict=True):
            if item["object_type"] == "dataset" and item["status"] == "valid":
                from datalens_dev_mcp.wizard.queries import matching_charts

                charts = matching_charts(draft, resolved, items) if prepare_queries else []
                _prepare_lookups(draft, item, directory, clickhouse_columns or {}, installation, advice_registry,
                                 charts, wizard_groupings, prepare_queries)
            elif (prepare_queries and item["status"] == "valid" and item["object_type"] in EDITOR_OBJECT_TYPES
                  and "draft_reference" not in item):
                _prepare_editor(draft, item, directory, clickhouse_columns, installation, advice_registry)
        if prepare_queries and any(i["object_type"] == "dashboard" for i in items):
            from datalens_dev_mcp.dashboard.query_review import tab_workload

            bound = {i["client_ref"]: (d, i) for d, i in zip(resolved, items, strict=True) if i["status"] == "valid"}
            for draft, item in bound.values():
                if item["object_type"] != "dashboard" or not isinstance(draft.get("dashboard"), Mapping):
                    continue
                rows = tab_workload(draft["dashboard"], bound)
                item["query_preparation"] = {"tab_workload": rows}
                if any(r["shared_datasets"] for r in rows):
                    item["warnings"].append(_error(
                        "wizard_shared_tab", f"drafts/{item['index']}/dashboard/tabs",
                        "Несколько виджетов вкладки используют один датасет. В tab_workload указаны потребители. "
                        "Сверьте запросы чартов, итогов и списков с журналом ClickHouse при открытии вкладки, "
                        "выборе и сбросе фильтра. Замерьте время до готовности всей вкладки отдельно.",
                    ))

    if destination is not None:
        import hashlib
        import os
        from datetime import datetime

        from datalens_dev_mcp import __version__
        from datalens_dev_mcp.api.private import private_temp
        from datalens_dev_mcp.api.sdk_adapter import SDK_VERSION, prepare_dashboard_wire, prepare_wizard_wire

        if set(destination) != {"workbook_id"} or not isinstance(destination["workbook_id"], str) or not destination["workbook_id"]:
            raise ValueError("wire preparation requires exactly one workbook_id destination")
        directory = Path(output_dir).expanduser()
        if not directory.is_absolute():
            raise ValueError("output_dir must be an absolute local path")
        for draft, item in zip(resolved, items, strict=True):
            if item["status"] != "valid":
                continue
            if draft.get("object_type") not in ("dashboard", "wizard_chart"):
                item["status"] = "invalid"
                item["errors"].append(_error(
                    "wire_preparation_failed", f"drafts/{item['index']}/object_type",
                    "Wire preview is available for typed dashboards and v3 Wizard charts. "
                    "Validate this draft without destination and output_dir.",
                ))
                continue
            wizard = draft.get("object_type") == "wizard_chart"
            kind = "wizard" if wizard else "dashboard"
            project = prepare_wizard_wire if wizard else prepare_dashboard_wire
            try:
                wire = project(draft, destination, installation=installation or "yacloud", registry=registry)
            except (ValueError, TypeError) as exc:
                item["status"] = "invalid"
                item["errors"].append(_error("wire_preparation_failed", f"drafts/{item['index']}/{kind}", _compact_error(exc)))
                continue
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            descriptor, filename = private_temp(prefix=f"{kind}-wire-", suffix=".json", dir=directory)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(wire)
            item["prepared_request"] = {
                "method": "createWizardChart" if wizard else "createDashboard", "artifact_path": filename,
                "request_sha256": hashlib.sha256(wire).hexdigest(), "request_bytes": len(wire),
                "runtime_version": __version__, "sdk_version": SDK_VERSION,
                "prepared_at": datetime.now(UTC).isoformat(), "destination": dict(destination),
                "installation": installation or "yacloud", "provider_scope_verified": False,
                "delivery_mode": "save", "wire_mode": "absent_in_create_contract", "proof_level": "static_validity_only", "provider_writes": 0,
                "normalization": "official_sdk_create_converter_and_httpx_json_encoder",
                "runtime_added_fields": ["entry.meta.datalens_dev_mcp_create_id"],
                "wire_scope": "template_before_per_operation_recovery_marker",
                "required_fields": ["entry.name", "entry.workbookId", "entry.data.tabs"],
            }
            if wizard:
                item["prepared_request"].update(
                    runtime_added_fields=[], wire_scope="template_from_supplied_fields",
                    required_fields=["name", "workbookId", "data.sources", "data.visualization"],
                )
            item["checks"].append("sdk_wire_serialization")

    return {
        "ok": all(item["status"] == "valid" for item in items),
        "items": items,
        "warnings": unique([warning for item in items for warning in item["warnings"]]),
        "errors": [],
        "provider_writes": 0,
        "proof_level": "static_validity_only",
    }


def _static_defaults(draft: Mapping[str, Any]) -> dict | None:
    tabs = draft.get("tabs")
    return exported_parameters(tabs.get("params.js")) if isinstance(tabs, Mapping) else None


def _validate_selector_consumers(resolved: list[dict[str, Any] | None], items: list[dict[str, Any]]) -> None:
    readers: dict[str, set[str] | None] = {}
    by_ref = {
        str(draft["client_ref"]): draft
        for draft in resolved
        if draft is not None and isinstance(draft.get("client_ref"), str) and draft["client_ref"]
    }
    for index, draft in enumerate(resolved):
        if draft is None or draft.get("object_type") != "control_node":
            continue
        contract = draft.get("visual_contract") or draft.get("config") or {}
        selector = contract.get("selector") if isinstance(contract, Mapping) else None
        if not isinstance(selector, Mapping):
            continue
        param_name = selector.get("param_name")
        consumers = selector.get("consumers") or []
        step_defaults = None
        control = draft.get("bindings")
        if (draft.get("recipe_id") == "selector" and isinstance(control, Mapping)
                and control.get("template") == "time-step-selector"):
            step_defaults = _static_defaults(draft)
        names = [param_name]
        range_names = set()
        if draft.get("recipe_id") == "selector_group":
            fields = control.get("controls") if isinstance(control, Mapping) else None
            if not isinstance(fields, list):
                continue
            names = [field[k] for field in fields if isinstance(field, Mapping)
                     for k in ("name", "param_to") if k in field]
            range_names = {field[k] for field in fields if isinstance(field, Mapping)
                           and field.get("type") == "range-datepicker"
                           for k in ("name", "param_to") if isinstance(field.get(k), str)}
        if not names or not all(isinstance(k, str) and k for k in names) or not isinstance(consumers, list):
            continue
        for consumer_index, consumer in enumerate(consumers):
            consumer_ref = consumer.get("client_ref") if isinstance(consumer, Mapping) else consumer
            path = f"drafts/{index}/bindings/consumers/{consumer_index}"
            if not isinstance(consumer_ref, str) or consumer_ref not in by_ref:
                items[index]["errors"].append(
                    _error("selector_consumer_missing", path, f"unknown selector consumer: {consumer_ref}")
                )
                continue
            consumer_parameter = consumer.get("parameter") if isinstance(consumer, Mapping) else param_name
            bindings = by_ref[consumer_ref].get("bindings") or {}
            source = bindings.get("source") if isinstance(bindings, Mapping) else None
            params = source.get("params") if isinstance(source, Mapping) else None
            literal = _static_defaults(by_ref[consumer_ref])
            tabs = by_ref[consumer_ref].get("tabs")
            if literal is not None:
                params = literal
            elif isinstance(tabs, Mapping) and tabs.get("params.js"):
                items[index]["warnings"].append(_error(
                    "js_dynamic_params_unverified", path,
                    "Проверьте на данных, что потребитель принимает параметры селектора."))
                if consumer_parameter == param_name:
                    continue
            missing = [k for k in names if not isinstance(params, Mapping) or k not in params]
            if range_names and not missing and isinstance(bindings, Mapping):
                selectors = bindings.get("selectors")
                if isinstance(selectors, list) and any(
                    isinstance(row, Mapping) and row.get("date_input") == "project_calendar_date"
                    and isinstance(row.get("param_name"), str) and row["param_name"] in range_names
                    for row in selectors
                ):
                    items[index]["warnings"].append(_error(
                        "selector_calendar_boundary_review", path,
                        "Календарь передает конец дня в UTC. Часовой пояс проекта может добавить следующий день. "
                        "Для календарных дат используйте date_input=utc_calendar_date. Для моментов времени "
                        "сверьте обе границы в часовом поясе проекта."))
                defaults = _static_defaults(draft)
                if defaults is not None and any(defaults.get(k, []) != params[k] for k in range_names):
                    items[index]["warnings"].append(_error(
                        "selector_range_default_mismatch", path,
                        "Начальные границы календаря и графика различаются. Проверьте первый показ и сброс диапазона."))
            if consumer_parameter != param_name or missing:
                items[index]["errors"].append(
                    _error(
                        "selector_consumer_parameter_unbound",
                        path,
                        f"consumer {consumer_ref} does not declare selector parameter {', '.join(missing or names)}",
                    )
                )
            elif (
                step_defaults is not None and param_name in step_defaults
                and by_ref[consumer_ref].get("recipe_id") == "period_series"
                and literal is not None and literal[param_name] != step_defaults[param_name]
            ):
                items[index]["errors"].append(_error(
                    "selector_default_mismatch", path,
                    f"Match date.default_step on {consumer_ref} to the selector default for {param_name}.",
                ))
            elif step_defaults is not None and by_ref[consumer_ref].get("recipe_id") == "period_series":
                date = bindings.get("date")
                source = date.get("source_grain") if isinstance(date, Mapping) else None
                if isinstance(source, str) and source in SOURCE_STEPS:
                    invalid = [s for s in step_options(control.get("options")) if s not in SOURCE_STEPS[source]]
                    if invalid:
                        items[index]["errors"].append(_error(
                            "selector_source_grain_mismatch", path,
                            f"{consumer_ref} uses {source} totals. Remove incompatible steps: {', '.join(invalid)}.",
                        ))
            elif literal is not None and not by_ref[consumer_ref].get("recipe_id"):
                if consumer_ref not in readers:
                    readers[consumer_ref] = parameter_reads(tabs)
                read = readers[consumer_ref]
                if read is not None and (unused := [k for k in names if k not in read]):
                    items[index]["warnings"].append(_error(
                        "selector_consumer_read_missing", path,
                        f"В коде {consumer_ref} не найдено прямое чтение {', '.join(unused)}. "
                        "Проверьте отбор при выборе значения и после сброса."))


def _validate_client_refs(resolved: list[dict[str, Any] | None], items: list[dict[str, Any]]) -> None:
    counts = Counter(
        draft["client_ref"]
        for draft in resolved
        if draft is not None and isinstance(draft.get("client_ref"), str) and draft["client_ref"]
    )
    duplicate_refs = {ref for ref, count in counts.items() if count > 1}
    for index, draft in enumerate(resolved):
        if draft is not None and draft.get("client_ref") in duplicate_refs:
            items[index]["errors"].append(
                _error(
                    "client_ref_duplicate",
                    f"drafts/{index}/client_ref",
                    f"duplicate client_ref: {draft['client_ref']}",
                )
            )


def _validate_dependencies(resolved: list[dict[str, Any] | None], items: list[dict[str, Any]]) -> dict[str, set[str]]:
    known = {
        str(draft["client_ref"])
        for draft in resolved
        if draft is not None and isinstance(draft.get("client_ref"), str) and draft["client_ref"]
    }
    graph: dict[str, set[str]] = {}
    for index, draft in enumerate(resolved):
        if draft is None or not isinstance(draft.get("client_ref"), str) or not draft["client_ref"]:
            continue
        explicit = draft.get("depends_on") or []
        if not isinstance(explicit, list) or any(not isinstance(value, str) or not value for value in explicit):
            items[index]["errors"].append(
                _error(
                    "dependency_shape_invalid",
                    f"drafts/{index}/depends_on",
                    "depends_on must be an array of nonempty client_ref strings",
                )
            )
            explicit = []
        try:
            dependencies = set(explicit) | object_references(draft)
        except ValueError as exc:
            items[index]["errors"].append(_error("object_reference_invalid", f"drafts/{index}", _compact_error(exc)))
            dependencies = set(explicit)
        missing = sorted(dependencies - known)
        if missing:
            items[index]["errors"].append(
                _error(
                    "dependency_missing",
                    f"drafts/{index}/depends_on",
                    "unknown dependency: " + ", ".join(missing),
                )
            )
        graph[str(draft["client_ref"])] = dependencies & known
    return graph


def _cycle_refs(graph: dict[str, set[str]]) -> set[str]:
    cycles: set[str] = set()
    visiting: list[str] = []
    visited: set[str] = set()

    def visit(ref: str) -> None:
        if ref in visiting:
            cycles.update(visiting[visiting.index(ref) :])
            return
        if ref in visited:
            return
        visiting.append(ref)
        for dependency in graph.get(ref, set()):
            visit(dependency)
        visiting.pop()
        visited.add(ref)

    for ref in graph:
        visit(ref)
    return cycles


def _validate_supported_draft(draft: Mapping[str, Any], object_type: str, *, installation: str = "yacloud",
                              registry: Any = None) -> tuple[list[dict[str, str]], list[str]]:
    errors: list[dict[str, str]] = []
    if object_type == "workbook":
        try:
            workbook_title(draft)
        except InputContractError as exc:
            errors.append(_error("workbook_title_invalid", "name" if "name" in draft else "title", str(exc)))
        if "description" in draft and not isinstance(draft["description"], str):
            errors.append(_error("workbook_description_invalid", "description", "Workbook description must be text"))
        return errors, ["workbook_metadata"]
    if not isinstance(draft.get("name"), str) or not str(draft.get("name")).strip():
        errors.append(_error("object_name_missing", "name", "draft requires a nonempty object name"))
    if object_type in EDITOR_OBJECT_TYPES:
        editor_draft = deepcopy(dict(draft))
        if object_type != "editor_chart":
            editor_draft.setdefault("variant", object_type)
        # Creation validates the full draft even if it was previously checked
        # as a partial source fragment.
        editor_draft["validation_scope"] = "complete_draft"
        if draft.get("recipe_id"):
            from datalens_dev_mcp.authoring.recipes import _assemble_recipe
            from datalens_dev_mcp.editor.formatting import format_editor_payload, same_source

            try:
                bundle, _ = _assemble_recipe(
                    draft["recipe_id"], draft.get("bindings") or {},
                    presentation={**(draft.get("visual_contract") or {}), "technology": draft.get("technology")},
                )
                expected = bundle["draft"]
                if object_type != "editor_chart" and object_type != expected.get("object_type"):
                    errors.append(_error("recipe_payload_drift", "object_type", "compiled recipe object type changed"))
                if editor_draft.get("variant") != expected.get("variant"):
                    errors.append(_error("recipe_payload_drift", "variant", "compiled recipe variant changed"))
                supplied = format_editor_payload(dict(draft), object_type, current=expected)
                tabs = supplied.get("tabs")
                if not isinstance(tabs, Mapping):
                    raise TypeError("A compiled Editor recipe needs a tabs object")
                for tab in sorted(set(tabs) - set(expected.get("tabs", {}))):
                    errors.append(_error("recipe_payload_drift", f"tabs/{tab}", "unexpected tab in a compiled recipe"))
                for tab, source in expected.get("tabs", {}).items():
                    submitted = tabs.get(tab)
                    if submitted == source:
                        continue
                    if tab == "params.js" and (defaults := exported_parameters(source)) is not None:
                        matches = exported_parameters(submitted) == defaults
                    elif tab.endswith(".js") and isinstance(submitted, str):
                        matches = same_source(submitted, source)
                    else:
                        matches = False
                    if not matches:
                        errors.append(_error("recipe_payload_drift", f"tabs/{tab}",
                                             "compiled recipe source differs from its effective contract; recompile or author an explicit custom draft"))
            except (ValueError, TypeError, KeyError) as exc:
                errors.append(_error("recipe_compilation_invalid", "visual_contract", str(exc)))
        if registry is None:
            from datalens_dev_mcp.api.schemas import OperationRegistry

            registry = OperationRegistry.load(installation or "yacloud")
        report = validate_editor_contract(editor_draft, registry=registry)
        errors.extend(deepcopy(report["issues"]))
        return errors, ["editor_static_contract"]
    if object_type == "ql_chart":
        import datalens_sdk as dl

        from datalens_dev_mcp.api.schemas import OperationRegistry
        from datalens_dev_mcp.authoring.ql import prepare_ql

        try:
            cls = dl.DataLensClientEnterprise if installation == "enterprise" else dl.DataLensClientYC
            prepare_ql(cls(http_client=object()), draft["ql"], name=draft["name"],
                       location=dl.EntryLocation.workbook("static"),
                       registry=registry or OperationRegistry.load(installation or "yacloud"))
        except (KeyError, ValueError, TypeError) as exc:
            errors.append(_error("ql_contract_invalid", "ql", str(exc)))
        return errors, ["ql_static_contract"]
    if object_type == "report":
        from datalens_dev_mcp.api.schemas import OperationRegistry
        from datalens_dev_mcp.authoring.reports import prepare_report
        from datalens_dev_mcp.dashboard.composition import bind_object_references

        try:
            spec = draft["report"]
            bound = bind_object_references(spec, {key: "static-" + key for key in object_references(spec)})
            prepare_report(bound, draft["name"], {"workbook_id": "local-validation"},
                           registry or OperationRegistry.load(installation or "yacloud"))
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            errors.append(_error("report_contract_invalid", "report", _compact_error(exc)))
        return errors, ["report_static_contract"]
    if object_type == "connection":
        from datalens_dev_mcp.api.connections import connection_parameters
        from datalens_dev_mcp.api.schemas import OperationRegistry

        try:
            connection_parameters(draft["connection"], draft["name"], registry or OperationRegistry.load(installation or "yacloud"))
        except (KeyError, InputContractError) as exc:
            errors.append(_error("connection_contract_invalid", "connection", str(exc)))
        return errors, ["connection_static_contract"]
    if object_type == "wizard_chart":
        errors.extend(_validate_wizard(draft, installation=installation, registry=registry))
        return errors, ["wizard_static_contract"]
    if object_type == "dataset":
        specification = draft.get("dataset")
        snapshot = draft.get("snapshot")
        if isinstance(specification, Mapping):
            errors.extend(_validate_typed_dataset(specification))
        elif isinstance(snapshot, Mapping):
            fields = extract_dataset_fields(snapshot)
            if not fields:
                errors.append(
                    _error("dataset_fields_missing", "snapshot", "Dataset snapshot requires discoverable typed fields")
                )
            else:
                errors.extend(validate_dataset_fields(fields)["issues"])
        else:
            errors.append(
                _error(
                    "dataset_contract_missing",
                    "dataset",
                    "Dataset draft requires a nested dataset object or a provider snapshot",
                )
            )
        return errors, ["dataset_static_contract"]
    dashboard = draft.get("dashboard")
    if not isinstance(dashboard, Mapping):
        snapshot = draft.get("snapshot")
        if isinstance(snapshot, Mapping):
            from datalens_dev_mcp.api.schemas import OperationRegistry
            from datalens_dev_mcp.api.sdk_adapter import prepare_dashboard_import

            try:
                prepare_dashboard_import(dict(snapshot), registry or OperationRegistry.load(installation or "yacloud"),
                                         adaptive_layout=draft.get("adaptive_layout"))
            except (ValueError, TypeError, KeyError, AttributeError) as exc:
                errors.append(_error("dashboard_compilation_invalid", "snapshot", _compact_error(exc)))
            return errors, ["dashboard_static_contract"]
    if not isinstance(dashboard, Mapping):
        errors.append(
            _error("dashboard_contract_missing", "dashboard", "Dashboard draft requires dashboard or snapshot content")
        )
    else:
        errors.extend(validate_dashboard_contract(dict(dashboard))["issues"])
        if "dashboard" in draft and not errors:
            # Real SDK conversion checks settings, groups, geometry and hints
            # without constructing a provider session or calling build().
            from datalens_dev_mcp.api.sdk_adapter import prepare_dashboard_wire
            from datalens_dev_mcp.dashboard.composition import bind_object_references

            try:
                bound = bind_object_references(dict(dashboard), {ref: ref for ref in object_references(dashboard)})
                prepare_dashboard_wire({**draft, "dashboard": bound}, {"workbook_id": "local-validation"},
                                       installation=installation or "yacloud", registry=registry)
            except (ValueError, TypeError, KeyError) as exc:
                errors.append(_error("dashboard_compilation_invalid", "dashboard", str(exc)))
    return errors, ["dashboard_static_contract"]


def _validate_wizard(draft: Mapping[str, Any], *, installation: str = "yacloud", registry: Any = None) -> list[dict[str, str]]:
    specification = draft.get("wizard")
    if not isinstance(specification, Mapping):
        return [_error("wizard_contract_missing", "wizard", "Wizard draft requires a wizard object")]
    if "expected_sources" in specification and registry is not None and registry.metadata.get("api_version") != "3":
        return [_error("native_feature_unavailable", "wizard/expected_sources",
                       "wizard/expected_sources requires createWizardChart on Public API v3")]
    errors: list[dict[str, str]] = []
    for setting in sorted(set(specification) - WIZARD_SETTINGS):
        errors.append(
            _error(
                "wizard_setting_unsupported",
                f"wizard/{setting}",
                f"unsupported Wizard setting: {setting}; allowed: {', '.join(sorted(WIZARD_SETTINGS))}",
            )
        )
    dataset_id = specification.get("dataset_id")
    object_ref = (
        isinstance(dataset_id, Mapping)
        and set(dataset_id) == {"$object_ref"}
        and isinstance(dataset_id.get("$object_ref"), str)
        and bool(dataset_id["$object_ref"])
    )
    if not (isinstance(dataset_id, str) and dataset_id.strip()) and not object_ref:
        errors.append(_error("wizard_dataset_missing", "wizard/dataset_id", "Wizard draft requires dataset_id"))
    visualization = specification.get("visualization")
    if not isinstance(visualization, str) or visualization not in WIZARD_VISUALIZATIONS:
        errors.append(
            _error(
                "wizard_visualization_unsupported",
                "wizard/visualization",
                f"unsupported Wizard visualization: {visualization or '<missing>'}; "
                f"allowed: {', '.join(sorted(WIZARD_VISUALIZATIONS))}",
            )
        )
    roles = specification.get("roles", {})
    if not isinstance(roles, Mapping) or (not roles and visualization != "geolayer"):
        errors.append(_error("wizard_roles_missing", "wizard/roles", "Wizard draft requires nonempty field roles"))
        return errors
    for role, values in roles.items():
        if not isinstance(role, str) or not isinstance(values, list) or not values:
            errors.append(
                _error("wizard_role_invalid", f"wizard/roles/{role}", "Wizard roles require nonempty GUID arrays")
            )
            continue
        if any(not isinstance(value, str) or not value or value.lower() in TECHNICAL_MEASURES for value in values):
            errors.append(
                _error(
                    "wizard_field_guid_invalid",
                    f"wizard/roles/{role}",
                    "Wizard roles require Dataset GUIDs, not technical measures",
                )
            )
    if not errors:
        from datalens_dev_mcp.wizard.authoring import resolve_wizard_presentation, validate_unbound_wizard

        try:
            fields = draft.get("dataset_fields") or (draft.get("bindings") or {}).get("dataset_fields")
            compiled, _ = resolve_wizard_presentation(specification, registry=registry, dataset_fields=fields or ())
            if compiled["title_mode"] not in {"show", "hide"}:
                raise ValueError("wizard/title_mode: expected show or hide")
            if any(type(value) is not bool for value in compiled.get("grid", {}).values()):
                raise ValueError("wizard/grid: expected boolean settings")
            if set(compiled.get("grid", {})) - {"x", "y", "y2"}:
                raise ValueError("wizard/grid: unsupported axis")
            if compiled.get("labels_position", "auto") not in {"inside", "outside", "auto"}:
                raise ValueError("wizard/labels_position: unsupported position")
            # With readback fields available this runs the same builder and SDK
            # converter as the write route, still without a provider request.
            if fields:
                from datalens_sdk import DataLensClientEnterprise, DataLensClientYC, Dataset, Workbook

                from datalens_dev_mcp.wizard.authoring import prepare_wizard_create

                with (DataLensClientEnterprise if installation == "enterprise" else DataLensClientYC)(http_client=object()) as client:
                    dataset = Dataset(id=str(specification["dataset_id"]), result_schema=tuple(fields))
                    prepare_wizard_create(client, dataset, specification, name=draft["name"],
                                          location=Workbook.workbook("local-validation"), registry=registry)
            else:
                from datalens_dev_mcp.api.schemas import OperationRegistry

                registry = registry or OperationRegistry.load(installation or "yacloud")
                validate_unbound_wizard(compiled)
                if registry.get("createWizardChart").get("legacy_format"):
                    from datalens_dev_mcp.wizard.legacy import validate_legacy_settings

                    validate_legacy_settings(specification)
                else:
                    apply_native(compiled, registry, {"type": WIRE_TYPES.get(visualization, visualization)})
        except WizardProjectionError as exc:
            errors.append(_error(exc.code, exc.path, str(exc)))
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            code = "native_feature_unavailable" if "native_feature_unavailable" in str(exc) else "wizard_compilation_invalid"
            errors.append(_error(code, "wizard", str(exc)))
    return errors


def _prepare_editor(draft, item, directory, schema, installation, registry):
    from datalens_dev_mcp.authoring.artifacts import artifact_reference, write_recipe_bundle
    from datalens_dev_mcp.editor.queries import editor_candidate

    projection = item.get("selector_projection", {})
    indexed = projection.get("reason") == "all_fields_used" and not any(
        v["unavailable"] for v in projection["queries"].values()
    )
    result = editor_candidate(draft, schema, indexed_selector=indexed)
    if result is None:
        return
    candidate, stats = result
    errors, _ = _validate_supported_draft(candidate, item["object_type"], installation=installation, registry=registry)
    if errors:
        item["query_preparation"] = {"status": "unchanged", "reason": "candidate_invalid"}
        return
    files = write_recipe_bundle(directory, "editor", candidate, None)
    item["checks"].append("editor_query_preparation")
    ref = artifact_reference(files["draft.json"])
    if stats.get("filtered_key_sets"):
        item["trial_reference"] = ref
        item["query_preparation"] = dict(stats, status="trial", reason="measure_lookup_keys",
                                         compare=["result", "date_range", "build_rows", "read_bytes",
                                                  "peak_memory", "latency"])
    elif stats.get("partial_measures"):
        # Repeated keys can amortize this aggregate. With a nearly unique
        # input the extra hash table can cost more than the original join.
        item["trial_reference"] = ref
        item["query_preparation"] = dict(stats, status="trial", reason="measure_fact_grain",
                                         compare=["result", "input_rows", "groups", "peak_memory", "latency"])
    else:
        item["draft_reference"] = ref
        item["query_preparation"] = dict(stats, status="projected")


def _prepare_lookups(draft, item, directory, schema, installation, registry, charts, domains, prepare):
    from datalens_dev_mcp.authoring.artifacts import artifact_reference, write_recipe_bundle
    from datalens_dev_mcp.dataset.projection import project_dataset
    from datalens_dev_mcp.dataset.query_review import review_queries
    from datalens_dev_mcp.wizard.queries import chart_candidate, grouped_scope, grouping_consumers, grouping_formulas

    plan = item["selector_projection"] = {}
    projected = project_dataset(draft, schema, plan, domains=domains, formulas=grouping_formulas(charts), charts=charts)
    source_path = f"drafts/{item['index']}/" + ("snapshot/dataset/sources/0" if "snapshot" in draft else "dataset/source")

    def review(source, columns):
        trial = review_queries(source, columns, charts, plan)
        if plan.get("shared_query"):
            item["warnings"].append(_error(
                "wizard_repeated_table", source_path,
                "В общем SQL таблица упоминается несколько раз. В журнале ClickHouse сравните строки и байты, "
                "которые читают чарты, списки и запросы итогов. Замерьте всю вкладку при выборе и сбросе фильтра "
                "по правой таблице. Число упоминаний может отличаться от числа чтений.",
            ))
        return trial

    if projected is None:
        # A checked, single-source import may still be expensive when none of its joins can move.
        if prepare and len(charts) > 1 and plan["reason"] == "no_proven_lookup":
            review(draft, {})
        return
    candidate, replacements, count, periods = projected
    errors, _ = _validate_supported_draft(candidate, "dataset", installation=installation, registry=registry)
    if errors:
        plan["reason"] = "projected_source_invalid"
        return
    prepared = []
    for chart, child in charts:
        result, stats = chart_candidate(chart, _dataset_fields(candidate), replacements)
        if _validate_wizard(result, installation=installation, registry=registry):
            plan["reason"] = "projected_chart_invalid"
            return
        prepared.append((child, result, stats))
    if prepare:
        item["query_preparation"] = {"dynamic_groupings": count, "time_groupings": periods, "matched_charts": len(prepared)}
        if audience := grouping_consumers(draft, charts, domains):
            plan["grouping_consumers"] = audience
        trial = review(candidate, schema)
        if trial is not None:
            issues, _ = _validate_supported_draft(trial, "dataset", installation=installation, registry=registry)
            if not issues:
                files = write_recipe_bundle(directory, "wizard-trial", trial, None)
                item["trial_reference"] = artifact_reference(files["draft.json"])
                item["warnings"].append(_error(
                    "wizard_label_trial", source_path,
                    "В trial_reference есть вариант проверки единственного названия через min и max. "
                    "На ключах с множеством названий он может сократить расход памяти. Сравните с draft_reference "
                    "на реальных группах, включая пустые строки, NULL и разные названия. Проверьте итоги, время "
                    "и пиковую память на всей вкладке до замены.",
                ))
            else:
                plan.pop("single_label_checks")
        if plan.get("retained_key_joins"):
            item["warnings"].append(_error(
                "wizard_lookup_key_filter",
                source_path,
                "В правой части JOIN остался подзапрос IN. При смене фильтра проверьте повторное чтение ключей "
                "и пик памяти. Сужайте набор ключей только после проверки всех периодов, итогов и списков. "
                "Сохраните все записи справочника для каждого выбранного ключа.",
            ))
        if root := plan.get("shared_root"):
            root["charts_without_grouping_rewrite"] = sum(
                not (stats["dynamic_fields"] or stats["date_boundaries"]) for _, _, stats in prepared
            )
            item["warnings"].append(_error(
                "wizard_shared_source_cost",
                source_path,
                "Группировка расширяет общий SQL датасета. Списки и чарты без новой группировки могут замедлиться. "
                "Сравните с вариантом prepare_queries=true без wizard_groupings на исходных черновиках. "
                "Замерьте открытие списков и загрузку всей вкладки при выборе и сбросе фильтров.",
            ))
    periods_only = {k: v for k, v in replacements.items() if isinstance(k, tuple)}
    for (original, _), (child, result, stats) in zip(charts, prepared, strict=True):
        scope = grouped_scope(original, replacements) if stats["dynamic_fields"] else 0
        if scope:
            child["warnings"].append(_error(
                "wizard_grouping_result_size", f"drafts/{child['index']}/wizard/roles",
                "Для расчета ранга, доли от итога или меры в другом разрезе DataLens может запросить все группы, "
                "даже если на экране видны только первые строки. Оцените число групп с учетом периода сравнения. "
                "На самом подробном разрезе начните с одного объекта. Проверьте объем ответа, память каждого запроса, "
                "итог и сброс фильтра. Сохраните исходные условия отбора.",
            ))
        if scope > 1:
            # Isolate the formula change from the cost of the shared Dataset.
            trial, _ = chart_candidate(original, result["dataset_fields"], periods_only)
            if not _validate_wizard(trial, installation=installation, registry=registry):
                alternative = write_recipe_bundle(directory, "wizard-trial", trial, None)
                child["trial_reference"] = artifact_reference(alternative["draft.json"])
                child["warnings"].append(_error(
                    "wizard_grouping_trial", f"drafts/{child['index']}/wizard/roles",
                    "Несколько разрезов могут замедлить расчет сложной меры. В trial_reference сохранены "
                    "исходные формулы разрезов на том же датасете. Сравните значения, итоги, время и память "
                    "при разных сочетаниях разрезов. Публикуйте только проверенный вариант.",
                ))
        files = write_recipe_bundle(directory, "wizard", result, None)
        child["draft_reference"] = artifact_reference(files["draft.json"])
        child["query_preparation"] = stats
        child["checks"].append("wizard_query_preparation")
    item["warnings"].extend(advice(candidate, registry=registry, prefix=f"drafts/{item['index']}/"))
    files = write_recipe_bundle(directory, "wizard", candidate, None)
    item["draft_reference"] = artifact_reference(files["draft.json"])
    item["checks"].append("wizard_projection")
    plan.update(status="projected", reason="optional_lookups")


def _validate_typed_dataset(specification: Mapping[str, Any]) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    from datalens_dev_mcp.dataset.parameters import typed_parameters
    from datalens_dev_mcp.dataset.sources import DATASET_SETTINGS, source_issues

    for setting in sorted(set(specification) - DATASET_SETTINGS):
        errors.append(
            _error(
                "dataset_setting_unsupported",
                f"dataset/{setting}",
                f"unsupported Dataset setting: {setting}",
            )
        )
    connection_id = specification.get("connection_id")
    if not isinstance(connection_id, str) or not connection_id:
        errors.append(
            _error(
                "dataset_connection_missing",
                "dataset/connection_id",
                "typed Dataset requires a nonempty connection_id",
            )
        )
    errors.extend(source_issues(specification))
    fields = specification.get("fields")
    if not isinstance(fields, list) or not fields:
        errors.append(
            _error("dataset_fields_missing", "dataset/fields", "typed Dataset requires a nonempty fields array")
        )
    else:
        for issue in validate_dataset_fields(fields)["issues"]:
            if issue["code"] == "field_title_duplicate":
                issue = {**issue, "path": "dataset/" + issue["path"]}
            errors.append(issue)
        for index, field in enumerate(fields):
            if not isinstance(field, Mapping):
                continue
            kind = str(field.get("kind") or field.get("type") or "").lower()
            if kind not in {"dimension", "measure"}:
                errors.append(
                    _error(
                        "dataset_field_kind_invalid",
                        f"dataset/fields/{index}/kind",
                        "Dataset field kind must be dimension or measure",
                    )
                )
            if not isinstance(field.get("title") or field.get("name"), str) or not (
                field.get("title") or field.get("name")
            ):
                errors.append(
                    _error(
                        "dataset_field_title_missing",
                        f"dataset/fields/{index}/title",
                        "Dataset field requires a nonempty title",
                    )
                )
            formula = field.get("formula")
            if formula is None and (not isinstance(field.get("source"), str) or not field.get("source")):
                errors.append(
                    _error(
                        "dataset_field_source_missing",
                        f"dataset/fields/{index}/source",
                        "Dataset direct field requires a source",
                    )
                )
            elif formula is not None and (not isinstance(formula, str) or not formula):
                errors.append(
                    _error(
                        "dataset_field_formula_invalid",
                        f"dataset/fields/{index}/formula",
                        "Dataset calculation requires a nonempty formula",
                    )
                )
    try:
        typed_parameters(specification)
    except InputContractError as exc:
        errors.append(_error("dataset_parameters_invalid", "dataset/parameters", str(exc)))
    return errors


def _dataset_fields(draft: Mapping[str, Any]) -> list[dict[str, Any]]:
    direct = draft.get("fields")
    if isinstance(direct, list):
        return [dict(value) for value in direct if isinstance(value, Mapping)]
    dataset = draft.get("dataset")
    if isinstance(dataset, Mapping) and isinstance(dataset.get("fields"), list):
        return [dict(value) for value in dataset["fields"] if isinstance(value, Mapping)]
    snapshot = draft.get("snapshot")
    return extract_dataset_fields(snapshot) if isinstance(snapshot, Mapping) else []


def _error(code: str, path: str, message: str) -> dict[str, str]:
    return {"code": code, "path": path, "message": message}


def _compact_error(exc: Exception) -> str:
    if isinstance(exc, OSError):
        return "artifact file is unavailable"
    return str(exc) or type(exc).__name__
