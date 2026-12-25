"""File import, schema sampling and reprocessing are separate from connection writes."""
from datalens_dev_mcp.schemas.domain import BOOL, STR, action_tool
from datalens_dev_mcp.schemas.preview import DIGEST, reviewed_tool


def _object(properties, *required):
    return {"type": "object", "additionalProperties": False, "properties": properties,
            "required": list(required or properties)}


def _items(fields):
    return {"type": "array", "items": fields, "minItems": 1, "maxItems": 1000, "uniqueItems": True}


_TYPES = ["date", "genericdatetime", "datetimetz", "integer", "uinteger", "string", "float", "boolean", "geopoint", "geopolygon", "markup", "heatmap", "array_int", "array_float", "array_str", "unsupported", "hierarchy", "tree_str", "tree_int", "tree_float"]
_OVERRIDES = _items(_object({"name": STR, "user_type": {"enum": _TYPES}}))
_TARGET = {"file_id": STR, "source_id": STR}
_SETTINGS = _object({"delimiter": {"enum": ["comma", "semicolon", "tab"]},
                     "encoding": {"enum": ["utf8", "windows1251", "utf8sig", "utf16"]},
                     "first_line_is_header": BOOL}, "first_line_is_header")
_AUTH = {"connection_id": STR, "credential_handle": {"type": "string", "pattern": "^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$"}}
_COMMON = {"id": STR, "title": STR, "first_line_is_header": BOOL}
_GOOGLE = _items(_object({**_COMMON, "sheet_id": {"type": "integer"}, "spreadsheet_id": STR}))
_YANDEX = _items(_object({**_COMMON, "sheet_id": STR, "private_path": STR, "public_link": STR},
                         *list(_COMMON), "sheet_id"))
_READ = action_tool(
    "dl_connection_file",
    "Inspect one Cloud file import, list sources after readiness or sample a source schema. Rows are opt-in. "
    "The schema action checks column type overrides without saving a connection.",
    {
        "status": ({"file_id": STR}, ("file_id",)),
        "sources": ({"file_id": STR}, ("file_id",)),
        "source_status": (_TARGET, tuple(_TARGET)),
        "schema": ({**_TARGET, "column_types": _OVERRIDES, "sample_rows": {"type": "integer", "minimum": 0, "maximum": 50}},
                   tuple(_TARGET)),
    },
)
_PREVIEW = action_tool(
    "dl_connection_file_preview",
    "Review importing a private CSV/XLSX, Google Sheet or Yandex Document, refreshing selected sources, or "
    "changing parsing settings. Use a scoped credential handle or a connection ID for private sheets. Never send tokens.",
    {
        "upload": ({"source_file": STR, "sha256": DIGEST}, ("source_file", "sha256")),
        "settings": ({**_TARGET, "data_settings": _SETTINGS, "title": STR}, (*_TARGET, "data_settings")),
        "google_sheet": ({"url": STR, **_AUTH}, ("url",)),
        "yandex_document": ({"public_link": STR, "private_path": STR, **_AUTH}, ()),
        "refresh_google": ({"sources": _GOOGLE, **_AUTH}, ("sources",)),
        "refresh_yandex": ({"sources": _YANDEX, **_AUTH}, ("sources",)),
    },
)
CONNECTION_FILE_TOOLS = [
    _READ, _PREVIEW,
    reviewed_tool(
        "dl_connection_file_apply", "Start one reviewed import or reprocessing. Check each file or source status "
        "before using its schema. This never changes the saved connection.",
        _PREVIEW, extra={"allow_import": BOOL, "allow_upload": BOOL}, required=("allow_import",),
    ),
]
