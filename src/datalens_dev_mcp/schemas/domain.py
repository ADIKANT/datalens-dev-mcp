"""Closed, domain-specific parameter schemas for the public MCP surface."""
from __future__ import annotations

from typing import Any

STR = {"type": "string", "minLength": 1}
BOOL = {"type": "boolean"}
OBJ = {"type": "object"}
EDITION = {"enum": ["yacloud", "enterprise"]}
VERSION = {"type": "string", "pattern": "^[1-9][0-9]?$"}
REVISION = {"branch": {"enum": ["saved", "published"]}, "revision_id": STR}
DIMENSION = {"type": "integer", "minimum": 1, "maximum": 6000}
IDS = {"type": "array", "items": STR, "minItems": 1, "maxItems": 1000, "uniqueItems": True}


def tool(name: str, description: str, fields: dict[str, Any], required: tuple[str, ...] = (), *,
         read: bool = True, destructive: bool = False, rules: dict | None = None) -> dict:
    return {"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": fields, "required": list(required),
                            "additionalProperties": False, **(rules or {})},
            "annotations": {"readOnlyHint": read, "destructiveHint": destructive,
                            "idempotentHint": read, "openWorldHint": True}}


EVIDENCE_TOOLS = [
    tool("dl_capabilities", "Filter edition contracts, implementation, installation availability and verification. "
         "Use refresh to inspect the selected Swagger and include_features for native settings and connectors.",
         {"installation": EDITION, "api_version": VERSION, "method": STR, "group": STR, "object_type": STR,
          "effect": STR, "experimental": BOOL, "implemented": BOOL, "available": BOOL, "changed": BOOL,
          "connector_type": STR, "editor_variant": STR, "visualization": STR,
          "permission_check": BOOL, "include_features": BOOL, "refresh": BOOL,
          "page_size": {"type": "integer", "minimum": 1, "maximum": 200}, "offset": {"type": "integer", "minimum": 0}}),
    tool("dl_chart_data", "Execute a saved Wizard, QL or Editor chart on its source. Keep per-table order and rawData. "
         "Choose branch or revision_id. Historical Editor and QL may require elevated source access.",
         {"chart_id": STR, **REVISION, "params": {"type": "object", "additionalProperties": {
             "anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]}},
          "max_rows": {"type": "integer", "minimum": 1, "maximum": 100000}},
         ("chart_id",), rules={"not": {"required": ["branch", "revision_id"]}}),
    tool("dl_screenshot", "Render a private chart or dashboard image. S3 delivery requires explicit upload authority. "
         "A screenshot cannot prove interactive behavior.",
         {"object_type": {"enum": ["chart", "dashboard"]}, "object_id": STR, "width": DIMENSION, "height": DIMENSION,
          "full_page": BOOL, "format": {"enum": ["png", "jpeg", "jpg"]}, "query_params": OBJ,
          "s3": BOOL, "allow_upload": BOOL, "inline_base64": BOOL}, ("object_type", "object_id"), read=False),
    tool("dl_entry_state_get", "Read the exact dashboard state and verify its entry and hash.",
         {"entry_id": STR, "state_hash": STR}, ("entry_id", "state_hash")),
    tool("dl_entry_state_create", "Create a requested dashboard state and read it back.",
         {"entry_id": STR, "data": OBJ}, ("entry_id", "data"), read=False),
]
