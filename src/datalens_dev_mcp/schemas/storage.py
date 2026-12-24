"""A link permits access to one object. Issuing it never transfers the bytes."""

from datalens_dev_mcp.schemas.domain import BOOL, STR, action_tool, tool
from datalens_dev_mcp.schemas.platform import BYTE_SIZE, READ_ENV
from datalens_dev_mcp.schemas.preview import DIGEST, OPERATION, reviewed_tool

KEY = {**READ_ENV, "path": STR}
ETAG = {"type": "string", "pattern": "^[a-fA-F0-9]{32}(-[1-9][0-9]{0,8})?$"}
PREVIEW = action_tool(
    "dl_storage_preview",
    "Verify the exact bucket path and current version. For upload supply a private file and SHA-256 or the size and base64 MD5 for an external transfer.",
    {
        "download": ({**KEY, "sha256": DIGEST, "expected_etag": ETAG}, tuple(KEY)),
        "upload": (
            {
                **KEY,
                "source_file": STR,
                "sha256": DIGEST,
                "size": BYTE_SIZE,
                "content_md5": {"type": "string", "minLength": 24, "maxLength": 24},
                "expected_etag": ETAG,
            },
            tuple(KEY),
        ),
    },
    rules={
        "if": {"properties": {"action": {"const": "upload"}}},
        "then": {
            "oneOf": [
                {
                    "required": ["source_file", "sha256"],
                    "not": {"anyOf": [{"required": ["size"]}, {"required": ["content_md5"]}]},
                },
                {
                    "required": ["size", "content_md5"],
                    "not": {"anyOf": [{"required": ["source_file"]}, {"required": ["sha256"]}]},
                },
            ]
        },
    },
)
STORAGE_TOOLS = [
    PREVIEW,
    reviewed_tool(
        "dl_storage_link",
        "Issue one reviewed, temporary storage link. Keep it in this process or explicitly export it to a private temporary file. No object data is transferred.",
        PREVIEW,
        extra={"allow_temporary_link": BOOL, "export_to_file": BOOL, "allow_overwrite": BOOL},
    ),
    tool(
        "dl_storage_transfer",
        "Use an in-memory link once. Verify file digest, target version, size and provider readback. Never follow redirects or replay a failed upload.",
        {**OPERATION, "link_operation_id": STR, "allow_transfer": BOOL, "allow_overwrite": BOOL},
        ("link_operation_id",),
        read=False,
        destructive=True,
    ),
]
