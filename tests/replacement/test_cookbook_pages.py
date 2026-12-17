"""The published static Cookbook must be verifiable from a checkout alone."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from scripts.build_javascript_cookbook import check, page_data


def test_pages_match_the_published_manifest(tmp_path):
    source = Path(__file__).resolve().parents[2] / "docs" / "cookbook"
    site = shutil.copytree(source, tmp_path / "site")
    check(site)
    manifest = json.loads((site / "manifest.json").read_text())
    tab = site / manifest["recipes"][0]["locales"]["ru"]["files"][0]["path"]
    original = tab.read_bytes()
    tab.write_bytes(original.replace(b"\n", b"\r\n"))
    check(site)
    tab.write_bytes(b" " * len(original))
    with pytest.raises(ValueError, match="checksum"):
        check(site)
    tab.write_bytes(original)
    preview = site / "cases" / manifest["cases"][0]["slug"] / "preview_en.svg"
    preview.unlink()
    with pytest.raises(ValueError, match="preview_en.svg"):
        check(site)


def test_pages_reject_manifest_paths_outside_code_folder(tmp_path):
    source = Path(__file__).resolve().parents[2] / "docs" / "cookbook"
    site = shutil.copytree(source, tmp_path / "site")
    manifest = site / "manifest.json"
    data = json.loads(manifest.read_text())
    data["recipes"][0]["locales"]["en"]["files"][0]["path"] = "../meta.json"
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="tab paths"):
        check(site)


def test_public_guides_and_examples_use_the_same_russian_spelling():
    root = Path(__file__).resolve().parents[2]
    copy = [root / "README.md", root / "scripts" / "check_rendered_gallery.py"]
    for folder in ("docs", "skills"):
        copy.extend((root / folder).rglob("*.md"))
    for extension in ("*.js", "*.html", "*.json"):
        copy.extend((root / "docs/cookbook").rglob(extension))
    # Provider schemas and user input must retain their original spelling.
    assert not [p.relative_to(root) for p in copy if "\u0451" in p.read_text(encoding="utf-8").lower()]


@pytest.mark.parametrize("page", ["recipes/scatter", "cases/filters-and-detail"])
def test_copy_button_uses_the_published_source(tmp_path, page):
    source = Path(__file__).resolve().parents[2] / "docs" / "cookbook"
    site = shutil.copytree(source, tmp_path / "site")
    path = site / page / "index.html"
    html = path.read_text()
    start, marker, tail = html.partition('<script id="cookbook-data" type="application/json">')
    body, close, end = tail.partition("</script>")
    data = json.loads(body)
    if "recipe" in data:
        tabs = data["recipe"]["ru"]["tabs"]
    else:
        tabs = data["case"]["objects"][0]["localized"]["ru"]["modes"]["dataset"]
    tabs["params.js"] += "\n// Outdated copy"
    path.write_text(start + marker + json.dumps(data, ensure_ascii=False) + close + end)
    with pytest.raises(ValueError, match="Copy differs.*params.js"):
        check(site)


def test_library_rejects_an_outdated_reading_hint(tmp_path):
    source = Path(__file__).resolve().parents[2] / "docs" / "cookbook"
    site = shutil.copytree(source, tmp_path / "site")
    path = site / "recipes" / "cumulative-line" / "index.html"
    text = path.read_text()
    summary = page_data(path.parent)["recipe"]["ru"]["summary"]
    assert summary and summary in text
    path.write_text(text.replace(summary, "Old copy"))
    with pytest.raises(ValueError, match="catalog"):
        check(site)


def test_advanced_recipes_include_the_reading_hint():
    recipes = Path(__file__).resolve().parents[2] / "docs" / "cookbook" / "recipes"
    for folder in recipes.iterdir():
        if not folder.is_dir():
            continue
        for item in page_data(folder)["recipe"].values():
            if item["route"] == "editor_advanced":
                assert json.dumps(item["summary"], ensure_ascii=False) in item["tabs"]["prepare.js"], folder.name


def test_static_selectors_describe_their_real_inputs():
    recipes = Path(__file__).resolve().parents[2] / "docs" / "cookbook" / "recipes"
    for name in ("date-range-selector", "search-selector", "static-selector"):
        for lang, text in (("ru", "не нужен"), ("en", "No external source")):
            folder = recipes / name / "code" / lang
            assert json.loads((folder / "meta.json").read_bytes())["links"] == {}
            assert text in (folder / "sources.js").read_text(encoding="utf-8")
            readme = recipes / name / ("README.md" if lang == "ru" else "README_en.md")
            assert "CUSTOMIZE" not in readme.read_text(encoding="utf-8")


def test_localization_preserves_native_control_keys():
    root = Path(__file__).resolve().parents[2] / "docs" / "cookbook"
    for item in json.loads((root / "manifest.json").read_bytes())["recipes"]:
        if item["route"] != "editor_js_control":
            continue
        path = root / "recipes" / item["slug"] / "code"
        count = (path / "en/controls.js").read_text().count("updateOnChange: true")
        assert count and (path / "ru/controls.js").read_text().count("updateOnChange: true") == count, path
