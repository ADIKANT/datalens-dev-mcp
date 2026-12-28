"""Reject retired runtime owners and private-file classes in release archives.

This structural check is not a substitute for a synthetic-fixture/privacy review.
"""

from __future__ import annotations

import ast
import json
import sys
import tarfile
import tomllib
import zipfile
from email.parser import Parser
from pathlib import Path, PurePosixPath

REQUIRED_RUNTIME = ("server.py", "api/sdk_adapter.py", "assets/recipes/registry.json",
                    "assets/recipes/templates.json", "authoring/template_bindings.py",
                    "authoring/visual_advice.py", "authoring/colors.py",
                    "assets/recipes/theme_ink.js", "assets/recipes/label_ink.js",
                    "assets/recipes/iso_week.js", "assets/recipes/calendar_window.js",
                    "assets/recipes/project_day.js", "assets/recipes/bar_columns.js", "assets/recipes/legend_focus.js",
                    "assets/recipes/legend_events.js",
                    "assets/recipes/row_model.js", "assets/recipes/row_view.js", "assets/recipes/series_colors.js",
                    "assets/recipes/heatmap_prepare.js", "assets/recipes/category_chart_renderer.js",
                    "assets/recipes/distribution_renderer.js", "assets/recipes/part_to_whole_renderer.js",
                    "assets/recipes/editor_table_renderer.js", "assets/recipes/sankey_renderer.js",
                    "assets/recipes/selector_group_renderer.js", "assets/recipes/source_status_renderer.js",
                    "assets/recipes/temporal_prepare.js", "assets/recipes/number_format.js",
                    "assets/recipes/comparison_format.js", "assets/recipes/compact_labels.js",
                    "assets/recipes/raw_data.js", "assets/recipes/data_status.js", "schemas/capability-coverage.json",
                    "schemas/supported-operations.json", "schemas/enterprise-schemas.json",
                    "schemas/yacloud-schemas.json", "schemas/yacloud-v2.json", "schemas/enterprise-v2.json",
                    "schemas/yacloud-pages.json", "schemas/enterprise-pages.json",
                    "_build_provenance.json")


def audit(path: Path) -> None:
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            contents = {name: archive.read(name) for name in names if not name.endswith("/")}
    else:
        with tarfile.open(path) as archive:
            names = archive.getnames()
            contents = {item.name: archive.extractfile(item).read() for item in archive.getmembers() if item.isfile()}
    forbidden = {"pipeline", "memory-bank", "__pycache__", ".git", "artifacts", ".env"}
    bad = [
        name
        for name in names
        if forbidden.intersection(Path(name).parts) or name.endswith((".pyc", ".env", ".pem", ".key"))
    ]
    if bad:
        raise ValueError(f"{path.name}: forbidden archive members: {bad}")
    for required in REQUIRED_RUNTIME:
        if not any(name.endswith("datalens_dev_mcp/" + required) for name in names):
            raise ValueError(f"{path.name}: missing {required}")
    runtime_paths = [name for name in contents if name.endswith("datalens_dev_mcp/__init__.py")]
    metadata_paths = [name for name in contents if name.endswith((".dist-info/METADATA", "/PKG-INFO"))]
    if len(runtime_paths) != 1 or not metadata_paths:
        raise ValueError("missing or ambiguous package version metadata")
    versions = [ast.literal_eval(node.value) for node in ast.parse(contents[runtime_paths[0]]).body
                if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__version__"
                                                       for t in node.targets)]
    versions.extend(Parser().parsestr(contents[name].decode())["Version"] for name in metadata_paths)
    for name, content in contents.items():
        if name.endswith("/pyproject.toml"):
            versions.append(tomllib.loads(content.decode())["project"]["version"])
        elif name.endswith("/.codex-plugin/plugin.json"):
            versions.append(json.loads(content)["version"])
    if not versions or len(set(versions)) != 1 or None in versions:
        raise ValueError("archive package metadata and content version differ")
    stamp_name = next(name for name in contents if name.endswith("datalens_dev_mcp/_build_provenance.json"))
    stamp = json.loads(contents[stamp_name])
    import hashlib
    prefix = stamp_name.removesuffix("_build_provenance.json")
    digest = hashlib.sha256()
    # Match the build and installed runtime's case-sensitive component order.
    for name in sorted(contents, key=lambda member: PurePosixPath(member).parts):
        if (name.startswith(prefix) and name != stamp_name
                and Path(name).suffix in {".py", ".json", ".js", ".md"}):
            digest.update(name[len(prefix):].encode())
            digest.update(b"\0")
            digest.update(contents[name])
    if (stamp.get("format") != 1 or stamp.get("package_version") != versions[0]
            or stamp.get("package_content_sha256") != digest.hexdigest()):
        raise ValueError("archive content does not match build provenance")
    print(f"{path.name}: structural archive, version and provenance audit passed")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("Provide wheel and/or source archive paths")
    for argument in sys.argv[1:]:
        audit(Path(argument))
