"""V3 placement uses the contract for the edited chart or layer, including in previews."""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from test_l06_object_lifecycle import FakeBackend, FakeReader, rb, service
from test_native_wizard import visual

from datalens_dev_mcp import server
from datalens_dev_mcp.api.schemas import OperationRegistry
from datalens_dev_mcp.wizard.native import validate_native_change, wizard_features


def editor(tmp_path, monkeypatch, edition, before):
    backend = FakeBackend([ValueError("invalid patch was sent")])
    backend.config = SimpleNamespace(installation=edition, api_version="3")
    reader = FakeReader({("wizard_chart", "chart", "saved"): [rb("wizard_chart", "chart", "rev", before)]})
    writer = service(tmp_path, reader, backend)
    monkeypatch.setattr(server, "default_mutation_service", lambda: writer)
    return writer


def position(value, kind=None):
    view = {"labels": {"settings": {"labelsPosition": value}}}
    if kind:
        view["type"] = kind
    return {"data": {"visualization": view}}


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize("kind, value", [
    ("column", "auto"), ("bar", "left"), ("column", None), ("line", "inside"), ("bar100p", "outside"),
])
def test_raw_label_position_rejected_in_preview_and_write(tmp_path, monkeypatch, edition, kind, value):
    before = {"entry": {"data": {"visualization": {"type": kind}}}}
    writer = editor(tmp_path, monkeypatch, edition, before)
    patch = {"entry": position(value)}
    with pytest.raises(ValueError, match="labelsPosition"):
        server.dl_object_diff("wizard_chart", "chart", patch)
    change = {"object_type": "wizard_chart", "object_id": "chart", "patch": patch, "expected_revision": "rev"}
    item = writer.update_objects([change])["results"][0]
    assert item["dispatch_state"] == "not_dispatched" and item["effect_outcome"] == "not_applied"
    assert "labelsPosition" in item["error"] and not writer.backend.calls
    if kind in {"bar", "column"}:
        assert "inside" in item["error"] and "outside" in item["error"]


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize("kind", ["column", "bar"])
def test_native_position_follows_the_selected_schema(tmp_path, monkeypatch, edition, kind):
    registry = OperationRegistry.load(edition)
    key = "labels.settings.labelsPosition"
    result = server.call_tool("dl_capabilities", {"installation": edition, "visualization": kind})["structuredContent"]
    assert result["ok"]
    assert set(result["visualization"]["settings"][key]) == {"inside", "outside"}
    line = wizard_features("line", registry)["settings"]
    assert key not in line
    assert set(line["labels.settings.labelsSelectionRules"]) == {"first", "last", "min", "max"}
    assert "selective" in line["labels.settings.labelsDisplayMode"]
    assert "labels.settings.labelsSelectionRules" not in wizard_features("bar_100p", registry)["settings"]
    writer = editor(tmp_path, monkeypatch, edition, position("outside", kind))
    diff = server.dl_object_diff("wizard_chart", "chart", position("inside"), include_proposed=True)
    assert diff["proposed"] == position("inside", kind)
    assert writer.backend.calls == []
    # 'auto' is an SDK input. The converter omits this key from v3 wire data.
    assert "labelsPosition" not in visual(kind, edition, labels_position="auto")["labels"]["settings"]


def test_validate_position_in_changed_layer_but_preserve_unknown_sibling():
    registry = OperationRegistry.load()
    first = position("future", "column")["data"]["visualization"]
    last = position("outside", "column")["data"]["visualization"]
    layers = [{**first, "layerSettings": {"id": "first"}}, {**last, "layerSettings": {"id": "last"}}]
    before = {"data": {"visualization": {"type": "combined-chart", "layers": layers}}}
    proposed = deepcopy(before)
    settings = proposed["data"]["visualization"]["layers"][1]["labels"]["settings"]
    settings["labelsPosition"] = "auto"
    with pytest.raises(ValueError, match="labelsPosition"):
        validate_native_change(before, proposed, registry)
    settings["labelsPosition"] = "inside"
    validate_native_change(before, proposed, registry)
    assert proposed["data"]["visualization"]["layers"][0] == layers[0]


def test_diff_uses_active_edition_for_other_native_fields(tmp_path, monkeypatch):
    before = position("outside", "column")
    writer = editor(tmp_path, monkeypatch, "enterprise", before)
    patch = {"data": {"visualization": {"labels": {"settings": {"totals": "on"}}}}}
    with pytest.raises(ValueError, match="native_feature_unavailable"):
        server.dl_object_diff("wizard_chart", "chart", patch)
    assert not writer.backend.calls
    editor(tmp_path, monkeypatch, "yacloud", before)
    assert server.dl_object_diff("wizard_chart", "chart", patch)["ok"]


def test_active_registry_controls_preview_and_opaque_values_survive(tmp_path, monkeypatch):
    before = position("future-option", "column")
    writer = editor(tmp_path, monkeypatch, "yacloud", before)
    registry = OperationRegistry.load("enterprise")
    writer.backend.capabilities = SimpleNamespace(registry=registry)
    patch = {"data": {"visualization": {"labels": {"settings": {"totals": "on"}}}}}
    with pytest.raises(ValueError, match="native_feature_unavailable"):
        server.dl_object_diff("wizard_chart", "chart", patch)
    ok = server.dl_object_diff("wizard_chart", "chart", {"annotation": {"description": "Units"}}, include_proposed=True)
    assert ok["proposed"]["data"] == before["data"]
    assert writer.backend.calls == []
