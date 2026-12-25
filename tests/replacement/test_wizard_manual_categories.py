"""A filtered dimension can gain a category without changing series styles."""
import json
from copy import deepcopy
from pathlib import Path

import pytest
from test_native_wizard import DATE, REVENUE, draft, visual

from datalens_dev_mcp.api.schemas import OperationRegistry
from datalens_dev_mcp.authoring.validation import validate_drafts
from datalens_dev_mcp.wizard.native import validate_native_change, wizard_features

CATEGORY = DATE["guid"]
METRIC = REVENUE["guid"]
ROLES = {"x": [CATEGORY], "y": [METRIC], "colors": [CATEGORY], "shapes": [CATEGORY]}
COLORS = {"2025": "#46556D", "2026": "#456BAC"}
SHAPES = {"2025": {"dash": "Solid"}, "2026": {"dash": "Dash", "line_width": 3}}
SETTINGS = {"roles": ROLES, "dimension_shapes": SHAPES, "dimension_colors": COLORS,
            "additional_values": {"colors": ["2026"], "shapes": ["2026"]}}


def test_future_category_can_be_named_independently_of_current_filter():
    guide = Path(__file__).parents[2] / "skills/datalens-dataset-wizard/references/context-and-categories.md"
    example = json.loads(guide.read_text(encoding="utf-8").split("```json")[1].split("```")[0])
    assert {"roles": ROLES, **example} == SETTINGS
    before = deepcopy(SETTINGS)
    source = draft("line", **SETTINGS)
    result = validate_drafts([source])
    assert result["ok"], result
    chart = visual("line", **SETTINGS)
    assert chart["colors"]["settings"]["paletteManualValues"] == ["2026"]
    assert chart["colors"]["settings"]["mountedColors"] == COLORS
    shapes = chart["shapes"]["settings"]
    assert shapes["fieldGuid"] == CATEGORY and shapes["manualValues"] == ["2026"]
    assert shapes["mountedShapes"] == {"2025": "Solid", "2026": "Dash"}
    assert shapes["lineSettings"] == {"2026": {"lineWidth": 3}}
    assert before == SETTINGS
    registry = OperationRegistry.load("yacloud", "3")
    features = wizard_features("line", registry)["settings"]
    assert features["colors.settings.paletteManualValues"] == features["shapes.settings.manualValues"] == "array"
    saved = {"data": {"visualization": chart}}
    proposed = deepcopy(saved)
    proposed["data"]["visualization"]["shapes"]["settings"]["lineSettings"]["2026"]["lineWidth"] = 2
    validate_native_change(saved, proposed, registry)
    assert proposed["data"]["visualization"]["shapes"]["settings"]["manualValues"] == ["2026"]


def test_enterprise_keeps_supported_palette_without_claiming_manual_line_values():
    result = validate_drafts([draft("line", **SETTINGS)], installation="enterprise")
    assert not result["ok"] and "native_feature_unavailable" in str(result), result
    chart = visual("line", "enterprise", **{**SETTINGS, "additional_values": {"colors": ["2026"]}})
    assert chart["colors"]["settings"]["paletteManualValues"] == ["2026"]
    assert "manualValues" not in chart["shapes"]["settings"]
    assert chart["shapes"]["settings"]["mountedShapes"]["2026"] == "Dash"
    original = visual("line", roles=ROLES, dimension_colors=COLORS)
    assert "paletteManualValues" not in original["colors"]["settings"]


@pytest.mark.parametrize("edit", [
    {"additional_values": {"colors": ["Unknown"]}}, {"additional_values": {"colors": ["2026", "2026"]}},
    {"dimension_shapes": {"2026": {"dash": "Future"}}},
    {"dimension_shapes": {"2026": {"line_width": -1}}},
    {"roles": {**ROLES, "shapes": [METRIC]}}, {"roles": {**ROLES, "colors": [METRIC]}},
    {"measure_dashes": {METRIC: "Dot"}}, {"roles": {"x": [CATEGORY], "y": [METRIC]}},
])
def test_additional_values_require_a_defined_dimension_style(edit):
    assert not validate_drafts([draft("line", **{**SETTINGS, **edit})])["ok"]
