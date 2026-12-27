"""Stable plugin-owned input shapes; provider payloads remain extensible."""

STRING = {"type": "string", "minLength": 1}


def _dashboard_collection_change(*keys: str, controls: bool = False, groups: bool = False) -> dict:
    identity = {key: STRING for key in keys}
    result = {
        "type": "object",
        "minProperties": 1,
        "additionalProperties": False,
        "properties": {
            "add": {
                "type": "array",
                "minItems": 1,
                "items": {"type": "object", "properties": identity, "required": list(keys)},
            },
            "update": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "type": "object",
                    "properties": {
                        **identity,
                        "patch": {
                            "type": "object",
                            "minProperties": 1,
                            "not": {"anyOf": [{"required": [key]} for key in keys]},
                        },
                    },
                    "required": [*keys, "patch"],
                    "additionalProperties": False,
                },
            },
            "remove": {
                "type": "array",
                "minItems": 1,
                "uniqueItems": True,
                "items": STRING
                if len(keys) == 1
                else {"type": "object", "properties": identity, "required": list(keys), "additionalProperties": False},
            },
        },
    }
    if controls:
        update = result["properties"]["update"]["items"]
        update["properties"]["namespace"] = STRING
        update["properties"]["patch"]["not"]["anyOf"].append({"required": ["namespace"]})
        result["properties"]["remove"]["items"] = {
            "oneOf": [
                STRING,
                {
                    "type": "object",
                    "properties": {"id": STRING, "namespace": STRING},
                    "required": ["id"],
                    "additionalProperties": False,
                },
            ]
        }
        if groups:
            update["required"] = list(keys)
            update["anyOf"] = [{"required": [field]} for field in ("patch", "group", "charts")]
            update["properties"]["charts"] = _dashboard_collection_change("id")
            update["properties"]["group"] = _dashboard_collection_change("id", controls=True)
    return result


DASHBOARD_PATCH = {
    "type": "object",
    "properties": {
        "description": {"type": "string", "description": "Edit annotation.description alongside the addressed tabs."},
        "tabs": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["id"],
                "additionalProperties": False,
                "anyOf": [{"required": [key]} for key in ("patch", "items", "globalItems", "layout", "connections")],
                "properties": {
                    "id": STRING,
                    "patch": {
                        "type": "object",
                        "minProperties": 1,
                        "additionalProperties": False,
                        "properties": {"title": STRING, "aliases": {"type": "object"}, "settings": {"type": "object"}},
                    },
                    "items": _dashboard_collection_change("id", controls=True, groups=True),
                    "globalItems": _dashboard_collection_change("id", controls=True, groups=True),
                    "layout": _dashboard_collection_change("i"),
                    "connections": _dashboard_collection_change("from", "to"),
                },
            },
        }
    },
    "required": ["tabs"],
    "additionalProperties": False,
}

PUBLISH_TARGET = {
    "type": "object",
    "properties": {
        "object_type": STRING,
        "object_id": STRING,
        "branch": {"const": "saved"},
        "expected_saved_revision": {**STRING, "description": "Revision ID verified on a fresh saved read."},
    },
    "required": ["object_type", "object_id"],
    "additionalProperties": False,
}
TARGET = {
    "type": "object",
    "properties": {
        "object_type": STRING,
        "object_id": STRING,
        "branch": {"enum": ["saved", "published"]},
        "revision_id": STRING,
        "expected_saved_revision": STRING,
    },
    "required": ["object_type", "object_id"],
    "additionalProperties": False,
}
REPORT_PATCH = {
    "type": "object",
    "minProperties": 1,
    "additionalProperties": False,
    "properties": {
        "description": {"type": "string"},
        "slides_order": {"type": "array", "items": STRING, "uniqueItems": True, "minItems": 1},
        "slide_settings": {"type": "object", "additionalProperties": {"type": "object"}},
        "visual_settings": {"type": "object"},
        "edits": {
            "type": "array",
            "minItems": 1,
            "maxItems": 500,
            "items": {
                "type": "object",
                "required": ["group_id", "item_id"],
                "additionalProperties": False,
                "anyOf": [{"required": ["data"]}, {"required": ["layout"]}],
                "dependentRequired": {"tab_id": ["data"]},
                "properties": {
                    "group_id": STRING,
                    "item_id": STRING,
                    "tab_id": STRING,
                    "data": {"type": "object", "minProperties": 1},
                    "layout": {
                        "type": "object",
                        "minProperties": 1,
                        "additionalProperties": False,
                        "properties": {
                            k: {"type": "number", "minimum": 0 if k in "xy" else 1} for k in ("x", "y", "w", "h")
                        },
                    },
                },
            },
        },
    },
}
REPORT_DRAFT = {
    "type": "object",
    "required": ["data"],
    "additionalProperties": False,
    "properties": {
        "description": {"type": "string"},
        "meta": {"type": ["object", "null"]},
        "data": {
            "type": "object",
            "description": "Report data for the active installation. The v2 adapter supplies its required legacy version.",
            "required": ["counter", "salt", "slides", "slideGroups", "slideSettings", "slidesOrder", "visualSettings"],
            "properties": {
                "counter": {"type": "integer", "minimum": 1},
                "salt": STRING,
                "slides": {
                    "type": "array",
                    "minItems": 1,
                    "items": {"type": "object", "required": ["id"], "properties": {"id": STRING}},
                },
                "slideGroups": {
                    "type": "array",
                    "items": {"type": "object", "required": ["id", "items", "connections", "layout", "aliases"]},
                },
                "slideSettings": {"type": "object"},
                "visualSettings": {"type": "object"},
                "slidesOrder": REPORT_PATCH["properties"]["slides_order"],
            },
        },
        "filter_targets": {
            "type": "object",
            "additionalProperties": {
                "type": "object",
                "additionalProperties": {"type": "array", "items": STRING, "minItems": 1, "uniqueItems": True},
            },
        },
    },
}
CHANGE = {
    "type": "object",
    "properties": {
        "object_type": STRING,
        "object_id": STRING,
        "expected_revision": STRING,
        "patch": {"type": "object", "minProperties": 1},
        "artifact_path": STRING,
        "artifact_sha256": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
        "dashboard_patch": DASHBOARD_PATCH,
        "report_patch": REPORT_PATCH,
        "restore": {
            "type": "object",
            "properties": {
                "snapshot_path": STRING,
                "sha256": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
                "paths": {"type": "array", "minItems": 1, "maxItems": 50, "uniqueItems": True,
                          "items": {"type": "string", "pattern": "^/"}},
            },
            "required": ["snapshot_path", "sha256", "paths"],
            "additionalProperties": False,
        },
        "remove_global_params": {"type": "array", "minItems": 1, "maxItems": 50, "uniqueItems": True, "items": STRING},
    },
    "required": ["object_type", "object_id"],
    "oneOf": [
        {"required": ["patch"]},
        {"required": ["artifact_path"]},
        {"required": ["restore", "expected_revision"]},
        {"required": ["report_patch", "expected_revision"], "properties": {"object_type": {"const": "report"}}},
        {"required": ["dashboard_patch", "expected_revision"], "properties": {"object_type": {"const": "dashboard"}}},
        {
            "required": ["remove_global_params", "expected_revision"],
            "properties": {"object_type": {"const": "dashboard"}},
        },
    ],
    "dependentSchemas": {
        "artifact_sha256": {"required": ["artifact_path"]},
        "report_patch": {
            "required": ["expected_revision"],
            "properties": {
                "object_type": {"const": "report"},
                "patch": False,
                "artifact_path": False,
                "remove_global_params": False,
                "dashboard_patch": False,
            },
        },
        "dashboard_patch": {
            "required": ["expected_revision"],
            "properties": {
                "object_type": {"const": "dashboard"},
                "patch": False,
                "artifact_path": False,
                "remove_global_params": False,
            },
        },
    },
    "additionalProperties": False,
}
FIELD = {
    "type": "object",
    "properties": {
        "guid": STRING,
        "title": {"type": "string"},
        "name": {"type": "string"},
        "formula": {"type": "string"},
        "data_type": STRING,
        "aggregation": STRING,
    },
    "required": ["guid"],
    "additionalProperties": True,
}
FILTER = {
    "type": "object",
    "properties": {"guid": STRING, "operation": STRING, "values": {"type": "array"}},
    "required": ["guid", "operation", "values"],
    "additionalProperties": True,
}
SORT = {
    "type": "object",
    "properties": {"guid": STRING, "column": STRING, "direction": {"enum": ["asc", "desc"]}},
    "required": ["direction"],
    "oneOf": [{"required": ["guid"]}, {"required": ["column"]}],
    "additionalProperties": False,
}
PARAM = {
    "type": "object",
    "properties": {"guid": STRING, "value": {}},
    "required": ["guid", "value"],
    "additionalProperties": True,
}
DESTINATION = {
    "type": "object",
    "properties": {"workbook_id": STRING, "collection_id": STRING, "path": STRING},
    "oneOf": [{"required": [key]} for key in ("workbook_id", "collection_id", "path")],
    "additionalProperties": False,
}
DRAFT = {
    "type": "object",
    "properties": {
        "object_type": STRING,
        "artifact_path": STRING,
        "artifact_sha256": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
        "client_ref": STRING,
        "validation_scope": {
            "enum": ["complete_draft", "supplied_tabs"],
            "description": "Static single-draft scope; batch draft validation uses complete_draft. SDK create supplies omitted provider-required tabs.",
        },
        "depends_on": {"type": "array", "items": STRING},
        "dataset_fields": {
            "type": "array",
            "items": FIELD,
            "description": "Dataset field readback for complete offline Wizard payload validation.",
        },
        "connection": {
            "type": "object",
            "required": ["type", "parameters"],
            "additionalProperties": False,
            "properties": {"type": STRING, "parameters": {"type": "object"}},
        },
        "ql": {
            "type": "object",
            "required": ["connection_id", "language", "visualization", "roles"],
            "properties": {
                "connection_id": STRING,
                "language": {"enum": ["sql", "promql", "monitoringql"]},
                "visualization": STRING,
                "roles": {"type": "object"},
                "description": STRING,
                "query": STRING,
                "queries": {"type": "array", "items": {"type": "object"}},
                "params": {"type": "array", "items": {"type": "object"}},
                "legend_position": {"enum": ["auto", "top", "bottom", "left", "right"]},
            },
            "additionalProperties": False,
            "oneOf": [{"required": ["query"]}, {"required": ["queries"]}],
        },
        "report": REPORT_DRAFT,
        "dataset": {
            "type": "object",
            "description": "Use one connection_id, fields and either source or CH_SUBSELECT sources with separate "
                           "aliases. For joins set source_alias on each direct field and one relation per lookup "
                           "from the same root, "
                           "with left and right aliases, join_type left, boolean required and conditions containing "
                           "physical left and right column names and operator eq. Formulas use unique Dataset titles.",
        },
        "wizard": {
            "type": "object",
            "description": "Typed Wizard settings; family, project_root and presentation resolve the shared visual profile.",
        },
        "dashboard": {
            "type": "object",
            "description": "Typed tabs/items including selector_group; include a methodological hint for each analytical widget. Supports project_root and presentation.",
        },
    },
    "anyOf": [{"required": ["object_type"]}, {"required": ["artifact_path"]}],
    "dependentRequired": {"artifact_sha256": ["artifact_path"]},
    "additionalProperties": True,
}
READ_VIEW = {"type": "string", "enum": ["full", "summary", "projection"], "default": "full"}
READ_FIELDS = {
    "type": ["array", "null"],
    "minItems": 1,
    "items": {"type": "string", "pattern": "^/"},
    "uniqueItems": True,
}
