"""Narrow response-only adaptations for DatasetRead. Never infer a writable tag."""

from __future__ import annotations

import re
from typing import Any

from jsonschema import ValidationError

from datalens_dev_mcp.api.schemas import ProviderValidator, resolve


def _bounded_tag(value: Any) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", value))


def _opaque_source(source: Any, definitions: dict) -> bool:
    if not isinstance(source, dict) or not _bounded_tag(source.get("source_type")):
        return False
    union = definitions.get("DataSourceStrict", {})
    mapping = union.get("discriminator", {}).get("mapping", {})
    if not mapping or source["source_type"] in mapping:
        return False
    branches = [resolve(item, definitions) for item in union.get("oneOf", [])]
    if not branches:
        return False
    # Some editions declare extra alternatives but exclude them from their
    # discriminator. Do not bypass those exclusions or validate a broken known
    # source as a future one.
    if any(source["source_type"] == b.get("properties", {}).get("source_type", {}).get("const") for b in branches):
        return False
    common = {
        key: schema
        for key, schema in branches[0]["properties"].items()
        if all(other.get("properties", {}).get(key) == schema for other in branches[1:])
    }
    if not {"id", "title", "connection_id", "raw_schema", "valid"} <= common.keys():
        return False
    shape = {
        "type": "object",
        "properties": {**common, "parameters": {"type": "object"}},
        "required": ["id", "title", "source_type"],
    }
    return ProviderValidator({"components": {"schemas": definitions}, "allOf": [shape]}).is_valid(source)


def metadata_extension(method: str, error: ValidationError, definitions: dict) -> bool:
    """Ignore only these observed differences, checking every other validation error."""
    path = tuple(error.absolute_path)
    if error.validator == "type" and path == ("options", "source_listing", "db_name_label"):
        return error.instance is None
    if error.validator == "enum" and _bounded_tag(error.instance):
        match path:
            case ("options", "connections", "items", int(), "replacement_types", int(), "conn_type"):
                return True
            case ("options", "sources", "compatible_types", int(), "source_type"):
                return True
    if method == "getDataset" and error.validator == "oneOf":
        match path:
            case ("dataset", "sources", int()):
                return _opaque_source(error.instance, definitions)
    return False


def source_warnings(payload: dict, definitions: dict) -> list[dict]:
    supported = definitions.get("DataSourceStrict", {}).get("discriminator", {}).get("mapping", {})
    content = payload.get("dataset")
    sources = content.get("sources") if isinstance(content, dict) else None
    if not isinstance(sources, list):
        return []
    return [
        {
            "code": "unverified_source_type",
            "path": f"/dataset/sources/{index}/source_type",
            "message": "Контракт источника не подтвержден. Метаданные доступны для чтения. "
            "Для изменения или публикации датасета нужна схема этого источника.",
        }
        for index, source in enumerate(sources)
        if isinstance(source, dict)
        and isinstance(source.get("source_type"), str)
        and source["source_type"] not in supported
    ]
