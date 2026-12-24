"""Subscriptions have no generic destination channel or test-message endpoint."""

from copy import deepcopy

from datalens_dev_mcp.api.schemas import OperationRegistry, resolve
from datalens_dev_mcp.schemas.domain import BOOL, DIMENSION, IDS, PAGE, STR, action_tool
from datalens_dev_mcp.schemas.preview import reviewed_tool

LIST = {
    **PAGE,
    "workbook_id": STR,
    "collection_id": STR,
    "content_id": STR,
    "trigger_id": STR,
    "created_by": STR,
    "recipient_id": STR,
    "search": STR,
    "sort_by": {"enum": ["createdAt", "updatedAt", "recipientCount"]},
    "order": {"enum": ["asc", "desc"]},
    "status": {"enum": ["active", "stopped", "suspended"]},
}
KEY = {"workbook_id": STR, "subscription_id": STR}


def _properties(method):
    # Use the packaged, reviewed Cloud union (dash/report, cron/sql, png/pdf).
    # Installation discovery never expands the tools/list schema.
    registry = OperationRegistry.load("yacloud", "3")
    fields = deepcopy(resolve(registry.get(method)["request_schema"], registry.schemas)["properties"])
    fields["artifact"]["oneOf"][0]["properties"]["options"]["properties"]["size"] = {
        "type": ["array", "null"],
        "items": DIMENSION,
        "minItems": 2,
        "maxItems": 2,
    }
    return {
        "title": STR,
        "description": fields["description"],
        "content": fields["content"],
        "trigger": fields["trigger"],
        "artifact": fields["artifact"],
        "recipient_ids": IDS,
        "self_subscribe_enabled": BOOL,
        "status": fields["status"],
        "meta": fields["meta"],
    }


PREVIEW = action_tool(
    "dl_subscription_preview",
    "Review the exact publication, schedule, recipient changes, implicit access and delivery effects. "
    "Use account IDs with existing workbook roles. Delivery cannot enforce row-level security.",
    {
        "create": (
            {"workbook_id": STR, **_properties("createSubscription")},
            (
                "workbook_id",
                "title",
                "content",
                "trigger",
                "artifact",
                "recipient_ids",
                "self_subscribe_enabled",
                "status",
            ),
        ),
        "update": ({**KEY, **_properties("updateSubscription")}, tuple(KEY)),
        "delete": (KEY, tuple(KEY)),
    },
)
SUBSCRIPTIONS_TOOLS = [
    action_tool(
        "dl_subscription",
        "Read one subscription or a filtered page. Check suspended status before changing a schedule.",
        {"get": ({"subscription_id": STR}, ("subscription_id",)), "list": (LIST, ())},
    ),
    PREVIEW,
    reviewed_tool(
        "dl_subscription_apply",
        "Apply only an explicitly requested subscription change. Recipient, active delivery, AI summary and SQL alert permissions are separate. "
        "Never use an actual recipient for testing.",
        PREVIEW,
        extra={
            "allow_delivery": BOOL,
            "allow_recipient_change": BOOL,
            "allow_ai_summary": BOOL,
            "allow_sql_alert": BOOL,
            "confirmed_delete": STR,
        },
    ),
]
