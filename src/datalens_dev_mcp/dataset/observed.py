"""Narrow response-only adaptations for DatasetRead. Never infer a writable tag."""

from __future__ import annotations

import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from jsonschema import ValidationError

from datalens_dev_mcp.api.errors import REFERENCED_ENTRY_DENIED, DataLensApiError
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


def _read_error(code: str, reason: str) -> DataLensApiError:
    return DataLensApiError(reason, method="getDataset", remote_code=code, http_status=200,
                            response_received=True, dispatch_state="dispatched", stage="response_validation")


def _denied(source: dict) -> bool:
    error = source.get("error")
    return isinstance(error, dict) and error.get("code") == REFERENCED_ENTRY_DENIED


_retained_target: ContextVar[tuple[str, str, str] | None] = ContextVar("retained_dataset_target", default=None)


@contextmanager
def retained_access_target(snapshot: dict, object_id: str, workbook: str, revision: str, diff: list, registry):
    """Pin any scoped retry to the same verified identity as the retained ACK."""
    sources = snapshot["dataset"]["sources"]
    paths = {f"/dataset/sources/{i}/error" for i, source in enumerate(sources) if _denied(source)}
    if (snapshot.get("workbook_id") != workbook or snapshot.get("revId") != revision
            or snapshot.get("savedId", revision) != revision or not paths
            or {row["path"] for row in diff} != paths or len(diff) != len(paths)
            or any(row["expected"] is not None for row in diff)
            or not access_recheck(snapshot, object_id, registry)):
        raise _read_error("identity_mismatch", "Retained Dataset evidence does not isolate a source access error")
    token = _retained_target.set((object_id, workbook, revision))
    try:
        yield
    finally:
        _retained_target.reset(token)


def access_recheck(snapshot: dict, object_id: str, registry) -> dict | None:
    """Select only the validated response's own workbook and exact outer revision."""
    from datalens_dev_mcp.dataset.contracts import dataset_workbook_context

    sources = snapshot["dataset"].get("sources") or []
    if not any(_denied(source) for source in sources):
        return None
    workbook, revision = snapshot.get("workbook_id"), snapshot.get("revId")
    pinned = _retained_target.get()
    if pinned is not None and pinned != (object_id, workbook, revision):
        raise _read_error("identity_mismatch", "The retained Dataset identity or revision changed")
    ids = [source.get("id") for source in sources]
    required = [workbook, revision, *ids, *(s.get("connection_id") for s in sources if _denied(s))]
    if (snapshot.get("id") != object_id or any(not isinstance(key, str) or not key.strip() for key in required)
            or len(ids) != len(set(ids)) or source_warnings(snapshot, registry.schemas)
            or any(s.get("error") is not None and not _denied(s) for s in sources)):
        raise _read_error(REFERENCED_ENTRY_DENIED, "Cannot verify the denied source in an unambiguous workbook context")
    body = {"datasetId": object_id, "rev_id": revision, **dataset_workbook_context(registry, "getDataset", workbook)}
    registry.validate("getDataset", body)
    return {"by_id": object_id, "rev_id": revision, "workbook_id": workbook}


def confirm_access_recheck(before: dict, after: dict) -> None:
    """Use only a fresh provider result. A second failure or any content change blocks the read."""
    for key in ("id", "workbook_id", "collection_id", "revId", "savedId", "publishedId", "name", "key"):
        if after.get(key) != before.get(key):
            raise _read_error("identity_mismatch", "Dataset workbook, identity or revision changed on scoped read")
    original, current = before["dataset"], after["dataset"]
    for index, source in enumerate(current.get("sources") or []):
        if source.get("error") is not None:
            code = REFERENCED_ENTRY_DENIED if _denied(source) else "source_error"
            raise _read_error(code, f"Scoped Dataset read still reports /dataset/sources/{index}/error")
    # Compare strict JSON, including source IDs, connection IDs, SQL, row policies
    # and the inner revision. Never edit the original or return a synthesized state.
    def comparable(content):
        # The provider can return a null error or omit it. Preserve either form
        # in the SDK response and in the subsequent comparison to the write.
        return {**content, "sources": [
            {k: v for k, v in source.items() if k != "error"} if _denied(prior) else source
            for prior, source in zip(original["sources"], content["sources"], strict=True)
        ]}

    if len(original["sources"]) != len(current.get("sources") or []):
        raise _read_error("identity_mismatch", "Dataset source count changed on scoped read")
    if (json.dumps(comparable(original), sort_keys=True, allow_nan=False)
            != json.dumps(comparable(current), sort_keys=True, allow_nan=False)):
        raise _read_error("identity_mismatch", "Dataset source or configuration changed on scoped read")
