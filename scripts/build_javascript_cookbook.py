"""Check the standalone Cookbook files deployed by GitHub Pages.

Keep the historical --check command usable with Python's standard library.
The static site has its own manifest and no longer depends on a runtime generator.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

LOCALES = {"ru", "en"}
OVERVIEWS = ("index.html", "README.md", "README_en.md", "preview.svg", "preview_en.svg")
ROUTES = {
    "editor_advanced": "advanced_visualization_count",
    "editor_js_control": "selector_recipe_count",
    "editor_table": "table_recipe_count",
}


def require(path: Path) -> None:
    if not path.is_file() or not path.stat().st_size:
        raise ValueError(f"Missing or empty Cookbook file {path}")


def exact(items, expected, label: str) -> None:
    if Counter(items) != Counter(expected):
        raise ValueError(f"Unexpected {label}")


def directories(folder: Path) -> list[str]:
    return [item.name for item in folder.iterdir() if item.is_dir()]


def page_data(folder: Path, catalog: dict | None = None) -> dict:
    """Pages render embedded snippets even when the linked downloads have changed."""
    path = folder / "index.html"
    _, marker, tail = path.read_text(encoding="utf-8").partition('<script id="cookbook-data" type="application/json">')
    raw, close, _ = tail.partition("</script>")
    if not marker or not close:
        raise ValueError(f"Missing Cookbook data in {path}")
    data = json.loads(raw)
    if catalog and any(data[key] != catalog[key] for key in ("recipes", "cases", "tips")):
        raise ValueError(f"Outdated catalog in {path}")
    return data


def check_copy(folder: Path, snippets: dict[str, str]) -> None:
    files = list(folder.iterdir())
    exact(snippets.keys(), (path.name for path in files), f"copy tabs for {folder}")
    for path in files:
        if snippets[path.name].removesuffix("\n") != path.read_text(encoding="utf-8").removesuffix("\n"):
            raise ValueError(f"Copy differs from download for {path}")


def check(site: Path) -> None:
    for file in site.rglob("*"):
        if file.is_symlink():
            raise ValueError(f"Linked file in Cookbook {file}")
    manifest = json.loads((site / "manifest.json").read_bytes())
    for folder in (site, site / "cases", site / "visualizations"):
        require(folder / "index.html")
    for kind in ("recipe", "case"):
        entries = manifest[kind + "s"]
        root = site / (kind + "s")
        if len(entries) != manifest[kind + "_count"] or not entries:
            raise ValueError(f"Incorrect {kind} count")
        exact((item["slug"] for item in entries), directories(root), f"{kind} folders")
        for item in entries:
            for name in OVERVIEWS:
                require(root / item["slug"] / name)

    catalog = page_data(site)
    for folder in (site / "cases", site / "visualizations"):
        page_data(folder, catalog)
    summaries = {item["slug"]: item["summary"] for item in catalog["recipes"]}
    exact((item["slug"] for item in catalog["recipes"]), directories(site / "recipes"), "catalog contents")
    routes = {route: manifest[key] for route, key in ROUTES.items()}
    exact((recipe["route"] for recipe in manifest["recipes"]), routes, "recipe totals")
    for recipe in manifest["recipes"]:
        code = site / "recipes" / recipe["slug"] / "code"
        copies = page_data(code.parent, catalog)["recipe"]
        tabs = [*recipe["tabs"], "schema.json", "example_input.json"]
        exact(recipe["locales"].keys(), LOCALES, f"locales for {code}")
        exact(directories(code), LOCALES, f"locale folders for {code}")
        for lang, version in recipe["locales"].items():
            folder = code / lang
            exact((path.name for path in folder.iterdir()), tabs, f"tab files in {folder}")
            paths = [(folder / name).relative_to(site).as_posix() for name in tabs]
            exact((f["path"] for f in version["files"]), paths, f"tab paths for {folder}")
            for record in version["files"]:
                # Manifest lengths and digests cover canonical LF text, including on a CRLF checkout.
                body = (site / record["path"]).read_bytes().replace(b"\r\n", b"\n")
                if len(body) != record["bytes"] or hashlib.sha256(body).hexdigest() != record["sha256"]:
                    raise ValueError(f"Size or checksum differs for {record['path']}")

            version_copy = copies[lang]
            summary = summaries[recipe["slug"]][lang]
            readme = code.parent / ("README.md" if lang == "ru" else "README_en.md")
            if not summary or version_copy["summary"] != summary or summary not in readme.read_text(encoding="utf-8"):
                raise ValueError(f"Outdated catalog summary in {folder}")
            check_copy(folder, {**version_copy["tabs"], **version_copy["support_files"]})

    variants = [set(recipe["tabs"]) for recipe in manifest["recipes"]]
    for case in manifest["cases"]:
        folder = site / "cases" / case["slug"] / "objects"
        names = directories(folder)
        if not names or len(names) != case["object_count"]:
            raise ValueError(f"Unexpected object count in {folder}")
        objects = page_data(folder.parent, catalog)["case"]["objects"]
        exact((obj["id"] for obj in objects), names, f"case objects for {folder}")
        copies = {obj["id"]: obj["localized"] for obj in objects}
        for name in names:
            obj = folder / name
            exact(directories(obj), case["source_modes"], f"source modes for {obj}")
            for mode in case["source_modes"]:
                code = obj / mode / "code"
                exact(directories(code), LOCALES, f"locales for {code}")
                for lang in LOCALES:
                    files = list((code / lang).iterdir())
                    if {file.name for file in files} not in variants:
                        raise ValueError(f"Incomplete case tabs in {code / lang}")
                    if any(not file.is_file() for file in files):
                        raise ValueError(f"Invalid case files in {code / lang}")
                    require(code / lang / "meta.json")
                    check_copy(code / lang, copies[name][lang]["modes"][mode])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", required=True, action="store_true")
    parser.parse_args()
    check(Path(__file__).resolve().parents[1] / "docs" / "cookbook")
    print("Cookbook pages, previews, case tabs, copy buttons and recipe checksums verified.")
