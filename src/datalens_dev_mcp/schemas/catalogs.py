"""REST catalog inventory, discovery and initial storage settings."""

from datalens_dev_mcp.schemas.domain import BOOL, STR, action_tool, tool
from datalens_dev_mcp.schemas.platform import BYTE_SIZE, FILTERS, LABELS, PAGE, PERMISSIONS, READ_ENV
from datalens_dev_mcp.schemas.preview import reviewed_tool

CATEGORIES = [
    "rest-catalog",
    "rest-catalog-namespace",
    "rest-catalog-table",
    "cluster",
    "pipeline",
    "transfer",
    "connection",
    "dataset",
    "chart",
    "sql-query",
    "workbook",
    "collection",
    "folder",
    "dashboard",
    "report",
]
CREATE = tool(
    "dl_catalog_preview",
    "Check the target environment, catalog name, storage settings and optional maintenance cluster without creating resources.",
    {
        **READ_ENV,
        "name": STR,
        "storage_class": {"enum": ["STANDARD", "COLD", "STANDARD_IA", "NEARLINE", "ICE", "GLACIER"]},
        "max_bytes": BYTE_SIZE,
        "bucket_alias": STR,
        "bucket_description": {"type": "string", "maxLength": 1024},
        "description": {"type": "string", "maxLength": 200},
        "labels": LABELS,
        "maintenance_enabled": BOOL,
        "maintenance_cluster_id": STR,
    },
    ("name", "environment_id", "storage_class", "max_bytes", "bucket_alias"),
)

CATALOG_TOOLS = [
    action_tool(
        "dl_catalog",
        "Search object metadata or list REST catalogs in the selected environment.",
        {
            "list": (
                {
                    **PAGE,
                    **READ_ENV,
                    **FILTERS,
                    **PERMISSIONS,
                    "sort_by": {"enum": ["name", "createdAt", "updatedAt"]},
                    "reverse_order": BOOL,
                },
                (),
            ),
            "search": ({**PAGE, "query": STR, "object_type": {"enum": CATEGORIES}}, ("query",)),
        },
    ),
    CREATE,
    reviewed_tool(
        "dl_catalog_apply",
        "Provision only the reviewed REST catalog and verify its settings in the selected environment.",
        CREATE,
        extra={"allow_cost": BOOL},
    ),
]
