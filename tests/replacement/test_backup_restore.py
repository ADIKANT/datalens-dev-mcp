"""Local snapshots belong to one scope and cannot replace a workbook transfer."""

import json

import pytest
from test_report_lifecycle import report_site

TARGET = {"object_type": "report", "object_id": "report"}


def exported(installation, tmp_path):
    site, doc = report_site(installation)
    result = site.invoke("backup_export", targets=[TARGET], output_dir=str(tmp_path))
    assert result["complete"], result
    entry = result["objects"][0]
    snapshot = tmp_path / entry["file"]
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert (
        json.loads(snapshot.read_text())["provider_scope"]
        == manifest["provider_scope"]
        == site.runtime.config.scope_id()
    )
    assert not manifest["restore_verified"]
    return (
        site,
        doc,
        {"snapshot_path": str(snapshot), "sha256": entry["sha256"], "paths": ["/data/slideSettings/slide/theme"]},
    )


def test_selective_restore_reuses_live_revision_and_keeps_neighbors(installation, tmp_path):
    site, doc, restore = exported(installation, tmp_path)
    doc["data"]["slideSettings"]["slide"].update(theme="dark", manual=True)
    doc["meta"]["future"] = True
    preview = site.invoke("object_diff", **TARGET, restore=restore, include_proposed=True)
    assert preview["ok"] and preview["changed_field_count"] == 1, preview
    assert preview["proposed"]["data"]["slideSettings"]["slide"] == {"theme": "light", "manual": True}
    change = {**TARGET, "restore": restore}
    assert not site.invoke("object_update", changes=[change])["ok"]
    assert not site.invoke("object_update", changes=[{**change, "expected_revision": "older"}])["ok"]
    assert not any(m == "updateReport" for m, _ in site.calls)
    saved = site.invoke("object_update", changes=[{**change, "expected_revision": preview["identity"]["revision_id"]}])
    assert saved["ok"], saved
    assert doc["data"]["slideSettings"]["slide"] == {"theme": "light", "manual": True}
    assert doc["meta"]["future"] is True and doc["publishedId"] == "live"


@pytest.mark.parametrize(
    "bad",
    [
        {"paths": ["/entryId"]},
        {"paths": ["/data/slides/0"]},
        {"paths": ["/data"]},
        {"paths": ["/meta/missing"]},
        {"sha256": "0" * 64},
    ],
)
def test_selective_restore_rejects_unscoped_unsafe_or_missing_fields(installation, tmp_path, bad):
    site, _, restore = exported(installation, tmp_path)
    assert not site.invoke("object_diff", **TARGET, restore={**restore, **bad})["ok"]
    assert not site.invoke("object_diff", object_type="report", object_id="other", restore=restore)["ok"]
    other, _ = report_site(installation, "enterprise")
    result = other.invoke("object_diff", **TARGET, restore=restore)
    assert not result["ok"] and "scope" in str(result).lower(), result
    assert not other.invoke("backup_export", targets=[TARGET], output_dir=str(tmp_path))["ok"]
    assert not other.calls
