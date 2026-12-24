"""Common parameters of typed domain previews."""

from datalens_dev_mcp.schemas.domain import STR, tool

DIGEST = {"type": "string", "pattern": "^[a-f0-9]{64}$"}
PRECONDITIONS = {"provider_scope": STR, "preview_digest": DIGEST}
OPERATION = {"operation_id": {"type": "string", "pattern": "^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"}}


def reviewed_tool(name: str, description: str, preview: dict, *, extra=None, required=(), destructive=True) -> dict:
    return tool(
        name,
        description,
        {"change": preview["inputSchema"], **PRECONDITIONS, **OPERATION, **(extra or {})},
        ("change", "provider_scope", "preview_digest", *required),
        read=False,
        destructive=destructive,
    )
