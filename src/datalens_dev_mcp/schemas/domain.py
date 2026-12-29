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


def action_tool(name: str, description: str, variants: dict[str, tuple[dict, tuple[str, ...]]], *,
                read: bool = True, destructive: bool = False, rules: dict | None = None) -> dict:
    """Expose a finite action set with disjoint field contracts, including to tools/list clients."""
    accepted: dict[str, list[dict]] = {}
    for properties, _ in variants.values():
        for field, schema in properties.items():
            choices = accepted.setdefault(field, [])
            if schema not in choices:
                choices.append(schema)
    fields = {"action": {"type": "string", "enum": list(variants)}}
    fields.update({field: choices[0] if len(choices) == 1 else {"anyOf": choices}
                   for field, choices in accepted.items()})
    branches = []
    for action, (properties, required) in variants.items():
        if set(required) - properties.keys():
            raise ValueError(f"{name}.{action} has undefined mandatory fields")
        branch = {field: schema if len(accepted[field]) > 1 else {} for field, schema in properties.items()}
        branches.append({"properties": {"action": {"const": action}, **branch},
                         "required": list(required), "additionalProperties": False})
    return tool(name, description, fields, ("action",), read=read, destructive=destructive,
                rules={"oneOf": branches, **(rules or {})})


PAGE_SIZE = {"type": "integer", "minimum": 1, "maximum": 200}
PAGE = {"page_size": PAGE_SIZE, "page_token": STR}
NULL_ID = {"type": ["string", "null"], "minLength": 1}


EVIDENCE_TOOLS = [
    tool("dl_html_page_preview", "Get a temporary private preview URL for one HTML page. Do not log or publish the URL.",
         {"entry_id": STR, **REVISION, "lang": {"enum": ["ru", "en"]},
          "theme": {"enum": ["light", "dark", "light-hc", "dark-hc", "system"]}}, ("entry_id",),
         rules={"not": {"required": ["branch", "revision_id"]}}),
    tool("dl_capabilities", "Filter edition contracts, implementation, installation availability and verification. "
         "For an exact method inspect method_check. Refresh only the active profile and API version. "
         "Compare other catalogs without refresh. Use include_features for native settings and connectors.",
         {"installation": EDITION, "api_version": VERSION, "method": STR, "group": STR, "object_type": STR,
          "effect": STR, "experimental": BOOL, "implemented": BOOL, "available": BOOL, "changed": BOOL,
          "connector_type": STR, "editor_variant": STR, "visualization": STR,
          "permission_check": BOOL, "include_features": BOOL, "refresh": BOOL,
          "page_size": {"type": "integer", "minimum": 1, "maximum": 200}, "offset": {"type": "integer", "minimum": 0}}),
    tool("dl_chart_data", "Execute a saved Wizard, QL or Editor chart on its source. Keep per-table order and rawData. "
         "Successful reads include elapsed_ms for the client request. Use timing_only=true to omit values and files "
         "and get failed_after_ms on a timed failure. "
         "On HTTP 427 with ERR.CHARTS.DATA_FETCHING_ERROR check the chart's error details before assigning a cause. "
         "Check dl_capabilities(method='getChartData') for revision_selectors before choosing branch or revision_id. "
         "Measure each widget's effective params separately from the default without params. One request can run several SQL queries. "
         "Enterprise 26.10 timing reports has_params and sql_query_count_verified=false. Without either revision selector, the provider chooses "
         "the revision. Historical Editor and QL may require elevated source access.",
         {"chart_id": STR, **REVISION, "params": {"type": "object", "additionalProperties": {
             "anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]}},
          "max_rows": {"type": "integer", "minimum": 1, "maximum": 100000}, "timing_only": BOOL},
         ("chart_id",), rules={"not": {"required": ["branch", "revision_id"]}}),
    tool("dl_screenshot", "Render a private chart or dashboard image. S3 delivery requires explicit upload authority. "
         "A screenshot cannot prove interactive behavior.",
         {"object_type": {"enum": ["chart", "dashboard"]}, "object_id": STR, "width": DIMENSION, "height": DIMENSION,
          "full_page": BOOL, "format": {"enum": ["png", "jpeg", "jpg"]}, "query_params": OBJ,
          "s3": BOOL, "allow_upload": BOOL, "inline_base64": BOOL, "operation_id": STR},
         ("object_type", "object_id"), read=False, rules={
             "if": {"required": ["s3"], "properties": {"s3": {"const": True}}},
             "then": {"required": ["allow_upload"],
                      "properties": {"allow_upload": {"const": True}, "inline_base64": {"const": False}}},
             "else": {"not": {"required": ["operation_id"]}},
         }),
    tool("dl_entry_state_get", "Verify a stored state by entry and hash. Check the current selection and linked "
         "widgets separately in a fresh view.",
         {"entry_id": STR, "state_hash": STR}, ("entry_id", "state_hash")),
    tool("dl_entry_state_create", "Save and read back a state only when requested. Use dl_entry_state_get to check "
         "an existing link with a state hash.",
         {"entry_id": STR, "data": OBJ, "operation_id": STR}, ("entry_id", "data"), read=False),
]
