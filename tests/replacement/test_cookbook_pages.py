"""The published static Cookbook must be verifiable from a checkout alone."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from scripts.build_javascript_cookbook import check


def test_pages_match_the_published_manifest(tmp_path):
    source = Path(__file__).resolve().parents[2] / "docs" / "cookbook"
    site = shutil.copytree(source, tmp_path / "site")
    check(site)
    manifest = json.loads((site / "manifest.json").read_text())
    tab = site / manifest["recipes"][0]["locales"]["ru"]["files"][0]["path"]
    original = tab.read_bytes()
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
