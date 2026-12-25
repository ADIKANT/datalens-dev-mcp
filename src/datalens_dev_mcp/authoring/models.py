from __future__ import annotations

from collections.abc import Mapping
from typing import Any, TypedDict


class DraftBundle(TypedDict):
    ok: bool
    recipe_id: str
    draft: dict[str, Any]
    files: dict[str, str]
    summary: dict[str, Any]
    defaults: dict[str, Any]
    warnings: list[dict[str, Any]]


class ValidationResult(TypedDict):
    ok: bool
    items: list[dict[str, Any]]
    errors: list[dict[str, str]]
    provider_writes: int
    proof_level: str


def mapping_or_empty(value: Any) -> Mapping:
    return value if isinstance(value, Mapping) else {}


def list_or_empty(value: Any) -> list:
    return value if isinstance(value, list) else []
