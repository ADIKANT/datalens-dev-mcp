"""Permission and shared entry tools with one concrete schema per action."""

from datalens_dev_mcp.api.roles import ROLES, SUBJECT_TYPES
from datalens_dev_mcp.schemas.domain import BOOL, IDS, PAGE, PAGE_SIZE, STR, action_tool
from datalens_dev_mcp.schemas.preview import reviewed_tool

ENTRY = {"entry_id": STR}
SUBJECT = {"subject_id": STR, "subject_type": {"enum": [*SUBJECT_TYPES.values(), "federatedUser"]}}
BULK = {"entry_ids": IDS, "workbook_ids": IDS, "collection_ids": IDS}
BINDING = {"object_id": STR, "inherited": BOOL, **PAGE}
PERMISSIONS = action_tool(
    "dl_access",
    "Read effective access, members, folder ACLs, direct or inherited roles. "
    "The current account needs the corresponding read right.",
    {
        "members": (
            {
                **PAGE,
                "search": STR,
                "filter": STR,
                "language": {"enum": ["en", "ru"]},
                "tab_id": {"enum": ["SUBJECT_TYPE_UNSPECIFIED", *SUBJECT_TYPES]},
            },
            (),
        ),
        "entries": ({"entry_ids": IDS}, ("entry_ids",)),
        "bulk": (BULK, ()),
        "root": ({}, ()),
        "folder_entry": (ENTRY, ("entry_id",)),
        **{kind: (BINDING, ("object_id",)) for kind in ("workbook", "collection", "shared_entry")},
    },
    rules={
        "if": {"properties": {"action": {"const": "bulk"}}},
        "then": {"anyOf": [{"required": [key]} for key in BULK]},
    },
)


# One subject and one target at a time. A substitution uses an exact remove/add pair.
def role_fields(kind):
    roles = {"enum": list(ROLES[kind])}
    who = SUBJECT if kind != "folder_entry" else {"subject_id": STR, "subject_type": {"enum": ["user", "group"]}}
    return (
        {"object_id": STR, **who, "remove_role": roles, "add_role": roles},
        ("object_id", "subject_id", "subject_type"),
    )


PREVIEW = action_tool(
    "dl_access_preview",
    "Review one direct role grant, removal or substitution on an exact target. "
    "Show the affected principal, inherited grants and access loss risk. No recursive folder edits.",
    {kind: role_fields(kind) for kind in ROLES},
    rules={"anyOf": [{"required": ["add_role"]}, {"required": ["remove_role"]}]},
)
ACCESS_TOOLS = [
    PERMISSIONS,
    PREVIEW,
    reviewed_tool(
        "dl_access_apply",
        "Apply the reviewed role change only with explicit ACL authority. "
        "Set allow_admin_loss only for authorized removal of an administrator role.",
        PREVIEW,
        extra={"allow_admin_loss": BOOL},
    ),
]

PAIR = {"source_id": STR, "target_id": STR}
LINK = {**PAIR, "target_type": {"enum": ["workbook", "dataset"]}}
DELEGATION = {**LINK, "delegation": BOOL}
SHARED_READ = action_tool(
    "dl_shared",
    "Inspect shared object links in one direction or check delegation for a pair.",
    {
        "bindings": (
            {
                **ENTRY,
                "entry_as": {"enum": ["source", "target"]},
                "mode": {"enum": ["all", "onlyEntries", "onlyWorkbooks"]},
                "page": {"type": "integer", "minimum": 0},
                "page_size": PAGE_SIZE,
                "filter_string": STR,
                "include_permissions": BOOL,
            },
            ("entry_id", "entry_as"),
        ),
        "delegation": ({**PAIR, "workbook_id": STR}, tuple(PAIR)),
    },
)
SHARED_PREVIEW = action_tool(
    "dl_shared_preview",
    "Check shared source, target, authority, consumers and the delegation diff.",
    {
        "create": (DELEGATION, tuple(DELEGATION)),
        "update": (DELEGATION, tuple(DELEGATION)),
        "delete": (LINK, tuple(LINK)),
    },
)
ACCESS_TOOLS.extend(
    [
        SHARED_READ,
        SHARED_PREVIEW,
        reviewed_tool(
            "dl_shared_apply",
            "Apply only an explicitly reviewed binding change. Check dependency readback.",
            SHARED_PREVIEW,
            extra={
                "confirmed_delete": {
                    "type": "object",
                    "properties": PAIR,
                    "required": list(PAIR),
                    "additionalProperties": False,
                }
            },
        ),
    ]
)
