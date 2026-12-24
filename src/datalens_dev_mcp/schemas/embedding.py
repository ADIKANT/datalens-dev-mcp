"""Closed embedding administration. Private keys and tokens are never MCP arguments."""

from datalens_dev_mcp.schemas.domain import BOOL, STR, action_tool
from datalens_dev_mcp.schemas.preview import reviewed_tool

BOOK = {"workbook_id": STR}
ENTRY = {**BOOK, "entry_id": STR}
EMBED = {**ENTRY, "embed_id": STR}
SECRET = {"secret_id": STR}
LIST = {"type": "array", "maxItems": 1000, "uniqueItems": True, "items": STR}
PARAMS = {
    "type": "object",
    "additionalProperties": {"anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]},
}
SETTINGS = {
    "title": STR,
    **SECRET,
    "dependency_ids": LIST,
    "private_params": LIST,
    "unsigned_params": LIST,
    "public_params_mode": BOOL,
    "enable_export": BOOL,
}
PREVIEW = action_tool(
    "dl_embed_preview",
    "Review an embed or one-time key change. New keys require DATALENS_SECRET_DIR. "
    "Inspect dependencies, affected entry, signed and unsigned parameters before proceeding.",
    {
        "create_secret": ({**BOOK, "title": STR}, ("workbook_id", "title")),
        "delete_secret": ({**BOOK, **SECRET}, ("workbook_id", "secret_id")),
        "create": (
            {**ENTRY, **SETTINGS},
            (*ENTRY, "title", "secret_id", "dependency_ids", "private_params", "unsigned_params", "public_params_mode"),
        ),
        "update": ({**EMBED, **SETTINGS}, tuple(EMBED)),
        "delete": (EMBED, tuple(EMBED)),
    },
)
EMBEDDING_TOOLS = [
    action_tool(
        "dl_embed",
        "Read embedding configuration or key metadata. No private keys are returned.",
        {"list": ({"entry_id": STR}, ("entry_id",)), "secret": (SECRET, tuple(SECRET)), "secrets": (BOOK, tuple(BOOK))},
    ),
    PREVIEW,
    reviewed_tool(
        "dl_embed_apply",
        "Apply an explicitly authorized change to an embed or embedding secret. "
        "Deletes require the exact ID. Review dependent access first.",
        PREVIEW,
        extra={"confirmed_delete": STR},
    ),
    action_tool(
        "dl_embed_url",
        "Prepare one link for an already authorized target. Signed URLs are written privately. "
        "Corporate preview requires an authenticated session and a configured shared cookie domain. "
        "Cloud public links require existing verified public visibility. Does not publish content or change ACLs.",
        {
            "public": (ENTRY, tuple(ENTRY)),
            "corporate": (ENTRY, tuple(ENTRY)),
            "signed": (
                {
                    **EMBED,
                    "key_handle": {"type": "string", "pattern": "^[a-f0-9]{48}$"},
                    "params": PARAMS,
                    "ttl_seconds": {"type": "integer", "minimum": 1, "maximum": 36000},
                },
                (*EMBED, "key_handle"),
            ),
        },
        read=False,
    ),
]
