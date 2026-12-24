"""Bind metadata reads to the selected object, branch and revision."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from datalens_dev_mcp.api.errors import ResponseIdentityError


def check_dataset_fetch(request: Mapping[str, Any], result: Mapping[str, Any]) -> None:
    # The SDK resolves a branch with up to two getDataset requests. Verify the
    # first object before following its pointer, then bind the second response
    # to rev_id even if the provider also substituted both branch pointers.
    expected = {"object_id": request["datasetId"], "revision_id": request.get("rev_id")}
    actual = {"object_id": result.get("id"), "revision_id": result.get("revId")}
    for field, value in expected.items():
        if value is not None and actual[field] != value:
            raise ResponseIdentityError(field, expected, actual)


def selected_revision(
    payload: Mapping[str, Any], *, branch: str, revision_id: str | None, object_id: str, dataset: bool = False
) -> str | None:
    """A branch pointer cannot stand in for an explicit historical revision."""
    entry = payload.get("entry")
    containers = [payload, entry] if isinstance(entry, Mapping) else [payload]
    pointers = ("savedId", "saved_id") if branch == "saved" else ("publishedId", "published_id")

    def values(keys):
        return [row[key] for row in containers for key in keys if key in row]

    def valid(value):
        return isinstance(value, str) and bool(value.strip())

    ids = values(("revId", "rev_id"))
    selected = values(pointers)
    returned = next((v for v in ids if valid(v)), None)
    pointer = next((v for v in selected if valid(v)), None)
    if revision_id is not None:
        mismatch = returned != revision_id
    else:
        missing = dataset and (pointer is None or returned is None)
        conflicting = any(value != pointer for value in selected)
        wrong_branch = bool(selected) and returned is not None and returned != pointer
        mismatch = missing or conflicting or wrong_branch
    if mismatch or any(value != returned for value in ids):
        raise ResponseIdentityError(
            "revision_id",
            {"object_id": object_id, "branch": branch, "revision_id": revision_id or pointer},
            {"object_id": object_id, "revision_id": returned},
        )
    return returned if returned is not None else pointer
