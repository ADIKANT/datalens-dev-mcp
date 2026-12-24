"""Convert typed Wizard config to the reviewed Public API v2 wire projection."""

from __future__ import annotations

import json
from collections import Counter
from copy import deepcopy
from functools import lru_cache
from importlib.resources import files

from datalens_dev_mcp.api.errors import InputContractError
from datalens_dev_mcp.wizard.native import NATIVE_SETTINGS

# The v2 OpenAPI describes data as an opaque object. Only settings corroborated
# by the historical converter may cross this boundary.
_SUPPORTED_NATIVE = {"formats", "row_count", "description", "axis_visibility"}
_LEGACY_ROLES = {"flat-table-columns": "columns", "pivot-table-columns": "columns"}


@lru_cache(maxsize=1)
def _reference():
    return json.loads(
        files("datalens_dev_mcp.schemas").joinpath("wizard-v2-templates.json").read_text(encoding="utf-8")
    )


def validate_legacy_settings(specification):
    kind = specification.get("visualization")
    if kind not in _reference()["visualizations"]:
        raise InputContractError(
            "native_feature_unavailable: no reviewed Public API v2 template for this visualization"
        )
    unsupported = set(specification) & (NATIVE_SETTINGS - _SUPPORTED_NATIVE | {"measure_colors"})
    if unsupported:
        raise InputContractError(
            f"native_feature_unavailable: wizard/{min(unsupported)} is not confirmed for Public API v2"
        )
    roles = specification["roles"]
    for field in ("shapes", "colors", "segments", "y2"):
        if roles.get(field):
            raise InputContractError(
                f"native_feature_unavailable: wizard/roles/{field} requires a reviewed v2 encoding"
            )
    if kind != "flat_table" and any(len(items) > 1 for name, items in roles.items() if name not in {"rows", "columns"}):
        raise InputContractError("native_feature_unavailable: multiple series are not verified with the v2 converter")


def legacy_wizard_payload(payload, dataset, specification):
    """Rebuild full field snapshots from the observed dataset, never from labels."""
    validate_legacy_settings(specification)
    kind = specification["visualization"]
    visual = payload["data"]["visualization"]
    fields = {field["guid"]: field for field in dataset.result_schema if field.get("guid")}
    if not fields or len(fields) != len(dataset.result_schema) or not dataset.id:
        raise InputContractError("Legacy Wizard requires a complete dataset with distinct GUIDs")
    if any(field.get("type") == "PARAMETER" for field in fields.values()):
        raise InputContractError("native_feature_unavailable: v2 parameter updates are not verified")
    counters = Counter()

    def expand(item):
        guid = item.get("guid")
        if guid not in fields or item.get("datasetId") != dataset.id:
            raise InputContractError("Unresolved v2 field or dataset binding")
        original = fields[guid]
        if original.get("type") not in {"DIMENSION", "MEASURE"}:
            raise InputContractError("Legacy Wizard requires a dimension or measure")
        target = {k: deepcopy(v) for k, v in original.items() if v is not None}
        if target.get("datasetId", dataset.id) != dataset.id:
            raise InputContractError("Unexpected dataset in a legacy field snapshot")
        target.update(deepcopy(item))
        if dataset.name:
            target.setdefault("datasetName", dataset.name)
        if not target.get("id"):
            category = original["type"].lower()
            target["id"] = f"{category}-{counters[category]}"
            counters[category] += 1
        return target

    reference = _reference()
    template = deepcopy(reference["visualizations"][kind])
    if visual["type"] != template["id"]:
        raise InputContractError("Unexpected chart type in the v2 projection")
    data = deepcopy(reference["common"])
    data.update(
        visualization=template,
        datasetsIds=[dataset.id],
        datasetsPartialFields=[
            [
                {"guid": guid, "title": field["title"], "calc_mode": field.get("calc_mode") or "direct"}
                for guid, field in fields.items()
            ]
        ],
    )
    assigned = {}
    for slot in template["placeholders"]:
        role = _LEGACY_ROLES.get(slot["id"], slot["id"])
        section = visual.get(role, {})
        if role == "colors" and kind in {"pie", "donut"}:
            items = deepcopy(assigned["dimensions"])
            data["colors"] = deepcopy(items)
            data["colorsConfig"] = {"fieldGuid": items[0]["guid"], "palette": "datalens-classic-20"}
        else:
            items = [expand(item) for item in section.get("items", [])]
        capacity = slot.get("capacity", -1)
        if slot.get("required") and not items or 0 <= capacity < len(items):
            raise InputContractError(f"Invalid field count in v2 Wizard {role}")
        assigned[role] = items
        slot["items"] = items
        for key in ("grid", "axisVisibility"):
            setting = "grid" if key == "grid" else "axis_visibility"
            if role in specification.get(setting, {}) and key in section.get("settings", {}):
                slot.setdefault("settings", {})[key] = section["settings"][key]
    settings = deepcopy(visual.get("chartSettings", {}))
    if kind == "indicator":
        settings["indicatorTitleMode"] = settings.pop("titleMode")
    data["extraSettings"] = settings
    if kind == "treemap":
        if specification.get("legend", "hide") not in ("hide", "show"):
            raise InputContractError("wizard/legend requires show or hide")
        settings["legendMode"] = specification.get("legend", "hide")
    if "labels_position" in specification:
        settings["labelsPosition"] = specification["labels_position"]
    if kind.startswith("bar"):
        settings.setdefault("labelsPosition", "inside")
        if not specification.get("sort"):
            data["sort"] = [{**assigned["x"][0], "direction": "DESC"}]
    for item in specification.get("sort", []):
        field = fields[item["field_guid"]]
        data["sort"].append(
            {
                "guid": field["guid"],
                "datasetId": dataset.id,
                "data_type": field["data_type"],
                "title": field["title"],
                "source": field.get("source") or "",
                "type": field["type"],
                "direction": item["direction"].upper(),
            }
        )
    data["labels"] = [expand(item) for item in visual.get("labels", {}).get("items", [])]
    for name, section in visual.items():
        if name not in {*assigned, "labels", "sort"} and isinstance(section, dict) and section.get("items"):
            raise InputContractError(f"native_feature_unavailable: v2 projection would drop {name}")
    return {**payload, "template": "datalens", "data": data}
