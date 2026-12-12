"""Typed Spark submissions and cancellations. The installation selects Application or Job."""

from datalens_dev_mcp.schemas.clusters import CATALOG_IDS
from datalens_dev_mcp.schemas.domain import BOOL, STR, action_tool
from datalens_dev_mcp.schemas.preview import reviewed_tool

LIST = {"type": "array", "items": STR, "maxItems": 100}
COMMON = {
    "cluster_id": STR,
    "name": STR,
    "catalog_ids": CATALOG_IDS,
    "file_uris": LIST,
    "archive_uris": LIST,
    "jar_file_uris": LIST,
    "packages": LIST,
    "repositories": {**LIST, "maxItems": 10},
    "exclude_packages": LIST,
    "properties": {"type": "object", "propertyNames": STR, "additionalProperties": {"type": "string"}},
}
ARGS = {"type": "array", "items": {"type": "string"}, "maxItems": 100}
PLAN = action_tool(
    "dl_spark_preview",
    "Check the selected Spark cluster, workload settings and applicable catalogs before execution or cancellation.",
    {
        "submit_jar": (
            {**COMMON, "main_jar_file_uri": STR, "main_class": STR, "args": ARGS},
            ("cluster_id", "main_jar_file_uri"),
        ),
        "submit_python": (
            {**COMMON, "main_python_file_uri": STR, "python_file_uris": LIST, "args": ARGS},
            ("cluster_id", "main_python_file_uri"),
        ),
        "connect": (COMMON, ("cluster_id",)),
        "cancel": ({"cluster_id": STR, "application_id": STR, "job_id": STR}, ("cluster_id",)),
    },
    rules={
        "if": {"properties": {"action": {"const": "cancel"}}},
        "then": {"oneOf": [{"required": ["application_id"]}, {"required": ["job_id"]}]},
    },
)
SPARK_TOOLS = [
    PLAN,
    reviewed_tool(
        "dl_spark_apply",
        "Submit a reviewed Spark workload or cancel the exact running workload. Inspect operation and workload status separately.",
        PLAN,
        extra={
            flag: BOOL
            for flag in (
                "allow_disruption",
                "allow_cost",
                "allow_code_execution",
                "allow_catalog_access",
                "allow_external",
            )
        },
    ),
]
