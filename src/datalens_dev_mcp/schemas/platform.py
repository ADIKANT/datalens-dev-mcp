"""Distinct contracts for Cloud environments and the associated background operation."""

from datalens_dev_mcp.schemas.domain import BOOL, STR, action_tool, tool
from datalens_dev_mcp.schemas.preview import reviewed_tool

PAGE = {"page_size": {"type": "integer", "minimum": 1, "maximum": 100}, "page_token": STR}
FILTERS = {"filters": {"type": "array", "items": STR, "maxItems": 100, "uniqueItems": True}}
LABELS = {"type": "object", "propertyNames": STR, "additionalProperties": {"type": "string"}}
BYTE_SIZE = {"type": "integer", "minimum": 0, "maximum": 9223372036854775807}
READ_ENV = {"environment_id": STR}
PERMISSIONS = {"include_permissions": BOOL}
NETWORK = {"security_group_ids": {"type": "array", "items": STR, "uniqueItems": True}}
ENV_DETAILS = {
    "name": STR,
    "description": {"type": "string", "maxLength": 200},
    "storage_max_bytes": BYTE_SIZE,
    **NETWORK,
}
ENV_PREVIEW = action_tool(
    "dl_environment_preview",
    "Check cloud, subnet, storage limits and visible dependencies. Report missing billing and network evidence.",
    {
        "create": ({**ENV_DETAILS, "cloud_id": STR, "subnet_id": STR}, ("name", "cloud_id", "subnet_id")),
        "update": ({**READ_ENV, **ENV_DETAILS}, ("environment_id",)),
        "delete": (READ_ENV, ("environment_id",)),
    },
)

PLATFORM_TOOLS = [
    tool(
        "dl_platform_operation",
        "Read a Lakehouse operation. Pass one original local operation_id for domain readback, or a provider lakehouse_operation_id for status only.",
        {
            "operation_id": STR,
            "lakehouse_operation_id": STR,
            "wait_seconds": {"type": "number", "minimum": 0, "maximum": 60},
        },
        rules={"oneOf": [{"required": ["operation_id"]}, {"required": ["lakehouse_operation_id"]}]},
    ),
    action_tool(
        "dl_environment",
        "Inspect Cloud environments, optional permissions and storage limits.",
        {"get": ({**READ_ENV, **PERMISSIONS}, ("environment_id",)), "list": ({**PAGE, **FILTERS, **PERMISSIONS}, ())},
    ),
    ENV_PREVIEW,
    reviewed_tool(
        "dl_environment_apply",
        "Apply exactly the reviewed environment change and follow its documented Lakehouse operation.",
        ENV_PREVIEW,
        extra={"allow_cost": BOOL, "allow_disruption": BOOL, "allow_data_loss": BOOL, "confirmed_delete": STR},
    ),
]
