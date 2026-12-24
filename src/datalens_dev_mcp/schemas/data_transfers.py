"""Only fields present in transfer contracts reach the provider."""

from datalens_dev_mcp.schemas.domain import BOOL, STR, action_tool
from datalens_dev_mcp.schemas.platform import BYTE_SIZE, LABELS
from datalens_dev_mcp.schemas.preview import reviewed_tool

KEY = {"transfer_id": STR}
DESTINATION = {"environment_id": STR, "catalog_id": STR, "namespace_id": STR}
CURSOR = {
    "type": "object",
    "properties": {
        "table_namespace": STR,
        "table_name": STR,
        "cursor_column": STR,
        "initial_state": {"type": "string"},
    },
    "required": ["table_namespace", "table_name", "cursor_column"],
    "additionalProperties": False,
}
NAMES = {"type": "array", "minItems": 1, "uniqueItems": True, "items": STR}
MODE = {
    "mode": {"enum": ["one_time", "regular", "cdc"]},
    "tables": NAMES,
    "all_tables": BOOL,
    "incremental_tables": {"type": "array", "items": CURSOR, "uniqueItems": True},
    "schedule_utc": STR,
    "time_zone": {"const": "UTC"},
    "labels": LABELS,
}
PLAN = action_tool(
    "dl_data_transfer_preview",
    "Verify connection, destination, transfer mode, schedule, source coverage and impact without starting a copy.",
    {
        "create": (
            {
                **DESTINATION,
                **MODE,
                "connection_id": STR,
                "database": STR,
                "name": STR,
                "collection_id": STR,
                "description": {"type": "string"},
                "slot_byte_lag_limit": BYTE_SIZE,
                "collapse_inherit_table": BOOL,
            },
            (*DESTINATION, "connection_id", "database", "name", "collection_id", "mode"),
        ),
        "update": ({**KEY, **DESTINATION, **MODE, "remove_label_keys": NAMES}, ("transfer_id",)),
        "activate": ({**KEY, **DESTINATION}, ("transfer_id", *DESTINATION)),
        "deactivate": (KEY, ("transfer_id",)),
        "delete": (KEY, ("transfer_id",)),
    },
)

DATA_TRANSFERS_TOOLS = [
    PLAN,
    reviewed_tool(
        "dl_data_transfer_apply",
        "Apply a reviewed transfer change. Activation can change destination data and create load. Deactivation preserves the schedule.",
        PLAN,
        extra={
            **{
                k: BOOL
                for k in (
                    "allow_cost",
                    "allow_disruption",
                    "allow_destination_change",
                    "allow_all_tables",
                    "namespace_verified",
                    "cursor_verified",
                    "replication_verified",
                    "source_tables_verified",
                    "allow_schedule",
                    "allow_data_loss",
                )
            },
            "confirmed_delete": STR,
        },
    ),
]
