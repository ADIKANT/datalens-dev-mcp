"""Native inventory, collections, folders and workbook transfer input contracts."""

from datalens_dev_mcp.schemas.domain import (
    BOOL,
    IDS,
    NULL_ID,
    PAGE,
    PAGE_SIZE,
    STR,
    action_tool,
    tool,
)

SCOPE = {"enum": ["dash", "report", "widget", "dataset", "folder", "connection", "compute", "artifact", "sql_query"]}
SCOPES = {"type": "array", "items": SCOPE, "minItems": 1, "uniqueItems": True}
ONE_OR_MORE = {"anyOf": [SCOPES, SCOPE]}
DIRECTION = {"enum": ["asc", "desc"]}
INCLUDE = {"include_permissions": BOOL}
SHARED = {"only_my": BOOL, "order_direction": DIRECTION, **INCLUDE}
BOOK_FILTERS = {
    **SHARED,
    "filter_string": STR,
    "collection_id": NULL_ID,
    "order_field": {"enum": ["title", "createdAt", "updatedAt"]},
}
ENTRY_FILTERS = {
    **SHARED,
    "name": STR,
    "scope": ONE_OR_MORE,
    "created_by": STR,
    "order_field": {"enum": ["name", "scope", "createdAt", "updatedAt"]},
}
SEARCH = {**INCLUDE, "name": STR, "order_field": {"enum": ["name", "createdAt"]}, "order_direction": DIRECTION}
ENTITY = {"enum": ["entry", "workbook", "collection", "restCatalog"]}
FAVORITE = {
    "type": "object",
    "required": ["entity_id", "entity_type"],
    "additionalProperties": False,
    "properties": {"entity_id": STR, "entity_type": ENTITY},
}

LOCK_ID = {"entry_id": STR, "operation_id": STR}
DURATION = {"duration_ms": {"type": "integer", "minimum": 1}}
NAVIGATION_TOOLS = [
    action_tool(
        "dl_entry_lock",
        "Acquire a native lock or extend/release this process's own live handle. "
        "No force, token input or takeover. Re-read the entry on a conflict.",
        {
            "acquire": ({**LOCK_ID, **DURATION}, ("entry_id", "duration_ms")),
            "extend": ({**LOCK_ID, **DURATION, "handle": STR}, ("entry_id", "duration_ms", "handle")),
            "release": ({**LOCK_ID, "handle": STR}, ("entry_id", "handle")),
        },
        read=False,
    ),
    action_tool(
        "dl_navigation",
        "Find scoped entry metadata, directory content, subjects or existing favorites. "
        "Use a numeric page for directory. Use page_token for entries and favorites.",
        {
            "entries": (
                {
                    **SEARCH,
                    **PAGE,
                    "scope": SCOPE,
                    "scopes": SCOPES,
                    "ids": IDS,
                    "created_by": IDS,
                    "type": {"anyOf": [STR, {**IDS, "maxItems": 10}]},
                    "exclude_locked": BOOL,
                    "ignore_shared": BOOL,
                    "ignore_workbooks": BOOL,
                    "include_links": BOOL,
                },
                (),
            ),
            "directory": (
                {
                    **SEARCH,
                    "scope": ONE_OR_MORE,
                    "created_by": {"anyOf": [STR, IDS]},
                    "path": STR,
                    "page": {"type": "integer", "minimum": 0},
                    "page_size": PAGE_SIZE,
                },
                (),
            ),
            "suggest": ({"search_text": STR}, ("search_text",)),
            "favorites": (
                {**PAGE, "entity_types": {"type": "array", "items": ENTITY, "minItems": 1, "uniqueItems": True}},
                (),
            ),
            "favorite_status": ({"entities": {**IDS, "items": FAVORITE}}, ("entities",)),
        },
        rules={"not": {"required": ["scope", "scopes"]}, "dependentRequired": {"order_direction": ["order_field"]}},
    ),
    action_tool(
        "dl_collections",
        "Read collection metadata, parent chain, filtered content, a batch by ID or root "
        "permissions. Set collection_id to null for root content. Unresolved IDs do not prove deletion.",
        {
            "collection": ({"collection_id": STR, **INCLUDE}, ("collection_id",)),
            "breadcrumbs": ({"collection_id": STR, **INCLUDE}, ("collection_id",)),
            "content": (
                {**BOOK_FILTERS, **PAGE, "mode": {"enum": ["all", "onlyCollections", "onlyWorkbooks", "onlyEntries"]}},
                ("collection_id",),
            ),
            "collections": ({"collection_ids": IDS}, ("collection_ids",)),
            "workbooks": ({"workbook_ids": IDS}, ("workbook_ids",)),
            "root_permissions": ({}, ()),
        },
        rules={"dependentRequired": {"order_direction": ["order_field"]}},
    ),
]

PRESERVE = {
    "type": "array",
    "maxItems": 1000,
    "uniqueItems": True,
    "items": {
        "type": "object",
        "required": ["object_id", "object_type"],
        "additionalProperties": False,
        "properties": {"object_id": STR, "object_type": {"enum": ["collection", "workbook", "folder", "entry"]}},
    },
}
STRUCTURE = {
    "create_collection": (
        {"title": STR, "parent_id": NULL_ID, "description": {"type": "string"}},
        ("parent_id", "title"),
    ),
    "update_collection": ({"collection_id": STR, "title": STR, "description": {"type": "string"}}, ("collection_id",)),
    "move_collection": ({"collection_id": STR, "parent_id": NULL_ID, "title": STR}, ("collection_id", "parent_id")),
    "move_collections": ({"collection_ids": IDS, "parent_id": NULL_ID}, ("collection_ids", "parent_id")),
    "delete_collection": ({"collection_id": STR}, ("collection_id",)),
    "delete_collections": ({"collection_ids": IDS}, ("collection_ids",)),
    "create_workbook": (
        {"title": STR, "collection_id": NULL_ID, "description": {"type": "string"}},
        ("collection_id", "title"),
    ),
    "update_workbook": ({"workbook_id": STR, "title": STR, "description": {"type": "string"}}, ("workbook_id",)),
    "move_workbook": ({"workbook_id": STR, "collection_id": NULL_ID, "title": STR}, ("workbook_id", "collection_id")),
    "move_workbooks": ({"workbook_ids": IDS, "collection_id": NULL_ID}, ("workbook_ids", "collection_id")),
    "delete_workbook": ({"workbook_id": STR}, ("workbook_id",)),
    "delete_workbooks": ({"workbook_ids": IDS}, ("workbook_ids",)),
    "create_folder": ({"key": STR}, ("key",)),
    "move_entry": ({"entry_id": STR, "destination": STR, "name": STR}, ("entry_id", "destination")),
    "delete_folder": ({"folder_id": STR}, ("folder_id",)),
}
PREVIEW = action_tool(
    "dl_container_preview",
    "Inspect exact structural scope, descendants, preserve targets, "
    "external consumers, destination, name conflicts and inherited access risk. No write.",
    {action: ({**props, "preserve": PRESERVE}, required) for action, (props, required) in STRUCTURE.items()},
)
NAVIGATION_TOOLS += [
    PREVIEW,
    tool(
        "dl_container_apply",
        "Apply an authorized scoped structure change from dl_container_preview. "
        "Repeat change, provider_scope and preview_digest exactly. Deletion also requires exact confirmed_delete.",
        {
            "change": PREVIEW["inputSchema"],
            "provider_scope": STR,
            "preview_digest": STR,
            "confirmed_delete": {**PRESERVE, "maxItems": 10000},
            "operation_id": STR,
        },
        ("change", "provider_scope", "preview_digest"),
        read=False,
        destructive=True,
    ),
]

TRANSFER_PRECONDITIONS = {"preview_digest": STR, "provider_scope": STR}
OP = {"operation_id": STR}
TRANSFER_REF = {"start_operation_id": STR}
EXPORT_TARGET = {"workbook_id": STR}
IMPORT_TARGET = {
    "artifact_path": STR,
    "artifact_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
    "collection_id": NULL_ID,
    "title": STR,
    "description": {"type": "string"},
    "cross_installation": BOOL,
    "reference_mapping": {
        "type": "object",
        "additionalProperties": STR,
        "maxProperties": 1000,
        "description": "Source shared entry ID to verified destination ID. Does not edit the native export.",
    },
}
IMPORT_FIELDS = ("artifact_path", "artifact_sha256", "collection_id", "title")
NAVIGATION_TOOLS += [
    tool("dl_tenant_details", "Read tenant feature settings for folders, export and DataLens Platform.", {}),
    action_tool(
        "dl_workbook_transfer_preview",
        "Check native export or import, access, unsupported entries, shared "
        "references and destination. Use cross_installation only for an explicitly requested transfer.",
        {"export": (EXPORT_TARGET, ("workbook_id",)), "import": (IMPORT_TARGET, IMPORT_FIELDS)},
    ),
    action_tool(
        "dl_workbook_export",
        "Start the reviewed export or cancel a pending export from this installation. "
        "This is a provider process separate from dl_backup_export. Requires export authority.",
        {
            "start": (
                {**OP, **TRANSFER_PRECONDITIONS, **EXPORT_TARGET},
                ("workbook_id", "preview_digest", "provider_scope"),
            ),
            "cancel": ({**OP, **TRANSFER_REF}, ("start_operation_id",)),
        },
        read=False,
        destructive=True,
    ),
    tool(
        "dl_workbook_import",
        "Start the reviewed native workbook import. Never modifies the provider's export "
        "envelope. Resolve missing references and review exact omitted IDs before any partial import.",
        {**OP, **TRANSFER_PRECONDITIONS, **IMPORT_TARGET, "accepted_omissions": {**IDS, "minItems": 0}},
        (*IMPORT_FIELDS, "preview_digest", "provider_scope"),
        read=False,
    ),
    action_tool(
        "dl_workbook_transfer_status",
        "Check a native process by the local start operation_id, retrieve "
        "a completed export as a private JSON file or verify the imported workbook and entry mapping.",
        {action: (TRANSFER_REF, ("start_operation_id",)) for action in ("export", "result", "import")},
    ),
]
