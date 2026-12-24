"""Metadata only. Entity headers require an explicit audit request."""

from datalens_dev_mcp.api.audit import AUDITED_OBJECTS
from datalens_dev_mcp.schemas.domain import IDS, NULL_ID, PAGE, PAGE_SIZE, STR, action_tool

DATE = {"type": "string", "format": "date-time"}
EXPLICIT = {"audit_mode": {"const": True}}
PAGED_ACTIONS = {
    "entries": ({"entry_ids": IDS, **PAGE}, ("entry_ids",)),
    "relations": ({"entry_ids": IDS, "direction": {"enum": ["from", "to"]}, **PAGE}, ("entry_ids", "direction")),
    "revisions": ({"entry_id": STR, "revision_ids": IDS, **PAGE}, ("entry_id",)),
    "workbook_entries": (
        {"workbook_id": STR, "page": {"type": "integer", "minimum": 0}, "page_size": PAGE_SIZE},
        ("workbook_id",),
    ),
    "collection_content": ({"collection_id": NULL_ID, **PAGE}, ("collection_id",)),
}
AUDIT_TOOLS = [
    action_tool(
        "dl_audit",
        "Read a scoped update interval or Enterprise user permissions. "
        "For an authorized metadata audit only, set audit_mode=true on an exact entity or inventory action. "
        "The provider checks audit authority. No connection values, code or secrets are returned.",
        {
            "updates": (
                {"start": DATE, "end": DATE, **PAGE, "entry_ids": IDS, "workbook_ids": IDS, "collection_ids": IDS},
                ("start",),
            ),
            "user_permissions": ({"entry_ids": IDS, "user_id": STR}, ("user_id", "entry_ids")),
            **{
                action: (
                    {
                        **EXPLICIT,
                        "object_id": STR,
                        **({"revision_id": STR} if action not in ("workbook", "collection") else {}),
                    },
                    ("audit_mode", "object_id"),
                )
                for action in AUDITED_OBJECTS
            },
            **{
                action: ({**EXPLICIT, **props}, ("audit_mode", *required))
                for action, (props, required) in PAGED_ACTIONS.items()
            },
        },
    )
]
