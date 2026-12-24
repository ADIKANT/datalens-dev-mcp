from __future__ import annotations

from pathlib import Path
from typing import Any

from datalens_dev_mcp.api.errors import DataLensApiError, UncertainWriteError
from datalens_dev_mcp.objects.write import ObjectMutationService
from datalens_dev_mcp.operation_store import OperationStore
from datalens_dev_mcp.server import list_tools


class FakeReader:
    def __init__(self, replies: dict[tuple[str, str, str], list[dict[str, Any]]]) -> None:
        self.replies = {key: list(value) for key, value in replies.items()}
        self.calls: list[tuple[str, str, str]] = []

    def object_get(self, object_type: str, object_id: str, *, branch: str = "saved", revision_id=None):
        del revision_id
        self.calls.append((object_type, object_id, branch))
        values = self.replies[(object_type, object_id, branch)]
        return values.pop(0) if len(values) > 1 else values[0]


class FakeBackend:
    def __init__(self, outcomes: list[dict[str, Any] | Exception]) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def _next(self, effect: str, payload: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((effect, payload))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def create(self, draft: dict[str, Any], destination: dict[str, Any]) -> dict[str, Any]:
        return self._next("create", {"draft": draft, "destination": destination})

    def update(self, object_type: str, object_id: str, snapshot: dict[str, Any]) -> dict[str, Any]:
        return self._next("update", {"object_type": object_type, "object_id": object_id, "snapshot": snapshot})

    def publish(self, object_type: str, object_id: str, saved: dict[str, Any]) -> dict[str, Any]:
        return self._next("publish", {"object_type": object_type, "object_id": object_id, "saved": saved})


def rb(kind: str, oid: str, rev: str, obj: dict[str, Any]) -> dict[str, Any]:
    return {
        "ok": True,
        "identity": {"object_type": kind, "object_id": oid, "branch": "saved", "revision_id": rev},
        "object": obj,
    }


def service(tmp_path: Path, reader: FakeReader, backend: FakeBackend) -> ObjectMutationService:
    return ObjectMutationService(reader=reader, backend=backend, store=OperationStore(tmp_path / "operations"))


def test_editor_create_and_existing_tab_update_format_source(tmp_path):
    compact = 'module.exports={head:[{name:"Value"}],rows:[{cells:[42]}]};'
    formatted = ('module.exports = {\n  head: [{\n    name: "Value"\n  }],\n'
                 '  rows: [{\n    cells: [42]\n  }]\n};')
    untouched = 'module.exports={legacy:true};'
    old = {"data": {"prepare": compact.replace("42", "41"), "params": untouched}}
    saved = {"data": {"prepare": formatted, "params": untouched}}
    reader = FakeReader({("editor_chart", "chart-1", "saved"): [
        rb("editor_chart", "chart-1", "r1", old),
        rb("editor_chart", "chart-1", "r2", saved),
    ]})
    backend = FakeBackend([{"object_id": "chart-1"}])
    writer = service(tmp_path, reader, backend)
    changes = [{"object_type": "editor_chart", "object_id": "chart-1", "expected_revision": "r1",
                "patch": {"data": {"prepare": compact, "params": untouched}}}]
    result = writer.update_objects(changes, operation_id="format-existing")
    assert result["results"][0].get("write_verified") is True
    assert backend.calls[0][1]["snapshot"] == saved
    assert changes[0]["patch"]["data"]["prepare"] == compact
    writer.update_objects(changes, operation_id="format-existing")
    assert len(backend.calls) == 1

    reader = FakeReader({("editor_chart", "chart-2", "saved"): [
        rb("editor_chart", "chart-2", "r1", {"data": {"prepare": formatted}}),
    ]})
    backend = FakeBackend([{"object_id": "chart-2"}])
    result = service(tmp_path, reader, backend).create_objects(
        [{"object_type": "editor_chart", "client_ref": "new", "tabs": {"prepare.js": compact}}],
        {"workbook_id": "wb-1"}, operation_id="format-new")
    assert result["results"][0].get("write_verified") is True
    assert backend.calls[0][1]["draft"]["tabs"]["prepare.js"] == formatted

    imported = {"entry": {"data": {"prepare": compact, "meta": '{"alias":"unchanged"}'}}}
    expected = {"entry": {"data": {"prepare": formatted, "meta": '{"alias":"unchanged"}'}}}
    reader = FakeReader({("editor_chart", "chart-3", "saved"): [
        rb("editor_chart", "chart-3", "r1", expected),
    ]})
    backend = FakeBackend([{"object_id": "chart-3"}])
    result = service(tmp_path, reader, backend).create_objects(
        [{"object_type": "editor_chart", "client_ref": "imported", "snapshot": imported}],
        {"workbook_id": "wb-1"}, operation_id="format-import")
    assert result["results"][0].get("write_verified") is True
    assert backend.calls[0][1]["draft"]["snapshot"] == expected
    assert imported["entry"]["data"]["prepare"] == compact


def test_editor_formatting_rejects_unsafe_batch_before_any_create(tmp_path):
    backend = FakeBackend([])
    result = service(tmp_path, FakeReader({}), backend).create_objects([
        {"object_type": "editor_chart", "client_ref": "good", "tabs": {"prepare.js": 'module.exports={value:42};'}},
        {"object_type": "editor_chart", "client_ref": "unsafe",
         "tabs": {"prepare.js": 'function value(){return\n{amount:42}}module.exports=value();'}},
    ], {"workbook_id": "wb-1"})
    assert result["results"][1]["status"] == "failed"
    assert backend.calls == []


def test_business_security_words_remain_semantic_during_readback(tmp_path):
    from copy import deepcopy

    old = {"entry": {"data": {"settings": {"globalParams": {
        "authorization_status": ["new"], "token_count": 0, "secret": "old", "token": 0,
    }}}}}
    patch = deepcopy(old)
    patch["entry"]["data"]["settings"]["globalParams"].update(
        authorization_status=["paid"], token_count=3, secret="new", token=1,
    )
    reader = FakeReader({("dashboard", "dash-1", "saved"): [
        rb("dashboard", "dash-1", "r1", old), rb("dashboard", "dash-1", "r2", old),
    ]})
    backend = FakeBackend([{"object_id": "dash-1"}])
    writer = service(tmp_path, reader, backend)
    result = writer.update_objects([
        {"object_type": "dashboard", "object_id": "dash-1", "patch": patch, "expected_revision": "r1"},
    ], operation_id="business-security-words")
    item = result["results"][0]
    assert item.get("write_verified") is not True
    assert item["verification_checks"]["content"] is False
    assert len(item["readback_diff"]) == 4
    assert writer.reconcile("business-security-words")["results"][0].get("write_verified") is not True
    assert len(backend.calls) == 1


def test_save_only_reads_saved_and_never_publishes(tmp_path: Path) -> None:
    reader = FakeReader(
        {("editor_chart", "chart-1", "saved"): [rb("editor_chart", "chart-1", "r1", {"id": "chart-1", "data": {}})]}
    )
    backend = FakeBackend([{"object_id": "chart-1"}])
    result = service(tmp_path, reader, backend).create_objects(
        [{"client_ref": "c1", "object_type": "editor_chart", "name": "Synthetic", "snapshot": {"data": {}}}],
        {"workbook_id": "wb-1"},
        delivery_mode="save",
        operation_id="op-save",
    )
    assert result["status"] == "completed"
    assert [effect for effect, _ in backend.calls] == ["create"]
    assert reader.calls == [("editor_chart", "chart-1", "saved")]


def test_receipt_admission_failure_is_pre_dispatch(tmp_path, monkeypatch):
    from datalens_dev_mcp.server import call_tool

    backend = FakeBackend([])
    writer = service(tmp_path, FakeReader({}), backend)

    def denied(record):
        raise PermissionError("synthetic denied operation store")

    monkeypatch.setattr(writer.store, "claim", denied)
    monkeypatch.setattr("datalens_dev_mcp.server.default_mutation_service", lambda: writer)
    result = call_tool("dl_object_create", {"drafts": [{"object_type": "editor_chart", "client_ref": "synthetic", "name": "Synthetic",
                                                       "snapshot": {"data": {}}}],
                                             "destination": {"workbook_id": "synthetic"}})["structuredContent"]
    assert result["dispatch_state"] == "not_dispatched"
    assert result["effect_outcome"] == "not_applied"
    assert result.get("stage") == "receipt_admission", result
    assert backend.calls == []


def test_completed_operation_is_returned_without_duplicate_create(tmp_path: Path) -> None:
    reader = FakeReader(
        {("wizard_chart", "chart-1", "saved"): [rb("wizard_chart", "chart-1", "r1", {"id": "chart-1", "data": {}})]}
    )
    backend = FakeBackend([{"object_id": "chart-1"}])
    writer = service(tmp_path, reader, backend)
    args = (
        [{"client_ref": "c1", "object_type": "wizard_chart", "name": "Synthetic", "snapshot": {"data": {}}}],
        {"workbook_id": "wb-1"},
    )
    first = writer.create_objects(*args, operation_id="same-op")
    second = writer.create_objects(*args, operation_id="same-op")
    assert first == second
    assert len(backend.calls) == 1


def test_title_only_patch_uses_one_object_read_and_preserves_unknown_fields(tmp_path: Path) -> None:
    reader = FakeReader(
        {
            ("dashboard", "dash-1", "saved"): [
                rb(
                    "dashboard",
                    "dash-1",
                    "r1",
                    {"id": "dash-1", "name": "Old", "data": {"tabs": [{"id": "manual"}]}, "unknown": {"keep": True}},
                ),
                rb(
                    "dashboard",
                    "dash-1",
                    "r2",
                    {"id": "dash-1", "name": "New", "data": {"tabs": [{"id": "manual"}]}, "unknown": {"keep": True}},
                ),
            ]
        }
    )
    backend = FakeBackend([{"object_id": "dash-1"}])
    result = service(tmp_path, reader, backend).update_objects(
        [{"object_type": "dashboard", "object_id": "dash-1", "expected_revision": "r1", "patch": {"name": "New"}}],
        operation_id="op-title",
    )
    assert result["status"] == "completed"
    snapshot = backend.calls[0][1]["snapshot"]
    assert snapshot["name"] == "New"
    assert snapshot["data"]["tabs"][0]["id"] == "manual"
    assert snapshot["unknown"] == {"keep": True}
    assert reader.calls == [("dashboard", "dash-1", "saved"), ("dashboard", "dash-1", "saved")]


def test_title_only_patch_accepts_provider_entry_key_without_revision_change(tmp_path: Path) -> None:
    reader = FakeReader(
        {
            ("dashboard", "dash-1", "saved"): [
                rb(
                    "dashboard",
                    "dash-1",
                    "r1",
                    {"entry": {"key": "folder/Old", "data": {"tabs": [{"id": "manual"}]}}},
                ),
                rb(
                    "dashboard",
                    "dash-1",
                    "r1",
                    {"entry": {"key": "folder/New", "data": {"tabs": [{"id": "manual"}]}}},
                ),
            ]
        }
    )
    backend = FakeBackend([{"object_id": "dash-1"}])

    result = service(tmp_path, reader, backend).update_objects(
        [{"object_type": "dashboard", "object_id": "dash-1", "expected_revision": "r1", "patch": {"name": "New"}}],
        operation_id="op-provider-key-title",
    )

    assert result["status"] == "completed"
    assert result["results"][0]["code"] == "readback_verified"
    assert result["results"][0]["observed_revision"] == "r1"


def test_update_accepts_fresh_readback_when_sdk_returns_prewrite_revision(tmp_path: Path) -> None:
    reader = FakeReader(
        {
            ("dataset", "dataset-1", "saved"): [
                rb("dataset", "dataset-1", "r1", {"id": "dataset-1", "revId": "r1", "name": "Old"}),
                rb("dataset", "dataset-1", "r2", {"id": "dataset-1", "revId": "r2", "name": "New"}),
            ]
        }
    )
    for value in reader.replies[("dataset", "dataset-1", "saved")]:
        value["identity"]["branch"] = "saved"
    backend = FakeBackend([{"object_id": "dataset-1", "object": {"revId": "r1"}}])

    result = service(tmp_path, reader, backend).update_objects(
        [
            {
                "object_type": "dataset",
                "object_id": "dataset-1",
                "expected_revision": "r1",
                "patch": {"name": "New"},
            }
        ],
        operation_id="op-stale-sdk-revision",
    )

    assert result["status"] == "completed"
    assert result["results"][0]["observed_revision"] == "r2"
    assert result["results"][0]["returned_revision"] is None
    assert result["results"][0]["response_revision"] == "r1"
    assert result["results"][0]["response_revision_role"] == "precondition"


def test_revision_drift_blocks_write(tmp_path: Path) -> None:
    reader = FakeReader(
        {("dashboard", "dash-1", "saved"): [rb("dashboard", "dash-1", "r2", {"id": "dash-1", "name": "Manual"})]}
    )
    backend = FakeBackend([])
    result = service(tmp_path, reader, backend).update_objects(
        [{"object_type": "dashboard", "object_id": "dash-1", "expected_revision": "r1", "patch": {"name": "New"}}],
        operation_id="op-drift",
    )
    assert result["status"] == "blocked"
    assert result["results"][0]["code"] == "revision_changed"
    assert "Read the exact current full target" in result["next_action"]
    assert "active or interrupted" not in result["next_action"]
    assert backend.calls == []


def test_partial_batch_resumes_without_repeating_first_effect(tmp_path: Path) -> None:
    reader = FakeReader(
        {
            ("editor_chart", "one", "saved"): [rb("editor_chart", "one", "r1", {"id": "one", "name": "One"})],
            ("editor_chart", "two", "saved"): [rb("editor_chart", "two", "r1", {"id": "two", "name": "Two"})],
        }
    )
    backend = FakeBackend(
        [
            {"object_id": "one"},
            DataLensApiError("synthetic rejected", http_status=400, response_received=True),
            {"object_id": "two"},
        ]
    )
    writer = service(tmp_path, reader, backend)
    drafts = [
        {"client_ref": "one", "object_type": "editor_chart", "name": "One", "snapshot": {}},
        {"client_ref": "two", "object_type": "editor_chart", "name": "Two", "snapshot": {}},
    ]
    first = writer.create_objects(drafts, {"workbook_id": "wb-1"}, operation_id="op-batch")
    second = writer.create_objects(drafts, {"workbook_id": "wb-1"}, operation_id="op-batch")
    assert first["status"] == "partial"
    assert "do not repeat the entire batch" in first["next_action"]
    assert second["status"] == "completed"
    assert "next_action" not in second
    assert [payload["draft"]["client_ref"] for effect, payload in backend.calls if effect == "create"] == [
        "one",
        "two",
        "two",
    ]


def test_unknown_outcome_is_persisted_and_reconcile_only_reads(tmp_path: Path) -> None:
    reader = FakeReader(
        {
            ("dashboard", "dash-1", "saved"): [
                rb("dashboard", "dash-1", "r1", {"id": "dash-1", "name": "Old"}),
                rb("dashboard", "dash-1", "r2", {"id": "dash-1", "name": "New"}),
            ]
        }
    )
    backend = FakeBackend([UncertainWriteError("lost response", method="updateDashboard")])
    writer = service(tmp_path, reader, backend)
    result = writer.update_objects(
        [
            {
                "object_type": "dashboard",
                "object_id": "dash-1",
                "expected_revision": "r1",
                "patch": {"name": "New"},
                "current": rb("dashboard", "dash-1", "r1", {"id": "dash-1", "name": "Old"}),
            }
        ],
        operation_id="op-uncertain",
    )
    assert result["status"] == "uncertain"
    reconciled = writer.reconcile("op-uncertain")
    assert reconciled["status"] == "completed"
    assert reconciled["write_replayed"] is False
    assert len(backend.calls) == 1


def test_publish_uses_fresh_saved_revision_then_published_readback(tmp_path: Path) -> None:
    saved = rb("dashboard", "dash-1", "r7", {"id": "dash-1", "revId": "r7", "data": {"tabs": []}})
    published = rb("dashboard", "dash-1", "r7", {"id": "dash-1", "revId": "r7", "data": {"tabs": []}})
    published["identity"]["branch"] = "published"
    reader = FakeReader({("dashboard", "dash-1", "saved"): [saved], ("dashboard", "dash-1", "published"): [published]})
    backend = FakeBackend([{"object_id": "dash-1"}])
    result = service(tmp_path, reader, backend).publish_objects(
        [{"object_type": "dashboard", "object_id": "dash-1", "expected_saved_revision": "r7"}],
        operation_id="op-publish",
    )
    assert result["status"] == "completed"
    assert backend.calls[0][1]["saved"]["identity"]["revision_id"] == "r7"
    assert reader.calls[-1] == ("dashboard", "dash-1", "published")


def test_publish_accepts_dashboard_content_nested_under_entry(tmp_path: Path) -> None:
    saved = rb(
        "dashboard",
        "dash-1",
        "r7",
        {"entry": {"entryId": "dash-1", "savedId": "r7", "data": {"tabs": [{"id": "main"}]}}},
    )
    published = rb(
        "dashboard",
        "dash-1",
        "r7",
        {"entry": {"entryId": "dash-1", "publishedId": "r7", "data": {"tabs": [{"id": "main"}]}}},
    )
    published["identity"]["branch"] = "published"
    reader = FakeReader({("dashboard", "dash-1", "saved"): [saved], ("dashboard", "dash-1", "published"): [published]})
    backend = FakeBackend([{"object_id": "dash-1"}])

    result = service(tmp_path, reader, backend).publish_objects(
        [{"object_type": "dashboard", "object_id": "dash-1", "expected_saved_revision": "r7"}],
        operation_id="op-publish-nested",
    )

    assert result["status"] == "completed"
    assert result["results"][0]["desired"] == {"entry": {"data": {"tabs": [{"id": "main"}]}}}


def test_l06_exposes_only_direct_lifecycle_tools() -> None:
    schemas = {item["name"]: item for item in list_tools()}
    assert {
        "dl_object_diff",
        "dl_object_create",
        "dl_object_update",
        "dl_object_publish",
        "dl_operation_get",
        "dl_operation_reconcile",
    } <= schemas.keys()
    assert schemas["dl_object_diff"]["annotations"]["readOnlyHint"] is True
    assert schemas["dl_object_create"]["annotations"]["idempotentHint"] is False
    assert "task" not in " ".join(schemas).lower()


def test_numeric_readback_accepts_equal_json_numbers_but_not_booleans(tmp_path):
    expected = {"data": {"layout": [{"x": 0.0, "w": 18.0}]}}
    for label, x, completed in [("number", 0, True), ("boolean", False, False), ("changed", 1, False)]:
        actual = {"id": "chart-1", "data": {"layout": [{"x": x, "w": 18}]}}
        reader = FakeReader({("editor_chart", "chart-1", "saved"): [rb("editor_chart", "chart-1", "r1", actual)]})
        backend = FakeBackend([{"object_id": "chart-1", "expected_readback": expected}])
        result = service(tmp_path / label, reader, backend).create_objects(
            [{"client_ref": "c1", "object_type": "editor_chart", "name": "Synthetic", "snapshot": expected}],
            {"workbook_id": "wb-1"}, operation_id="numeric-" + label)
        assert result["results"][0].get("write_verified", False) is completed
        assert bool(result["results"][0]["readback_diff"]) is not completed
        assert len(backend.calls) == 1
