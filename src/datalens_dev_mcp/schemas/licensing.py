"""License views and explicit financial actions."""

from datalens_dev_mcp.schemas.domain import IDS, PAGE_SIZE, STR, action_tool, tool
from datalens_dev_mcp.schemas.preview import OPERATION, PRECONDITIONS

LIMIT = {"type": "integer", "minimum": 1, "maximum": 10000}
CHANGE = {
    "type": "object",
    "required": ["action", "value"],
    "properties": {"action": {"const": "set_limit"}, "value": LIMIT},
    "additionalProperties": False,
}
LICENSING_TOOLS = [
    tool(
        "dl_admin_inventory",
        "Read a single license page and the current and next limits. A page may have a continuation.",
        {
            "user_ids": IDS,
            "status": {"enum": ["active", "expired", "expiring"]},
            "sort_by": {"enum": ["createdAt", "updatedAt"]},
            "order": {"enum": ["asc", "desc"]},
            "limit": PAGE_SIZE,
            "page_token": STR,
        },
    ),
    action_tool(
        "dl_admin_license_preview",
        "Estimate new seats and compare current and scheduled limits before any financial action.",
        {"assign": ({"user_ids": IDS}, ("user_ids",)), "set_limit": ({"value": LIMIT}, ("value",))},
    ),
    tool(
        "dl_admin_assign_licenses",
        "Assign explicitly authorized users. Check inventory, limits and quarantine first. "
        "No revocation. Optionally bind a reviewed assignment preview.",
        {
            "assignments": {"type": "array", "minItems": 1, "maxItems": 1000, "items": {"type": "object"}},
            "user_ids": IDS,
            **OPERATION,
            **PRECONDITIONS,
        },
        read=False,
        rules={
            "oneOf": [{"required": ["assignments"]}, {"required": ["user_ids"]}],
            "dependentRequired": {"preview_digest": ["provider_scope"], "provider_scope": ["preview_digest"]},
        },
    ),
    tool(
        "dl_admin_set_license_limit",
        "Apply the exact current or future limit reviewed in dl_admin_license_preview. "
        "Requires explicit financial authority.",
        {"change": CHANGE, **PRECONDITIONS, **OPERATION},
        ("change", *PRECONDITIONS),
        read=False,
        destructive=True,
    ),
]
