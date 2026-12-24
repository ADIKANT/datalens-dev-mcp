import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from private_files import assert_private
from test_l06_object_lifecycle import FakeBackend, FakeReader, rb, service

from datalens_dev_mcp.api.errors import InputContractError
from datalens_dev_mcp.authoring.artifacts import resolve_artifact
from datalens_dev_mcp.server import dl_compile_recipe, dl_editor_validate


def _make_card(directory, index):
    return dl_compile_recipe("kpi_sparkline", {
        "client_ref": f"total-{index}", "metric": {"label": "Volume"},
        "prepared_data": {"value": index, "previous": 0, "points": []},
    }, output_dir=str(directory))["draft_reference"]


def test_explicit_output_preserves_each_issued_draft_and_existing_files(tmp_path):
    previous = tmp_path / "draft.json"
    previous.write_text('{"keep":true}', encoding="utf-8")
    sibling = tmp_path / "renderer.js"
    sibling.write_text("keep", encoding="utf-8")
    refs = [_make_card(tmp_path, index) for index in (1, 2)]
    refs.append(dl_compile_recipe("native_detail_table", {
        "dataset_id": "synthetic", "client_ref": "table", "object_name": "Summary",
        "columns": [{"field_guid": "synthetic-field"}],
    }, output_dir=str(tmp_path))["draft_reference"])
    assert len({item["artifact_path"] for item in refs}) == 3
    assert previous.read_text() == '{"keep":true}' and sibling.read_text() == "keep"
    result = dl_editor_validate(drafts=refs)
    assert result["ok"] and not result["provider_writes"], result
    assert [item["client_ref"] for item in result["items"]] == ["total-1", "total-2", "table"]
    for ref in refs:
        path = Path(ref["artifact_path"])
        assert path.parent.parent == tmp_path.resolve()
        assert_private(path)
        assert ref["artifact_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        if ref != refs[-1]:
            assert_private(path.with_name("renderer.js"))
            script = path.with_name("renderer.js").read_text(encoding="utf-8")
            assert script and script in resolve_artifact(ref)["tabs"]["prepare.js"]


def test_same_recipe_can_compile_concurrently_under_one_root(tmp_path):
    with ThreadPoolExecutor(max_workers=4) as workers:
        refs = list(workers.map(lambda i: _make_card(tmp_path, i), range(8)))
    assert [resolve_artifact(ref)["client_ref"] for ref in refs] == [f"total-{i}" for i in range(8)]


def test_changed_draft_fails_validation_and_creation_before_effects(tmp_path):
    ref = _make_card(tmp_path, 11)
    path = Path(ref["artifact_path"])
    path.write_bytes(path.read_bytes() + b" ")
    validation = dl_editor_validate(drafts=[ref])
    assert not validation["ok"] and "artifact_sha256 mismatch" in str(validation)
    assert resolve_artifact({"artifact_path": str(path)})["client_ref"] == "total-11"
    backend = FakeBackend([])
    with pytest.raises(InputContractError, match="artifact_sha256 mismatch"):
        service(tmp_path, FakeReader({}), backend).create_objects([ref], {"workbook_id": "synthetic"})
    assert not backend.calls


def test_compiled_reference_travels_through_public_tool_contracts(tmp_path):
    from jsonschema import Draft202012Validator

    from datalens_dev_mcp.server import call_tool, list_tools

    ref = _make_card(tmp_path, 1)
    tools = {t["name"]: Draft202012Validator(t["inputSchema"]) for t in list_tools()}
    assert call_tool("dl_editor_validate", {"drafts": [ref]})["structuredContent"]["ok"]
    args = {"drafts": [ref], "destination": {"workbook_id": "synthetic"}}
    tools["dl_object_create"].validate(args)
    address = {"object_type": "editor_chart", "object_id": "chart", "expected_revision": "r1"}
    tools["dl_object_diff"].validate({**address, **ref})
    tools["dl_object_update"].validate({"changes": [{**address, **ref}]})
    for invalid in ({"object_type": "dashboard", "artifact_sha256": ref["artifact_sha256"]},
                    {**ref, "artifact_sha256": "invalid"}):
        assert not tools["dl_object_create"].is_valid({**args, "drafts": [invalid]})
        assert not dl_editor_validate(drafts=[invalid])["ok"]


def test_failed_renderer_write_removes_only_its_new_bundle(tmp_path, monkeypatch):
    from datalens_dev_mcp.authoring import artifacts

    saved = _make_card(tmp_path, 1)
    original = set(tmp_path.iterdir())

    def fail(path):
        raise OSError("storage unavailable")

    monkeypatch.setattr(artifacts, "create_private", fail)
    with pytest.raises(OSError, match="storage unavailable"):
        _make_card(tmp_path, 2)
    assert set(tmp_path.iterdir()) == original
    assert resolve_artifact(saved)["client_ref"] == "total-1"


def test_mcp_materialized_compile_returns_reference_not_renderer(tmp_path):
    result = dl_compile_recipe(
        "native_detail_table",
        {
            "dataset_id": "synthetic-dataset",
            "object_name": "Synthetic",
            "columns": [{"field_guid": "synthetic-field"}],
        },
        output_dir=str(tmp_path),
    )
    assert "draft" not in result
    draft = resolve_artifact(result["draft_reference"])
    assert draft["wizard"]["roles"]["columns"] == ["synthetic-field"]


def test_mcp_compile_materializes_to_external_state_by_default(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))

    result = dl_compile_recipe(
        "native_detail_table",
        {
            "dataset_id": "synthetic-dataset",
            "object_name": "Synthetic",
            "columns": [{"field_guid": "synthetic-field"}],
        },
    )

    assert "draft" not in result
    artifact = Path(result["draft_reference"]["artifact_path"])
    assert artifact.is_relative_to(tmp_path / "datalens-dev-mcp" / "recipe-artifacts")
    assert resolve_artifact(result["draft_reference"])["wizard"]["roles"]["columns"] == ["synthetic-field"]


def test_mcp_compile_response_is_a_compact_handle(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))

    result = dl_compile_recipe(
        "comparison_matrix",
        {
            "rows": [],
            "metric": {"label": "Synthetic"},
            "source": {
                "meta": {},
                "sources_js": "module.exports = {};",
                "prepare_js": "module.exports = {rows: []};",
            },
        },
    )

    assert set(result) == {"ok", "recipe_id", "summary", "draft_reference", "profile", "placement", "warnings"}
    assert set(result["summary"]) == {
        "technology",
        "object_type",
        "renderer_reused",
        "network_calls",
        "datalens_writes",
        "source_plan",
    }
    assert result["summary"]["source_plan"] == {"kind": "custom", "dependencies": "unverified"}
    handle = {k: v for k, v in result.items() if k != "warnings"}
    assert len(json.dumps(handle)) < 1_000
    assert len(json.dumps(result, ensure_ascii=False)) < 2_000
    reference = result["draft_reference"]
    path = Path(reference["artifact_path"])
    assert list(path.parent.iterdir()) == [path]
    assert len(json.dumps(resolve_artifact(reference))) > len(json.dumps(result)) * 5
    assert dl_editor_validate(drafts=[reference])["ok"]


def test_calendar_card_height_follows_the_visible_content_and_preserves_overrides(tmp_path):
    def compile_card(template, data, presentation=None, reference=None):
        result = dl_compile_recipe(
            "kpi_sparkline", {"template": template, "metric": {"label": "Sales", "additive": True},
                              "prepared_data": data},
            presentation=presentation, reference=reference, output_dir=str(tmp_path), project_root=str(tmp_path),
        )
        draft = resolve_artifact(result["draft_reference"])
        assert result["placement"] == draft["placement"]
        assert result["summary"]["datalens_writes"] == 0
        return draft["placement"].get("suggested_height"), draft["visual_contract"]["geometry"]["height"]

    rows = {"rows": [{"date": "2026-06-01", "value": 13}]}
    assert compile_card("kpi-mtd", rows) == (7, 7)
    assert compile_card("kpi-day", rows) == (6, 6)
    assert compile_card("kpi-mtd", rows, {"comparison": {"enabled": False}}) == (6, 6)
    assert compile_card("kpi-day", rows, {"comparison": {"enabled": False}}) == (5, 5)
    assert compile_card("kpi-mtd", rows, {"geometry": {"height": 9}}) == (9, 9)
    assert compile_card("kpi-mtd", rows, reference={"geometry": {"height": 4}}) == (4, 4)
    for invalid in (0, True, 6.5):
        with pytest.raises(InputContractError, match="geometry/height"):
            compile_card("kpi-mtd", rows, {"geometry": {"height": invalid}})
    assert compile_card("kpi-value-only", {"value": 13}) == (None, 4)


def test_single_editor_validation_resolves_compiled_artifact_reference(tmp_path):
    path = tmp_path / "draft.json"
    path.write_text(
        json.dumps(
            {
                "object_type": "advanced-chart_node",
                "variant": "advanced-chart_node",
                "source_aliases": [],
                "tabs": {
                    "meta.json": "{}",
                    "params.js": "module.exports = {};",
                    "sources.js": "module.exports = {};",
                    "prepare.js": "module.exports = {};",
                    "controls.js": "module.exports = {};",
                },
            }
        )
    )

    result = dl_editor_validate(draft={"artifact_path": str(path)})

    assert result["ok"] is True


def test_compile_preserves_large_old_issued_drafts_and_neighbors(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    root = tmp_path / "datalens-dev-mcp" / "recipe-artifacts"
    first = None
    for index in range(202):
        directory = root / f"issued-{index}"
        directory.mkdir(parents=True)
        path = directory / "draft.json"
        path.write_text(json.dumps({"object_type": "editor_chart", "data": "x" * (9 * 1024 * 1024 if index < 2 else 1)}))
        os.utime(directory, (100, 100))
        first = first or path
    result = dl_compile_recipe("native_detail_table", {"dataset_id": "synthetic", "object_name": "Synthetic",
                               "columns": [{"field_guid": "synthetic-field"}]})
    assert len(resolve_artifact({"artifact_path": str(first)})["data"]) == 9 * 1024 * 1024
    assert len(list(root.iterdir())) == 203
    assert resolve_artifact(result["draft_reference"])["wizard"]


def test_failed_default_compile_does_not_leave_an_empty_artifact(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))

    with pytest.raises(ValueError, match="unknown recipe_id"):
        dl_compile_recipe("unknown-recipe", {})

    root = tmp_path / "datalens-dev-mcp" / "recipe-artifacts"
    assert list(root.iterdir()) == []


def test_create_resolves_artifact_before_recording_and_writing(tmp_path):
    path = tmp_path / "draft.json"
    path.write_text(json.dumps({"object_type": "wizard_chart", "name": "Synthetic", "snapshot": {"data": {}}}))
    reader = FakeReader({("wizard_chart", "synthetic", "saved"): [rb("wizard_chart", "synthetic", "r1", {"data": {}})]})
    backend = FakeBackend([{"object_id": "synthetic"}])
    result = service(tmp_path, reader, backend).create_objects(
        [{"artifact_path": str(path), "client_ref": "table"}], {"workbook_id": "synthetic"}
    )
    assert result["status"] == "completed"
    assert "artifact_path" not in backend.calls[0][1]["draft"]
    assert backend.calls[0][1]["draft"]["name"] == "Synthetic"


def test_update_maps_compiled_editor_artifact_to_saved_data_without_echoing_renderer(tmp_path):
    from datalens_dev_mcp.authoring.recipes import compile_recipe

    path = tmp_path / "selector.json"
    draft = compile_recipe("selector", {
        "object_name": "Updated selector", "client_ref": "selector",
        "parameter": {"name": "priority_filter", "type": "string", "default": []},
        "consumers": ["matrix", "kpi"], "options": [{"title": "High", "value": "high"}],
    })["draft"]
    path.write_text(json.dumps(draft))
    current = {
        "entryId": "selector-id",
        "name": "Old selector",
        "revId": "r1",
        "data": {"meta": "old", "params": "old", "controls": "old", "manual": "preserve"},
        "unknown": {"preserve": True},
    }
    updated = {
        **current,
        "name": "Updated selector",
        "revId": "r2",
        "data": {
            **current["data"],
            **{filename.rsplit(".", 1)[0]: source for filename, source in draft["tabs"].items()},
        },
    }
    reader = FakeReader(
        {
            ("control_node", "selector-id", "saved"): [
                rb("control_node", "selector-id", "r1", current),
                rb("control_node", "selector-id", "r2", updated),
            ]
        }
    )
    backend = FakeBackend([{"object_id": "selector-id"}])

    result = service(tmp_path, reader, backend).update_objects(
        [
            {
                "artifact_path": str(path),
                "object_type": "control_node",
                "object_id": "selector-id",
                "expected_revision": "r1",
            }
        ]
    )

    assert result["status"] == "completed"
    snapshot = backend.calls[0][1]["snapshot"]
    assert snapshot["name"] == "Updated selector"
    assert snapshot["data"] == updated["data"]
    assert snapshot["unknown"] == {"preserve": True}
    assert "tabs" not in snapshot
    assert "bindings" not in snapshot


def test_artifact_reference_cannot_silently_override_content(tmp_path):
    with pytest.raises(ValueError, match="only"):
        resolve_artifact({"artifact_path": str(tmp_path / "draft.json"), "snapshot": {}})


def test_artifact_reference_rejects_recursive_reference(tmp_path):
    path = tmp_path / "draft.json"
    path.write_text(json.dumps({"artifact_path": str(path)}))
    with pytest.raises(ValueError, match="concrete JSON object"):
        resolve_artifact({"artifact_path": str(path)})


@pytest.mark.parametrize("case", ["valid", "substitution", "wrong_subtype", "stale"])
def test_custom_editor_artifact_preserves_tabs_and_binds_bytes_target_revision(tmp_path, case):
    import hashlib

    from datalens_dev_mcp.api.errors import InputContractError

    path = tmp_path / "custom.json"
    source = "module.exports = {controls: []};" + " " * 210000
    path.write_text(json.dumps({"object_type": "editor_chart", "variant": "control_node", "object_id": "selector",
                               "expected_revision": "r1", "tabs": {"controls.js": source}}))
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if case == "substitution":
        path.write_text(path.read_text() + " ")
    before = {"type": "control_node", "data": {"controls": "old", "params": "manual"}}
    after = {"type": "control_node", "data": {"controls": "module.exports = {\n  controls: []\n};", "params": "manual"}}
    current = rb("editor_chart", "selector", "r0" if case == "stale" else "r1", before)
    current["observed_identity"] = {"subtype": "table_node" if case == "wrong_subtype" else "control_node"}
    reader = FakeReader({("editor_chart", "selector", "saved"): ([current] if case == "valid" else []) + [current, rb("editor_chart", "selector", "r2", after)]})
    backend = FakeBackend([{"object_id": "selector"}])
    writer = service(tmp_path, reader, backend)
    change = {"object_type": "editor_chart", "object_id": "selector", "expected_revision": "r1",
              "artifact_path": str(path), "artifact_sha256": digest}
    if case == "valid":
        diff = writer.diff(**change)
        assert diff["artifact_sha256"] == digest
        assert [row["path"] for row in diff["changes"]] == ["/data/controls"]
    if case == "substitution":
        with pytest.raises(InputContractError, match="sha256"):
            writer.update_objects([change])
    else:
        result = writer.update_objects([change])
        assert result["status"] == {"valid": "completed", "wrong_subtype": "failed", "stale": "blocked"}[case]
        if case == "valid":
            assert result["results"][0]["artifact_sha256"] == digest
            assert backend.calls[0][1]["snapshot"]["data"] == after["data"]
    if case != "valid":
        assert backend.calls == []
