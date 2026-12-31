from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import Any

from datalens_dev_mcp.api.errors import DataLensApiError, InputContractError, dataset_error_code, error_response
from datalens_dev_mcp.dataset.system_parameters import SYSTEM_PARAMETERS

TECHNICAL_MEASURES = frozenset({"measure names", "measure values"})
_LOD_RE = re.compile(r"\b(FIXED|INCLUDE|EXCLUDE)\b", re.IGNORECASE)
_TIME_RE = re.compile(r"\b(AGO|AT_DATE)\s*\(", re.IGNORECASE)
_AGG_RE = re.compile(r"\b(SUM|AVG|MIN|MAX|COUNT|COUNTD|COUNTUNIQUE)\s*\(", re.IGNORECASE)
_FORMULA_NONCODE = re.compile(r"'(?:\\.|''|[^'\\])*'|\"(?:\\.|\"\"|[^\"\\])*\"|/\*[\s\S]*?\*/|--[^\n]*|//[^\n]*|\[[^\]]*\]")


def _formula_code(formula: str, *, retain_fields: bool = False) -> str:
    return _FORMULA_NONCODE.sub(lambda m: m[0] if retain_fields and m[0].startswith("[") else " " * len(m[0]), formula)


def formula_references(formula: str) -> list[str]:
    """References outside comments and quoted strings, in source order."""
    return re.findall(r"\[([^\]]+)\]", _formula_code(formula, retain_fields=True))


def url_target_status(formula: str) -> str | None:
    """Only a complete, literal third argument can be checked without rows."""
    if "URL" not in formula.upper():
        return None
    # Mask strings, comments and fields without changing delimiter offsets.
    calls: list[list[int] | None] = []
    status = None
    for token in re.finditer(r"\bURL\s*\(|[(),]", _formula_code(formula), re.IGNORECASE):
        if token[0].endswith("("):
            calls.append([] if len(token[0]) > 1 else None)
        elif calls and token[0] == ",":
            if calls[-1] is not None:
                calls[-1].append(token.end())
        elif calls:
            commas = calls.pop()
            if commas is None or len(commas) != 2:
                continue
            status = "explicit"
            arg = formula[commas[-1]:token.start()]
            arg = _FORMULA_NONCODE.sub(lambda m: " " if m[0].startswith(("--", "//", "/*")) else m[0], arg).strip()
            if (arg.startswith(("'", '"')) and _FORMULA_NONCODE.fullmatch(arg)
                    and arg[1:-1] not in {"_blank", "_self", "_auto"}):
                return "invalid_literal"
    return status


def changes_group_scope(formula: str) -> bool:
    """Detect cross-group calculations, ignoring field names and literals."""
    code = _formula_code(formula)
    return bool(
        _LOD_RE.search(code)
        or re.search(r"\b(?:TOTAL|WITHIN|BEFORE\s+FILTER\s+BY)\b", code, re.IGNORECASE)
        # These window functions can consume other groups without an explicit scope.
        or re.search(
            r"\b(?:RANK(?:_DENSE|_PERCENTILE|_UNIQUE)?|LAG|FIRST|LAST|[MR](?:AVG|COUNT|MIN|MAX|SUM))\s*\(",
            code,
            re.IGNORECASE,
        )
    )


_WINDOW_CONDITION = re.compile(
    r"\[[^\]]*\]|\bDATETRUNC(?=\s*\(\s*\[([^\]]+)\]\s*,)|\bIF\s*\("
    r"|\b(?:IF|ELSEIF|CASE|WHEN|THEN|ELSE|END)\b|[(),]", re.IGNORECASE,
)


def lag_date_condition(formula: str, parameters: set[str]) -> bool:
    """Recognize a bare DATETRUNC parameter in an IF test or CASE selector in the same measure as LAG."""
    if not re.search(r"\bLAG\s*\(", _formula_code(formula), re.IGNORECASE):
        return False
    depth = 0
    conditions: set[int] = set()
    for match in _WINDOW_CONDITION.finditer(_formula_code(formula, retain_fields=True)):
        token = match[0].upper()
        if match[1] is not None:
            if conditions and match[1] in parameters:
                return True
        elif token.endswith("("):
            depth += 1
            if token.startswith("IF"):
                conditions.add(depth)
        elif token in ("IF", "ELSEIF", "CASE", "WHEN"):
            conditions.add(depth)
        elif token in (",", "THEN", "ELSE", "END", ")"):
            # An argument separator inside another function does not end the outer condition.
            conditions.discard(depth)
            if token == ")":
                depth -= 1
    return False


def dataset_sql_warnings(dataset: Mapping, *, prefix: str = "dataset/", previous: Mapping | None = None) -> list[dict]:
    """Check typed sources and changed provider subqueries without returning source metadata."""
    from datalens_dev_mcp.api.sql_analysis import join_using_warnings

    def queries(spec):
        rows = spec.get("sources")
        sources = [(f"sources/{i}", row) for i, row in enumerate(rows)] if isinstance(rows, list) else []
        sources.append(("source", spec.get("source")))
        for path, source in sources:
            if not isinstance(source, Mapping) or source.get("source_type") not in ("CH_SUBSELECT", "CHYT_YTSAURUS_SUBSELECT"):
                continue
            params = source.get("parameters")
            if isinstance(params, Mapping) and isinstance(params.get("subsql"), str):
                yield path, source, params["subsql"]

    before = {source["id"]: (source.get("connection_id"), source["source_type"], sql)
              for _, source, sql in queries(previous or {}) if isinstance(source.get("id"), str)}
    warnings = []
    for path, source, sql in queries(dataset):
        key = source.get("id")
        if isinstance(key, str) and before.get(key) == (source.get("connection_id"), source["source_type"], sql):
            continue
        warnings.extend(join_using_warnings(sql, prefix + path + "/parameters/subsql"))
    components = {"sources", "source_avatars", "avatar_relations", "relations", "result_schema"}
    if any(dataset[key] != (previous or {}).get(key) for key in dataset.keys() & components):
        # A formula-only edit can introduce a lookup dependency without changing the SQL sources.
        state = {**(previous or {}), **dataset}
        for path, _ in optional_sql_joins(state):
            warnings.append({
                "code": "optional_join_unverified", "path": prefix + path,
                "message": "Проверьте уникальность ключа справа и суммы с разбивкой и без нее. "
                           "Необязательная связь не гарантирует исключения JOIN. Даже если правая таблица "
                           "нужна лишь в одной ветке CASE, запрос может читать ее при любом значении параметра. "
                           "Сверьте фактический SQL для каждого варианта.",
            })
    return warnings


def optional_sql_joins(dataset: Mapping) -> Iterator[tuple[str, Mapping]]:
    """Match typed aliases or saved avatar IDs to the SQL endpoint of each optional LEFT join."""
    typed = "relations" in dataset
    relation_key = "relations" if typed else "avatar_relations"
    links, sources = dataset.get(relation_key), dataset.get("sources")
    if not isinstance(links, list) or not links or not isinstance(sources, list):
        return
    key = "alias" if typed else "id"
    sql = {s[key] for s in sources if isinstance(s, Mapping) and isinstance(s.get(key), str)
           and str(s.get("source_type")).upper() == "CH_SUBSELECT"}
    if not sql:
        return
    if not typed:
        avatars = dataset.get("source_avatars")
        if not isinstance(avatars, list):
            return
        sql = {a["id"] for a in avatars if isinstance(a, Mapping) and isinstance(a.get("id"), str)
               and isinstance(a.get("source_id"), str) and a["source_id"] in sql}
    endpoints = ("left", "right") if typed else ("left_avatar_id", "right_avatar_id")
    for index, link in enumerate(links):
        if not isinstance(link, Mapping) or link.get("join_type") != "left" or link.get("required") is not False:
            continue
        if any(isinstance(link.get(k), str) and link[k] in sql for k in endpoints):
            yield f"{relation_key}/{index}/required", link


def dataset_validation_summary(dataset: Mapping[str, Any]) -> dict[str, Any]:
    """Provider metadata only; never echo component messages, SQL or data."""
    sources, fields = dataset.get("sources"), dataset.get("result_schema")
    errors = dataset.get("component_errors")
    items = errors.get("items") if isinstance(errors, Mapping) else None
    if not isinstance(sources, list) or not isinstance(fields, list) or not isinstance(items, list):
        return {"status": "unverified", "evidence": "provider_metadata_only"}
    codes = set()
    count = 0
    for item in items:
        if not isinstance(item, Mapping) or not isinstance(item.get("errors"), list):
            return {"status": "unverified", "evidence": "provider_metadata_only"}
        for error in item["errors"]:
            count += 1
            code = dataset_error_code(error.get("code")) if isinstance(error, Mapping) else None
            if code:
                codes.add(code)
    invalid_sources = sum(isinstance(source, Mapping) and source.get("valid") is False for source in sources)
    invalid_fields = sum(isinstance(field, Mapping) and field.get("valid") is False for field in fields)
    valid_flags = bool(sources and fields) and all(
        isinstance(item, Mapping) and item.get("valid") is True for item in [*sources, *fields]
    )
    status = "invalid" if count or invalid_sources or invalid_fields else "valid" if valid_flags else "unverified"
    return {"status": status, "error_count": count, "error_codes": sorted(codes)[:20],
            "invalid_source_count": invalid_sources, "invalid_field_count": invalid_fields,
            "evidence": "provider_metadata_only"}


def validation_failure(exc: DataLensApiError) -> dict[str, Any]:
    """The saved read or validation request failed before the provider confirmed a Dataset state."""
    failure = error_response(exc)
    validation = {"status": "unverified", "evidence": "provider_metadata_only"}
    if reasons := (failure.get("provider_diagnostics") or {}).get("system_error_codes"):
        validation["error_codes"] = reasons
    allowed = ("ok", "status", "code", "next_action", "method", "stage", "dispatch_state", "response_received",
               "http_status", "retry_after_sec", "request_id", "trace_id", "compatibility")
    return {**{k: failure[k] for k in allowed if k in failure},
            "provider_code": dataset_error_code(failure.get("provider_code")),
            "validation": validation,
            "persisted": False, "provider_writes": 0}


def dataset_workbook_context(registry: Any, method: str, workbook_id: str | None) -> dict[str, str]:
    """Never infer the Dataset parent from a source connection or silently drop it."""
    if workbook_id is None:
        return {}
    from datalens_dev_mcp.api.schemas import resolve

    if not isinstance(workbook_id, str) or not workbook_id.strip():
        raise InputContractError("Dataset workbook identity is invalid")
    request = resolve(registry.get(method)["request_schema"], registry.schemas)
    if "workbookId" not in request.get("properties", {}):
        from datalens_dev_mcp.api.discovery import unavailable

        raise unavailable("schema_mismatch", f"{method} cannot preserve the Dataset workbook context", method,
                          diagnostic={"reason": "missing_workbook_context", "path": "/request_schema/properties/workbookId"})
    return {"workbookId": workbook_id}


def dataset_request_content(api: Any, method: str, dataset: dict[str, Any], *,
                            observed: dict[str, Any] | None = None) -> dict[str, Any]:
    """Project a provider read for validation or replacement. Keep the original and its revisions intact."""
    caps = getattr(api, "capabilities", None)
    if not caps or ("rls" not in dataset and "rls" not in (observed or {})):
        return dataset
    caps.require(method)
    if not caps.registry.omits_legacy_dataset_rls:
        return dataset
    # A read may still echo an empty legacy slot next to rls2. Check the
    # fresh target as well so a replacement cannot erase an unknown policy.
    for state in (dataset, observed):
        if state is not None and "rls" in state and state["rls"] != {}:
            raise InputContractError("The installed Dataset contract cannot preserve the returned rls policy")
    return {key: value for key, value in dataset.items() if key != "rls"}


def validate_provider_dataset(api: Any, readback: dict[str, Any], *, refresh_source_ids: list[str] | None = None,
                              include_state: bool = False) -> dict[str, Any]:
    """Validate current saved state and optionally refresh exact source schemas without saving."""
    identity, snapshot = readback["identity"], readback["object"]
    dataset = snapshot.get("dataset")
    if not isinstance(dataset, dict) or not isinstance(dataset.get("sources"), list):
        raise InputContractError("Provider validation requires a full Dataset read")
    sources = {source["id"] for source in dataset["sources"] if isinstance(source, Mapping) and "id" in source}
    if refresh_source_ids is not None and (not isinstance(refresh_source_ids, list)
            or not refresh_source_ids or any(not isinstance(value, str) or value not in sources
                                             for value in refresh_source_ids)
            or len(set(refresh_source_ids)) != len(refresh_source_ids)):
        raise InputContractError("refresh_source_ids must be distinct source IDs from this Dataset")
    data: dict[str, Any] = {"dataset": dataset_request_content(api, "validateDataset", dataset)}
    if refresh_source_ids:
        data["updates"] = [{"action": "refresh_source", "source": {"id": value, "force_update_fields": False}}
                           for value in refresh_source_ids]
    request = {"datasetId": identity["object_id"], "data": data}
    if snapshot.get("workbook_id") is not None:
        caps = getattr(api, "capabilities", None)
        if caps:
            caps.require("validateDataset")
        registry = caps.registry if caps else api.operation_registry
        request.update(dataset_workbook_context(registry, "validateDataset", snapshot["workbook_id"]))
    response = api.read("validateDataset", request)
    state = response.get("dataset") if isinstance(response, Mapping) else None
    if not isinstance(state, dict):
        raise DataLensApiError("validateDataset response.dataset must be an object", method="validateDataset",
                               remote_code="invalid_response", stage="response_validation")
    from datalens_dev_mcp.dataset.sources import join_intent

    validation = dataset_validation_summary(state)
    if validation["status"] == "valid" and (intent := join_intent(dataset)) and join_intent(state) != intent:
        return {"ok": False, "identity": identity, "status": "dataset_validation_unverified",
                "code": "dataset_join_changed", "validation": {**validation, "status": "unverified"},
                "proof_level": "provider_validation_only", "persisted": False, "provider_writes": 0,
                "next_action": "Check source IDs, avatars, joins, fields and parameters against the saved Dataset."}
    result = {"ok": validation["status"] == "valid", "identity": identity, "validation": validation,
              "proof_level": "provider_validation_only", "persisted": False, "provider_writes": 0}
    if validation["status"] == "invalid":
        result.update(status="dataset_invalid", code="dataset_invalid",
                      next_action="Review the component codes and invalid fields or sources before saving.")
    elif validation["status"] == "unverified":
        result.update(status="dataset_validation_unverified", code="dataset_validation_unverified",
                      next_action="Check source, field and component error metadata before treating the Dataset as valid.")
    if warnings := dataset_sql_warnings(dataset):
        result["warnings"] = warnings
    if include_state:
        result["validated_dataset"] = state
    return result


def calculation_level(field: Mapping[str, Any]) -> str:
    formula = _formula_code(str(field.get("formula") or ""))
    if _LOD_RE.search(formula):
        return "lod"
    if _TIME_RE.search(formula):
        return "window"
    if _AGG_RE.search(formula) or str(field.get("aggregation") or "").lower() not in {"", "none"}:
        return "aggregate"
    return "row"


def validate_dataset_fields(fields: list[dict[str, Any]], *, require_unique_titles: bool = True) -> dict[str, Any]:
    issues: list[dict[str, str]] = []
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    titles: set[str] = set()
    for index, raw in enumerate(fields):
        if not isinstance(raw, dict):
            issues.append(
                {"code": "field_shape_invalid", "path": f"fields[{index}]", "message": "field must be an object"}
            )
            continue
        guid = str(raw.get("guid") or "").strip()
        title = str(raw.get("title") or raw.get("name") or guid).strip()
        if not guid:
            issues.append(
                {
                    "code": "field_guid_missing",
                    "path": f"fields[{index}].guid",
                    "message": "dataset field GUID is required",
                }
            )
            continue
        if guid.lower() in TECHNICAL_MEASURES or title.lower() in TECHNICAL_MEASURES:
            issues.append(
                {
                    "code": "technical_measure_is_not_dataset_field",
                    "path": f"fields[{index}]",
                    "message": "Measure Names and Measure Values are chart-generated technical fields, not Dataset fields",
                }
            )
            continue
        if guid in seen:
            issues.append(
                {
                    "code": "field_guid_duplicate",
                    "path": f"fields[{index}].guid",
                    "message": f"duplicate field GUID: {guid}",
                }
            )
            continue
        seen.add(guid)
        if require_unique_titles and title in titles:
            issues.append({"code": "field_title_duplicate", "path": f"fields[{index}].title",
                           "message": "Dataset field titles must be unique across distinct GUIDs"})
        titles.add(title)
        level = calculation_level(raw)
        item = dict(raw)
        item["guid"] = guid
        item["title"] = title
        item.setdefault("name", title)
        item.setdefault("calc_mode", "formula" if item.get("formula") else "direct")
        item["calculation_level"] = level
        normalized.append(item)
    return {
        "ok": not issues,
        "fields": normalized,
        "issues": issues,
        "limits": {"formula_validation": "known_field_rules_only", "provider_planner_required": True},
    }


def field_dependencies(by_guid: Mapping[str, Mapping], selected: set[str]) -> tuple[set[str], bool]:
    """Follow every named reference without evaluating CASE or substituting parameter defaults."""
    by_title: dict[str, list[str]] = {}
    for guid, field in by_guid.items():
        title = field.get("title") or field.get("name")
        if isinstance(title, str) and title:
            by_title.setdefault(title, []).append(guid)
    pending = [(guid, False) for guid in selected]
    active: set[str] = set()
    visited: set[str] = set()
    resolved = True
    while pending:
        guid, leaving = pending.pop()
        if leaving:
            active.remove(guid)
            continue
        if guid in active:
            resolved = False
        if guid in visited:
            continue
        visited.add(guid)
        field = by_guid.get(guid)
        if field is None:
            resolved = False
            continue
        formula = field.get("formula")
        if field.get("calc_mode") == "formula" and not str(formula or "").strip():
            resolved = False
        if not formula:
            continue
        active.add(guid)
        pending.append((guid, True))
        for title in formula_references(str(formula)):
            if title in SYSTEM_PARAMETERS:
                continue
            matches = by_title.get(title, [])
            if len(matches) != 1:
                resolved = False
                continue
            pending.append((matches[0], False))
    return visited, resolved


def validate_visualization_fields(fields: list[dict[str, Any]], field_guids: list[str]) -> dict[str, Any]:
    """Apply cross-field restrictions to used fields and their named dependencies.

    This is a conservative local check, not the provider's formula parser.
    Unused Dataset fields cannot make an otherwise independent chart invalid.
    """
    by_guid = {str(field.get("guid")): field for field in fields}
    visited, _ = field_dependencies(by_guid, set(field_guids))
    issues = []
    for guid in dict.fromkeys(field_guids):
        if guid not in by_guid:
            issues.append(
                {
                    "code": "visualization_field_guid_unknown",
                    "path": "visualization.fields",
                    "message": f"field GUID is absent from Dataset readback: {guid}",
                }
            )
    selected = [by_guid[guid] for guid in visited if guid in by_guid]
    formulas = [_formula_code(str(field.get("formula") or "")) for field in selected]
    if any(_LOD_RE.search(formula) for formula in formulas) and any(_TIME_RE.search(formula) for formula in formulas):
        issues.append(
            {
                "code": "lod_with_time_intelligence",
                "path": "visualization.fields",
                "message": "DataLens does not support LOD in the same visualization as AGO or AT_DATE, even across fields",
            }
        )
    return {
        "ok": not issues,
        "field_guids": sorted(visited),
        "issues": issues,
        "limits": {"formula_validation": "known_cross-field_rules_only", "provider_planner_required": True},
    }


def wire_fields(fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
    report = validate_dataset_fields(fields)
    return [{key: value for key, value in item.items() if key != "calculation_level"} for item in report["fields"]]


def extract_dataset_fields(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    candidates: list[Any] = [
        payload.get("result_schema"),
        payload.get("resultSchema"),
        payload.get("fields"),
    ]
    for key in ("dataset", "entry", "data", "result", "response"):
        nested = payload.get(key)
        if isinstance(nested, Mapping):
            candidates.extend((nested.get("result_schema"), nested.get("resultSchema"), nested.get("fields")))
            nested_data = nested.get("data")
            if isinstance(nested_data, Mapping):
                candidates.extend(
                    (nested_data.get("result_schema"), nested_data.get("resultSchema"), nested_data.get("fields"))
                )
    for value in candidates:
        if isinstance(value, (list, tuple)):
            return [dict(item) for item in value if isinstance(item, Mapping)]
    # The full API-v2 Dataset state may be inside data.dataset (or result.data).
    # Follow only known response envelopes, never arbitrary business objects.
    for key in ("dataset", "entry", "data", "result", "response"):
        nested = payload.get(key)
        if isinstance(nested, Mapping):
            fields = extract_dataset_fields(nested)
            if fields:
                return fields
    return []
