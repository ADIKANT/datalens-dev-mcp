"""Common checks for exact, reviewable preflight inputs, without dispatching operations."""

from datalens_dev_mcp.api.discovery import unavailable
from datalens_dev_mcp.api.errors import DataLensSafetyError
from datalens_dev_mcp.objects.inventory import fingerprint


def preview_result(runtime, change: dict, *, evidence, **summary) -> dict:
    """Bind the requested change and a minimal stable view of the affected resources to one profile."""
    scope = runtime.config.scope_id()
    return {
        "ok": True,
        "provider_scope": scope,
        "change": change,
        "preview_digest": fingerprint([scope, change, evidence]),
        **summary,
    }


def check_scope(runtime, provider_scope: str) -> str:
    if runtime.config.scope_id() != provider_scope:
        raise unavailable("scope_mismatch", "Use the profile that produced this preview or review the new target")
    return provider_scope


def check_preview(review: dict, preview_digest: str) -> None:
    if not review.get("ok") or review.get("preview_digest") != preview_digest:
        raise DataLensSafetyError(
            "The reviewed inputs or affected state changed. Review the current scope before dispatch"
        )


def progress(operation: dict) -> dict:
    """A DatalensOperation ACK may be unfinished and has no generic polling endpoint."""
    return {"id": operation["id"], "done": operation["done"]}
