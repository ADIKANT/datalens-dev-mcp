"""Assemble the self-contained functions that DataLens serializes independently."""

import json
from importlib.resources import files
from textwrap import indent

from datalens_dev_mcp.assets.hints import ABBREVIATIONS

# Opaque marks, checked against both reference surfaces. These are not text colors.
SERIES_PALETTE = (
    "#2385E7", "#C37A1A", "#A06ADA", "#1698A4", "#D34DCE", "#978C28",
    "#7477EA", "#D46340", "#4694A8", "#A27F55", "#788DBE", "#76935B",
)
ACTUAL = "#4E86CC"
TARGET = "#C560A3"
SIGNALS = {"positive": "#19956E", "negative": "#D15F6F", "neutral": "#778599"}
# Split long CSS literals at property boundaries in the exported Editor source.
SECONDARY_INK = (
    "'color-mix(in srgb,var(--g-color-text-secondary,#667085) 45%,' + "
    "'var(--g-color-text-primary,#111827))'"
)
TIP_STYLE = (
    "'color:var(--g-color-text-primary,#111827);' + "
    "'background:var(--g-color-base-float,#fff);padding:10px'"
)


def renderer_source(name: str) -> str:
    """Expand only packaged fragments, before binding any user input."""
    if not (name.endswith("_renderer.js") and name[:-3].isidentifier()):
        raise ValueError("Expected a packaged renderer name")
    root = files(__name__)
    return expand_fragments(root.joinpath(name).read_text(encoding="utf-8"))


def expand_fragments(template: str) -> str:
    root = files(__name__)
    fragments = {
        "// @include seriesToolbar": "series_toolbar.js",
        "// @include legendEvents": "legend_events.js",
        "// @include legendFocus": "legend_focus.js",
        "// @include seriesColors": "series_colors.js",
        "// @include rowModel": "row_model.js",
        "// @include rowView": "row_view.js",
        "// @include heatValues": "heat_values.js",
        "// @include barColumns": "bar_columns.js",
        "// @include pageView": "page_view.js",
        "// @include detailTip": "detail_tip.js",
        "// @include isoWeek": "iso_week.js",
        "// @include displayNumber": "number_format.js",
        "// @include compactLabels": "compact_labels.js",
        "// @include comparisonFormat": "comparison_format.js",
        "// @include dataMessages": "data_status.js",
        "// @include labelInk": "label_ink.js",
        "// @include hintText": "hint_text.js",
        "// @include themeInk": "theme_ink.js",
    }
    sections = []
    for line in template.splitlines(keepends=True):
        if line.strip() in fragments:
            prefix = line[:len(line) - len(line.lstrip())]
            name = fragments[line.strip()]
            source = root.joinpath(name).read_text(encoding="utf-8")
            if name == "hint_text.js":
                source = source.replace("__ABBREVIATIONS__", ABBREVIATIONS)
            elif name == "series_colors.js":
                source = source.replace("__SERIES_PALETTE__", json.dumps(SERIES_PALETTE))
                source = source.replace("__SIGNAL_COLORS__", json.dumps(SIGNALS))
            sections.append(indent(source, prefix))
        else:
            sections.append(line)
    source = "".join(sections)
    for key, value in {"actual": ACTUAL, "target": TARGET, **SIGNALS}.items():
        source = source.replace(f"__{key.upper()}_MARK__", value)
    return source.replace("'__SECONDARY_INK__'", SECONDARY_INK).replace("'__TIP_STYLE__'", TIP_STYLE)
