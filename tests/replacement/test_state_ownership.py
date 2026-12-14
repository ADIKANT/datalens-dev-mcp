"""Ensure that response loss never turns a state or screenshot into a second write."""

import base64
import json

import pytest

from datalens_dev_mcp import server
from datalens_dev_mcp.api.budget import current_budget
from datalens_dev_mcp.api.errors import DataLensApiError
from datalens_dev_mcp.operation_store import OperationStore

STATE = {"params": {"filter": ["synthetic-private"]}, "active": True}
LINK = "https://storage.invalid/picture.png?signature=synthetic-private"


def _state(data=STATE):
    return {"hash": "example-hash", "entryId": "board00000001", "data": data, "createdAt": "2026-01-01"}


def _create(site, key="state-save", data=STATE):
    return site.invoke("entry_state_create", entry_id="board00000001", operation_id=key, data=data)


def _render(site, key="shot", kind="dashboard"):
    return site.invoke(
        "screenshot",
        object_id="target0000001",
        object_type=kind,
        s3=True,
        allow_upload=True,
        operation_id=key,
        query_params={"filter": "synthetic-private"},
    )


def _receipt(key):
    store = OperationStore()
    record = store.get(key)
    assert record
    assert "synthetic-private" not in json.dumps(record)
    assert LINK not in json.dumps(record)
    return record


def test_state_readback_uses_json_types_even_without_explicit_operation_id(installation):
    site = installation()
    site.routes.update(createEntryState={"hash": "example-hash"}, getEntryState=_state({"active": 1}))
    saved = site.invoke("entry_state_create", entry_id="board00000001", data={"active": True})
    assert not saved["ok"] and not saved["readback_verified"]
    assert saved["status"] == "state_mismatch"
    assert _receipt(saved["operation_id"])["status"] == "state_mismatch"


def test_state_reconciliation_after_response_loss_reads_only(installation):
    site = installation()
    site.routes.update(
        createEntryState={"hash": "example-hash"},
        getEntryState=DataLensApiError("denied", method="getEntryState", http_status=403, response_received=True),
    )
    saved = _create(site)
    assert saved["status"] == "readback_inconclusive" and saved["operation_id"] == "state-save", saved
    assert not saved["ok"] and saved["state_hash"] == "example-hash"
    assert _receipt("state-save")["effect_outcome"] == "applied"
    assert not _create(site, "new-id")["ok"]
    assert not _create(site, data={"other": 1})["ok"]
    site.routes["getEntryState"] = _state(dict(reversed(list(STATE.items()))))
    result = site.invoke("operation_reconcile", operation_id="state-save")
    assert result["ok"] and result["readback_verified"] and not result["write_replayed"], result
    assert "synthetic-private" not in str(result)
    replay = _create(site)
    assert replay["reused_receipt"] and replay["readback_verified"]
    assert [m for m, _ in site.calls] == ["createEntryState", "getEntryState", "getEntryState"]
    assert _receipt("state-save")["status"] == "completed"
    other = installation("enterprise")
    assert other.invoke("operation_reconcile", operation_id="state-save")["status"] == "scope_mismatch"
    assert not other.calls


@pytest.mark.parametrize("kind", ["state", "s3"])
def test_lost_effect_fences_exact_intent_with_any_new_local_id(installation, kind):
    site = installation()
    method = "createEntryState" if kind == "state" else "getDashScreenshot"
    site.routes[method] = TimeoutError()
    call = _create if kind == "state" else _render
    saved = call(site, "uncertain")
    assert saved["code"] == "write_outcome_unknown" and saved["operation_id"] == "uncertain", saved
    assert _receipt("uncertain")["status"] == "uncertain"
    assert call(site, "uncertain")["reused_receipt"]
    assert not call(site, "replacement")["ok"]
    assert not site.invoke("operation_reconcile", operation_id="uncertain")["ok"]
    assert [m for m, _ in site.calls] == [method]


@pytest.mark.parametrize(("kind", "method"), [("chart", "getChartScreenshot"), ("dashboard", "getDashScreenshot")])
def test_url_is_returned_once_in_structured_output_and_never_retained(installation, kind, method):
    site = installation()
    site.routes[method] = {"data": LINK}
    first = _render(site, kind=kind)
    assert first["ok"] and first["temporary_url"] == LINK and first["operation_id"] == "shot", first
    receipt = _receipt("shot")
    assert not receipt["readback_verified"]
    assert not first["visual_verified"] and not first["interactive_verified"]
    for result in [
        _render(site, kind=kind),
        site.invoke("operation_get", operation_id="shot"),
        site.invoke("operation_reconcile", operation_id="shot"),
    ]:
        assert result["ok"] and "synthetic-private" not in str(result)
    assert [m for m, _ in site.calls] == [method]


@pytest.mark.parametrize(
    "url",
    [
        "http://storage.invalid/img",
        "https://:secret@storage.invalid/img",
        "https://@storage.invalid/img",
        "https://storage.invalid:bad/img",
        "https://storage.invalid/img\nother",
    ],
)
def test_invalid_s3_link_does_not_invite_replay(installation, url):
    site = installation()
    site.routes["getDashScreenshot"] = {"data": url}
    result = _render(site)
    assert result["code"] == "write_outcome_unknown", result
    assert not _render(site, "second")["ok"]
    assert len(site.calls) == 1 and "secret" not in str(_receipt("shot"))


def test_application_error_keeps_no_raw_provider_message(installation):
    site = installation()
    site.routes["getDashScreenshot"] = {"status": 500, "code": "failed", "message": LINK}
    result = _render(site)
    assert result["provider_code"] == "failed" and not result["ok"] and "signature" not in str(result)
    assert _receipt("shot")["status"] == "uncertain"
    assert not _render(site, "another")["ok"] and len(site.calls) == 1


def test_screenshot_budget_depends_on_delivery_mode(installation):
    site = installation()
    modes = []

    def render(body):
        budget = current_budget.get()
        modes.append(budget and budget.readonly)
        value = base64.b64encode(b"\x89PNG\r\n\x1a\nsynthetic").decode()
        return {"data": LINK if body["s3"] else value}

    site.routes["getDashScreenshot"] = render
    result = site.invoke("screenshot", object_type="dashboard", object_id="target0000001")
    assert result["ok"] and "operation_id" not in result
    assert _render(site)["ok"]
    assert modes == [True, False]


def test_preview_link_and_selector_values_not_duplicated_into_text(installation):
    site = installation()
    site.routes.update(
        getHtmlPagePreviewUrl={"url": LINK}, getEntryState=_state(), createEntryState={"hash": "example-hash"}
    )
    for name, args in [
        ("html_page_preview", {"entry_id": "page"}),
        ("entry_state_create", {"entry_id": "board00000001", "data": STATE}),
        ("entry_state_get", {"entry_id": "board00000001", "state_hash": "example-hash"}),
    ]:
        result = server.call_tool("dl_" + name, args)
        assert "synthetic-private" in str(result["structuredContent"])
        assert "synthetic-private" not in str(result["content"])


@pytest.mark.parametrize(
    "url",
    [
        "https://example.invalid:broken/private",
        "https://example.invalid/session\nother",
        "https://example.invalid:0/code",
    ],
)
def test_invalid_html_capability_is_not_delivered(installation, url):
    site = installation()
    site.routes["getHtmlPagePreviewUrl"] = {"url": url}
    result = site.invoke("html_page_preview", entry_id="page")
    assert not result["ok"] and url not in str(result)


def test_state_hash_is_opaque_and_not_an_identifier(installation):
    site = installation()
    key = "state:v3/example+Y=="
    site.routes.update(createEntryState={"hash": key}, getEntryState={**_state(), "hash": key})
    result = _create(site)
    assert result["ok"] and result["state_hash"] == key


@pytest.mark.parametrize(
    "data",
    [
        {"params": {"target": [LINK]}},
        {"params": {"accessToken": ["synthetic-private"]}},
    ],
)
def test_credentials_are_not_saved_as_state_or_uploaded_to_s3(installation, data):
    site = installation()
    site.routes.update(
        createEntryState={"hash": "example-hash"}, getEntryState=_state(data), getDashScreenshot={"data": LINK}
    )
    created = _create(site, data=data)
    assert created["code"] == "safety_precondition_failed" and not site.calls
    shot = site.invoke(
        "screenshot",
        object_type="dashboard",
        object_id="board00000001",
        s3=True,
        allow_upload=True,
        query_params={"redirect": LINK},
    )
    assert shot["code"] == "safety_precondition_failed" and not site.calls
    read = site.invoke("entry_state_get", entry_id="board00000001", state_hash="example-hash")
    assert read["code"] == "sensitive_result"
    assert len(site.calls) == 1 and "synthetic-private" not in str((created, shot, read))


@pytest.mark.parametrize(("method", "field"), [
    ("getDashScreenshot", "dashId"), ("getChartScreenshot", "chartId"),
    ("createEntryState", "entryId"), ("getEntryState", "entryId"),
])
def test_cloud_screenshot_and_state_ids_obey_the_selected_contract(method, field):
    from datalens_dev_mcp.api.errors import InputContractError
    from datalens_dev_mcp.api.schemas import OperationRegistry, example

    registry = OperationRegistry.load()
    schema = registry.get(method)["request_schema"]
    request = example(schema, registry.schemas)
    registry.validate(method, {**request, field: "sample123abcd"})
    for invalid in ["short", "SAMPLE123abcd", "sample123abcde", "sample123abcd\n", "sample123-abc"]:
        with pytest.raises(InputContractError):
            registry.validate(method, {**request, field: invalid})
