"""Assemble the self-contained functions that DataLens serializes independently."""

from importlib.resources import files
from textwrap import indent


def renderer_source(name: str) -> str:
    """Expand only packaged fragments, before binding any user input."""
    if not (name.endswith("_renderer.js") and name[:-3].isidentifier()):
        raise ValueError("Expected a packaged renderer name")
    root = files(__name__)
    template = root.joinpath(name).read_text(encoding="utf-8")
    fragments = {
        "// @include displayNumber": "number_format.js",
        "// @include comparisonFormat": "comparison_format.js",
        "// @include dataMessages": "data_status.js",
    }
    sections = []
    for line in template.splitlines(keepends=True):
        if line.strip() in fragments:
            prefix = line[:len(line) - len(line.lstrip())]
            sections.append(indent(root.joinpath(fragments[line.strip()]).read_text(encoding="utf-8"), prefix))
        else:
            sections.append(line)
    return "".join(sections)
