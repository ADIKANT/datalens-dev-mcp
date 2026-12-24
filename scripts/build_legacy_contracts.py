"""Extract only v2 wire defaults and deterministic request fingerprints, never live examples.

Run in an isolated maintenance environment with the archived SDK. The installed
plugin always uses the current SDK. No RPC client can dispatch from this script.
"""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import datalens_sdk as sdk
from datalens_sdk.converter.wizard import WizardChartConverter

from datalens_dev_mcp.wizard.authoring import wizard_builder

TYPES = (
    "flat_table",
    "indicator",
    "line",
    "area",
    "area_100p",
    "column",
    "column_100p",
    "bar",
    "bar_100p",
    "pie",
    "donut",
    "funnel",
    "treemap",
    "scatter",
    "pivot_table",
)
SDK_RELEASE = "0.9.0"


def field_roles(kind):
    if kind == "indicator":
        return {"measures": ["quantity"]}
    if kind == "flat_table":
        return {"columns": ["category", "quantity"]}
    if kind == "pivot_table":
        return {"rows": ["category"], "measures": ["quantity"]}
    if kind == "scatter":
        return {"x": ["quantity"], "y": ["cost"], "points": ["category"]}
    x, y = ("quantity", "category") if kind.startswith("bar") else ("category", "quantity")
    return {"x": [x], "y": [y]}


def sample_dataset():
    return sdk.Dataset(
        id="synthetic-dataset",
        name="Example",
        result_schema=(
            {
                "type": "DIMENSION",
                "guid": "category",
                "title": "Category",
                "data_type": "string",
                "aggregation": "none",
            },
            {"type": "MEASURE", "guid": "quantity", "title": "Count", "data_type": "integer", "aggregation": "sum"},
            {"type": "MEASURE", "guid": "cost", "title": "Amount", "data_type": "float", "aggregation": "sum"},
        ),
    )


def sample_request(kind, fields):
    return {"visualization": kind, "dataset_id": fields.id, "roles": field_roles(kind)}


def sample_location():
    return sdk.EntryLocation.workbook("synthetic-workbook")


def digest(obj):
    wire = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(wire.encode()).hexdigest()


def reference(client, kind):
    fields = sample_dataset()
    spec = sample_request(kind, fields)
    if kind == "treemap":
        spec["legend"] = "hide"
    if kind == "pivot_table":
        spec["roles"]["y"] = spec["roles"].pop("measures")
    builder = wizard_builder(client, fields, spec, name="Example", location=sample_location())
    return WizardChartConverter.from_domain_create(builder.to_spec()).to_payload()


def render():
    if sdk.__version__ != SDK_RELEASE:
        raise RuntimeError("Use the isolated datalens-sdk 0.9.0 reference environment")
    output = {"sdk": SDK_RELEASE, "api_version": "2", "visualizations": {}, "fingerprints": {}}
    with (
        sdk.DataLensClientYC(http_client=object()) as client,
        patch("datalens_dev_mcp.authoring.profiles._read_config", return_value={}),
    ):
        for name in TYPES:
            request = reference(client, name)
            output["fingerprints"][name] = digest(request)
            data = request["data"]
            if name == "flat_table":
                output["common"] = {k: v for k, v in data.items() if not v or k in ("type", "version")}
            template = deepcopy(data["visualization"])
            for p in template["placeholders"]:
                p.pop("items", None)
            output["visualizations"][name] = template
    return json.dumps(output, sort_keys=True, ensure_ascii=False, indent=2) + "\n"


if __name__ == "__main__":
    target = Path(__file__).resolve().parents[1] / "src/datalens_dev_mcp/schemas/wizard-v2-templates.json"
    target.write_text(render(), encoding="utf-8")
