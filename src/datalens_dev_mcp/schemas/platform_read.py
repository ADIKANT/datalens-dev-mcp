"""Closed inventory queries for compute, storage and data transfer."""

from datalens_dev_mcp.schemas.domain import STR, action_tool
from datalens_dev_mcp.schemas.platform import FILTERS, PAGE, READ_ENV

DIRECT = {"cluster_id": STR}
ENGINES = {"engine": {"enum": ["spark", "trino"]}}
SPARK_ID = {"job_id": STR, "application_id": STR}
READ_TRANSFER = {"transfer_id": STR}
TRANSFER_LOGS = {
    **PAGE,
    **READ_TRANSFER,
    "title": STR,
    "log_type": {"enum": ["operation", "replication"]},
    "log_operation_id": STR,
    "levels": {
        "type": "array",
        "items": {"enum": ["TRACE", "DEBUG", "INFO", "WARN", "ERROR", "FATAL"]},
        "uniqueItems": True,
    },
    "order": {"enum": ["FROM_PAST_TO_FUTURE", "FROM_FUTURE_TO_PAST"]},
    "since": STR,
    "until": STR,
    "from_time": STR,
    "to_time": STR,
}

PLATFORM_READ_TOOLS = [
    action_tool(
        "dl_storage",
        "Inspect bucket keys or the metadata of a single object without issuing a signed URL.",
        {
            "list": ({**READ_ENV, **PAGE, "prefix": STR}, ("environment_id",)),
            "metadata": ({**READ_ENV, "path": STR}, ("environment_id", "path")),
        },
    ),
    action_tool(
        "dl_cluster",
        "Inspect a cluster by its DataLens entry ID, list available clusters or check Trino and Spark resource presets.",
        {
            "get": ({**DIRECT, "engine": {"enum": ["trino", "spark", "airflow"]}}, ("engine", "cluster_id")),
            "list": ({**ENGINES, **PAGE, **FILTERS, "collection_id": STR, "catalog_id": STR}, ("engine",)),
            "preset": ({**ENGINES, **READ_ENV, "preset_id": STR}, ("engine", "environment_id", "preset_id")),
            "presets": ({**ENGINES, **READ_ENV, **PAGE}, ("engine", "environment_id")),
        },
    ),
    action_tool(
        "dl_spark",
        "Inspect a Cloud Spark application or confirmed Enterprise Spark job. Use the matching ID. Logs are bounded and scrubbed.",
        {
            "list": ({**DIRECT, **PAGE, **FILTERS, "job_filter": STR}, ("cluster_id",)),
            "get": ({**DIRECT, **SPARK_ID}, ("cluster_id",)),
            "logs": (
                {**DIRECT, **SPARK_ID, **PAGE, "page_size": {"type": "integer", "minimum": 1, "maximum": 65536}},
                ("cluster_id",),
            ),
        },
        rules={
            "if": {"properties": {"action": {"enum": ["get", "logs"]}}},
            "then": {"oneOf": [{"required": ["job_id"]}, {"required": ["application_id"]}]},
        },
    ),
    action_tool(
        "dl_data_transfer",
        "List transfers, inspect one transfer or read a page of operation or replication logs. Use timestamps with time zone.",
        {
            "get": (READ_TRANSFER, ("transfer_id",)),
            "list": ({**PAGE, "collection_id": STR}, ()),
            "logs": (TRANSFER_LOGS, ("transfer_id", "title", "log_type")),
        },
    ),
]
