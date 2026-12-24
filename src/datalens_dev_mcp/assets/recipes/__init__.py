"""Assemble the self-contained functions that DataLens serializes independently."""

import json
from importlib.resources import files
from textwrap import indent

# Unrated series share these swatches across Wizard and Editor.
SERIES_PALETTE = (
    "#2866B2", "#7554AB", "#128197", "#DD922A", "#A64F99", "#46A4BE",
    "#6666C2", "#5799DF", "#A482D3", "#235078", "#D174A9", "#58677F",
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
        "// @include legendFocus": "legend_focus.js",
        "// @include seriesColors": "series_colors.js",
        "// @include rowModel": "row_model.js",
        "// @include rowView": "row_view.js",
        "// @include barColumns": "bar_columns.js",
        "// @include isoWeek": "iso_week.js",
        "// @include displayNumber": "number_format.js",
        "// @include comparisonFormat": "comparison_format.js",
        "// @include dataMessages": "data_status.js",
    }
    sections = []
    for line in template.splitlines(keepends=True):
        if line.strip() in fragments:
            prefix = line[:len(line) - len(line.lstrip())]
            name = fragments[line.strip()]
            source = root.joinpath(name).read_text(encoding="utf-8")
            if name == "series_colors.js":
                source = source.replace("__SERIES_PALETTE__", json.dumps(SERIES_PALETTE))
            sections.append(indent(source, prefix))
        else:
            sections.append(line)
    return "".join(sections)
