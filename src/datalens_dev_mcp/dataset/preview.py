from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from copy import deepcopy
from time import perf_counter_ns
from typing import Any, Protocol

from datalens_dev_mcp.api.errors import DataLensApiError
from datalens_dev_mcp.api.private import check_query_output
from datalens_dev_mcp.dataset.contracts import (
    TECHNICAL_MEASURES,
    field_dependencies,
    optional_sql_joins,
    validate_dataset_fields,
)


class PreviewApi(Protocol):
    def read(self, method: str, payload: dict[str, Any]) -> dict[str, Any]: ...


def compile_preview_request(
    *,
    dataset_id: str,
    fields: list[dict[str, Any]],
    columns: list[str],
    filters: list[dict[str, Any]] | None = None,
    sort: list[dict[str, Any]] | None = None,
    params: list[dict[str, Any]] | None = None,
    limit: int = 100,
    offset: int = 0,
    max_pages: int = 1,
    tie_breaker_guids: list[str] | None = None,
) -> dict[str, Any]:
    field_report = validate_dataset_fields(fields, require_unique_titles=False)
    known = {str(field["guid"]) for field in field_report["fields"]}
    issues = list(field_report["issues"])
    normalized_columns = list(dict.fromkeys(str(value).strip() for value in columns if str(value).strip() in known))
    unknown_columns = [str(value) for value in columns if str(value) not in known]
    if unknown_columns:
        issues.append(
            {
                "code": "unknown_dataset_guid",
                "path": "columns",
                "message": "columns must contain exact Dataset field GUIDs: " + ", ".join(unknown_columns),
            }
        )
    if not normalized_columns:
        issues.append(
            {"code": "columns_empty", "path": "columns", "message": "at least one Dataset field GUID is required"}
        )
    normalized_filters: list[dict[str, Any]] = []
    for index, item in enumerate(filters or []):
        guid = str(item.get("guid") or "").strip()
        if guid.lower() in TECHNICAL_MEASURES:
            issues.append(
                {
                    "code": "technical_measure_filter_forbidden",
                    "path": f"filters[{index}].guid",
                    "message": "Measure Names and Measure Values cannot filter a chart",
                }
            )
        elif guid not in known:
            issues.append(
                {
                    "code": "unknown_filter_guid",
                    "path": f"filters[{index}].guid",
                    "message": "filter GUID is not in Dataset readback",
                }
            )
        else:
            normalized_filters.append(dict(item))
    for index, parameter in enumerate(params or []):
        if parameter.get("guid") not in known:
            issues.append({"code": "unknown_parameter_guid", "path": f"params/{index}/guid",
                           "message": "Parameter GUID is not in the selected dataset schema"})
    normalized_sort = [{"guid": item.get("guid", item.get("column")), "direction": item.get("direction")}
                       for item in sort or []]
    if offset > 0 and not normalized_sort:
        issues.append({"code": "offset_requires_sort", "path": "sort", "message": "Positive offset requires sorting"})
    if normalized_sort:
        for guid in tie_breaker_guids or []:
            if guid in normalized_columns and guid not in {item["guid"] for item in normalized_sort}:
                normalized_sort.append({"guid": guid, "direction": "asc"})
    sort_guids = [str(item.get("guid") or "") for item in normalized_sort]
    for index, item in enumerate(normalized_sort):
        guid = str(item.get("guid") or "")
        if guid not in normalized_columns:
            issues.append(
                {
                    "code": "sort_guid_not_selected",
                    "path": f"sort[{index}].guid",
                    "message": "sort GUID must also be selected in columns",
                }
            )
        if item.get("direction") not in {"asc", "desc"}:
            issues.append(
                {
                    "code": "sort_direction_invalid",
                    "path": f"sort[{index}].direction",
                    "message": "sort direction must be asc or desc",
                }
            )
    tie_breakers = list(dict.fromkeys(tie_breaker_guids or []))
    if max_pages > 1 and (not normalized_sort or not tie_breakers):
        issues.append(
            {
                "code": "multipage_sort_not_deterministic",
                "path": "sort",
                "message": "multi-page preview requires sort and an explicit unique tie-breaker GUID",
            }
        )
    if not set(tie_breakers).issubset(set(sort_guids)):
        issues.append(
            {
                "code": "tie_breaker_not_sorted",
                "path": "tie_breaker_guids",
                "message": "every tie-breaker GUID must be present in sort",
            }
        )
    if not 1 <= limit <= 100_000 or offset < 0 or not 1 <= max_pages <= 100:
        issues.append(
            {
                "code": "preview_bound_invalid",
                "path": "limit",
                "message": "limit, offset or max_pages is outside the supported bound",
            }
        )
    request = {"datasetId": dataset_id, "columns": normalized_columns, "limit": limit, "offset": offset}
    if normalized_filters:
        request["filters"] = normalized_filters
    if normalized_sort:
        request["sort"] = normalized_sort
    if params:
        request["params"] = deepcopy(params)
    return {
        "ok": not issues,
        "issues": issues,
        "request": request,
        "max_pages": max_pages,
        "deterministic": bool(normalized_sort and tie_breakers),
    }


def _join_advice(
    links: list[tuple[str, Mapping]], saved: Mapping[str, Mapping], selected: set[str], used: set[str], resolved: bool,
) -> list[dict[str, Any]]:
    """The metadata describes dependencies. Only the actual SQL can establish execution."""
    warnings = []
    direct = {}
    for guid in used:
        field = saved.get(guid, {})
        if field.get("calc_mode") == "direct":
            direct[guid] = field.get("avatar_id")
        elif field.get("calc_mode") not in ("formula", "parameter"):
            resolved = False
        if field.get("valid") is False:
            resolved = False
    for path, link in links:
        right = link.get("right_avatar_id")
        left = link.get("left_avatar_id")
        if (not resolved or not isinstance(right, str) or not right or not isinstance(left, str) or not left
                or left == right or any(avatar not in (left, right) for avatar in direct.values())):
            usage = "unknown"
            message = "По метаданным не удалось определить все зависимости от правой таблицы."
        elif any(avatar == right and guid in selected for guid, avatar in direct.items()):
            usage = "direct"
            message = "В колонках, фильтрах или сортировке есть поле правой таблицы."
        elif right in direct.values():
            usage = "via_formula"
            message = ("Формула зависит от правой таблицы. Даже если поле нужно одной ветке CASE, "
                       "запрос может читать обе таблицы и выполнять JOIN при любом значении параметра.")
        else:
            usage = "not_detected"
            message = "В выбранных полях и их формулах нет явной ссылки на правую таблицу. JOIN все равно возможен."
        warnings.append({"code": "optional_join_unverified", "path": "dataset/" + path,
                         "right_reference": usage, "sql_verified": False,
                         "message": message + " Сверьте фактический SQL для каждого варианта."})
    return warnings


class DatasetPreviewService:
    def __init__(self, api: PreviewApi, *, dataset_query: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
                 saved_fields: Callable[[str], list[dict[str, Any]]] | None = None) -> None:
        self.api = api
        self.dataset_query = dataset_query
        self.saved_fields = saved_fields

    def preview(self, *, saved_dataset: Mapping | None = None, **kwargs: Any) -> dict[str, Any]:
        compiled = compile_preview_request(**kwargs)
        if not compiled["ok"]:
            return compiled
        fields = kwargs["fields"]
        selected = set(compiled["request"]["columns"]) | {
            item["guid"] for key in ("filters", "sort") for item in compiled["request"].get(key, [])}
        links = list(optional_sql_joins(saved_dataset or {}))
        advice = []
        calculated = [(index, field) for index, field in enumerate(fields)
                      if field.get("formula") or field.get("calc_mode") == "formula"]
        if calculated or links:
            metadata = self.saved_fields(kwargs["dataset_id"]) if self.saved_fields else []
            saved = {field["guid"]: field for field in metadata if isinstance(field.get("guid"), str)}
            used, resolved = field_dependencies(saved, selected)
            advice = _join_advice(links, saved, selected, used, resolved)
            # A supplied hidden helper can differ even when the selected CASE itself matches.
            used.update(p["guid"] for p in compiled["request"].get("params", []))
            calculated = [(i, field) for i, field in calculated if field["guid"] in used]
            issues = [{"code": "unsaved_calculated_field", "path": f"fields/{index}/guid",
                       "message": "Preview queries saved provider GUIDs; supplied fields are not saved. "
                                  "Save the calculated field explicitly, then read its current GUID/formula."}
                      for index, field in calculated if field["guid"] not in saved
                      or field.get("formula", "") != saved[field["guid"]].get("formula", "")]
            if issues:
                return {"ok": False, "issues": issues, "evidence": "saved_dataset_metadata" if self.saved_fields
                        else "saved_metadata_unavailable", "query_calls": 0}
        request = dict(compiled["request"])
        rows: list[Any] = []
        pages = 0
        seen = set()
        warnings = []
        order = [request["columns"].index(item["guid"]) for item in request.get("sort", [])]
        if request["offset"] > 0 and not compiled["deterministic"]:
            warnings.append({"code": "pagination_order_unverified", "path": "sort",
                             "message": "Без уникального ключа нельзя подтвердить границы страницы."})
        expected_first = None
        limit = request["limit"]
        pages_limit = int(compiled["max_pages"])
        elapsed_ns = 0
        for page_index in range(pages_limit):
            # Reserve a single look-ahead row to verify the next page, without an extra source query.
            request = {**compiled["request"], "offset": compiled["request"]["offset"] + page_index * limit,
                       "limit": min(100_000, limit + int(page_index + 1 < pages_limit))}
            # Time only the data requests, excluding field discovery and local pagination checks.
            start = perf_counter_ns()
            raw = self.dataset_query(request) if self.dataset_query is not None else self.api.read("getDatasetData", request)
            elapsed_ns += perf_counter_ns() - start
            try:
                page_rows = _rows(raw, columns=request["columns"])
                if len(page_rows) > int(request["limit"]) or any(
                    not isinstance(row, list) or len(row) != len(request["columns"]) for row in page_rows
                ):
                    raise ValueError("getDatasetData response exceeds the requested rows/columns bound")
            except (ValueError, TypeError) as exc:
                raise DataLensApiError(str(exc), method="getDatasetData", remote_code="invalid_response",
                                       stage="response_validation", response_received=True,
                                       dispatch_state="dispatched") from exc
            if page_index:
                if expected_first is None and page_rows:
                    warnings.append({"code": "pagination_boundary_unverified", "path": f"pages/{page_index}",
                                     "message": "Не удалось проверить отсутствие пропусков на границе страниц."})
                elif expected_first is not None and (not page_rows or expected_first != page_rows[0]):
                    warnings.append({"code": "pagination_boundary_changed", "path": f"pages/{page_index}",
                                     "message": "Первая строка страницы изменилась. Возможен пропуск данных."})
            expected_first = page_rows[limit] if len(page_rows) > limit else None
            page_rows = page_rows[:limit]
            if compiled["deterministic"]:
                for row in page_rows:
                    key = json.dumps([row[i] for i in order], sort_keys=True, ensure_ascii=False)
                    if key in seen and not any(w["code"] == "pagination_duplicate" for w in warnings):
                        warnings.append({"code": "pagination_duplicate", "path": f"pages/{page_index}",
                                         "message": "Ключ сортировки повторился. Полнота выборки не подтверждена."})
                    seen.add(key)
            rows.extend(page_rows)
            pages += 1
            if len(page_rows) < limit:
                break
        return {
            "ok": True,
            "columns": list(request["columns"]),
            "rows": rows,
            "page_count": pages,
            "query_elapsed_ms": round(elapsed_ns / 1_000_000, 3),
            "complete": not warnings and len(page_rows) < limit,
            "next_offset": request["offset"] + len(page_rows) if len(page_rows) == limit else None,
            "warnings": warnings + advice,
            "snapshot_consistency": "not_guaranteed" if pages > 1 else "single_page",
            "evidence": "dataset_query_only",
        }


def _rows(raw: Mapping[str, Any], *, columns: list[str]) -> list[Any]:
    value: Any = raw
    while isinstance(value, Mapping) and isinstance(value.get("result"), Mapping):
        value = value["result"]
    if isinstance(value, Mapping) and isinstance(value.get("data"), Mapping):
        value = value["data"]
    rows = value.get("rows") if isinstance(value, Mapping) else None
    if not isinstance(rows, list):
        raise TypeError("getDatasetData response must contain a rows array; malformed is not empty")
    schema = value.get("schema")
    if not isinstance(schema, list) or any(not isinstance(column, Mapping) for column in schema):
        raise TypeError("getDatasetData response must contain a column schema")
    if [column.get("guid") for column in schema] != columns:
        raise ValueError("getDatasetData response schema must match requested column GUIDs and order")
    check_query_output("getDatasetData", {"schema": schema, "rows": rows})
    return list(rows)
