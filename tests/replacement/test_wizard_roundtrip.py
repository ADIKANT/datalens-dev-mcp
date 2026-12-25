"""Wizard v3 previews, save requests and verified reads must agree without hiding drift."""
import json
from copy import deepcopy

import pytest
from test_public_provider_objects import _dataset
from test_public_provider_writes import _assert_success, _stub
from test_window_date_parameters import example
from test_wizard_variants import CATEGORY, DAY, POINT, VALUE, VOLUME, _example
from test_wizard_variants import site as site  # noqa: PLC0414 - share both v3 fixtures.

from datalens_dev_mcp.api.sdk_adapter import prepare_wizard_wire

BOOK = {"workbook_id": "book"}
PINS = {"type": "geopoint", "geopoint": POINT, "size": VALUE, "tooltips": [CATEGORY]}
HEAT = {"type": "heatmap", "geopoint": POINT, "name": "Heat"}
EXTRA = {"guid": "extra-param", "title": "Extra", "calc_mode": "parameter", "type": "DIMENSION",
         "cast": "date", "data_type": "date", "default_value": "2025-01-01", "valid": True}


def _wire(site, draft):
    return prepare_wizard_wire(draft, BOOK, installation=site.config.installation, registry=site.registry)


def _data(site, draft):
    return json.loads(_wire(site, draft))["data"]


def _map(*layers, **settings):
    return _example("geolayer", {}, layers=list(layers), **settings)


def _ids(view):
    return [item["layerSettings"]["id"] for item in view["layers"]]


def test_layer_units_follow_bound_measures_without_decorating_other_fields(site):
    chart = _map({**PINS, "labels": [VOLUME], "tooltips": [VOLUME]})
    original, = _data(site, chart)["visualization"]["layers"]
    assert "formatting" not in original["size"]["items"][0]
    chart["wizard"]["formats"] = {VALUE: {"postfix": " km"}, VOLUME: {"postfix": " min"}}
    layer, = _data(site, chart)["visualization"]["layers"]
    assert layer["points"] == original["points"] and layer["layerSettings"] == original["layerSettings"]
    for slot, suffix in (("size", " km"), ("labels", " min"), ("tooltip", " min")):
        field, = layer[slot]["items"]
        assert field["formatting"]["postfix"] == suffix
        if slot == "labels":
            assert field["formatting"]["labelMode"] == "absolute"
    bad = [_map(PINS, formats={key: {"postfix": " km"}}) for key in (VOLUME, POINT, "unknown")]
    result = site.invoke("editor_validate", drafts=[dict(d, client_ref=f"map-{i}")
                                                   for i, d in enumerate([*bad, chart])])
    assert all("wizard/formats" in str(i["errors"]) for i in result["items"][:-1])
    assert result["items"][-1]["status"] == "valid" and not site.calls, result["items"][-1]["errors"]


def test_copying_sources_does_not_pin_an_older_palette(site):
    pins = {VALUE: "#017D72", VOLUME: "#B74739"}
    chart = _example("area", {"x": [DAY], "y": [VALUE, VOLUME]}, measure_colors=pins)
    original = _data(site, chart)
    chart["wizard"]["expected_sources"] = original["sources"]
    unpinned = deepcopy(chart)
    unpinned["client_ref"] = "unbound"
    del unpinned["wizard"]["measure_colors"]
    assert _data(site, unpinned)["visualization"]["colors"] != original["visualization"]["colors"]
    result = site.invoke("editor_validate", drafts=[unpinned, chart])
    assert result["ok"] and not site.calls, [i["errors"] for i in result["items"]]
    assert [any(w["code"] == "copy_palette_unverified" for w in item["warnings"])
            for item in result["items"]] == [True, False]
    assert _data(site, chart) == original


def test_one_layer_and_repeated_layers_are_stable(site):
    for chart in (_map(PINS), _map(HEAT), _map(PINS, PINS),
                  _example("combined_chart", {"x": [DAY]},
                           layers=[{"type": "column", "y": VALUE}, {"type": "line", "y2": VOLUME}])):
        original = deepcopy(chart)
        wire = _wire(site, chart)
        assert wire == _wire(site, deepcopy(chart))
        view = json.loads(wire)["data"]["visualization"]
        ids = _ids(view)
        assert len(set(ids)) == len(ids) and all(ids)
        assert view["selectedLayerId"] == ids[-1] and chart == original
    assert not site.calls


def test_layer_order_selection_and_explicit_ids_are_independent(enterprise_26_10):
    site = enterprise_26_10
    pins = dict(PINS, name="Pins")
    original = _data(site, _map(pins, HEAT))["visualization"]
    left, right = _ids(original)
    reordered = _data(site, _map(HEAT, dict(reversed(list(pins.items())))))["visualization"]
    assert reordered["layers"] == list(reversed(original["layers"]))
    assert reordered["selectedLayerId"] == left
    selected = _data(site, _map(pins, HEAT, selected_layer_id=left))["visualization"]
    assert selected == {**original, "selectedLayerId": left}
    pinned = _map(dict(PINS, id="points"), dict(HEAT, id=right), selected_layer_id="points")
    view = _data(site, pinned)["visualization"]
    assert _ids(view) == ["points", right] and view["selectedLayerId"] == "points"
    pinned["wizard"]["layers"][0].update(name="Renamed")
    assert _ids(_data(site, pinned)["visualization"]) == ["points", right]


def test_invalid_layer_identity_is_local_to_the_draft(enterprise_26_10):
    site = enterprise_26_10
    auto = _ids(_data(site, _map(PINS))["visualization"])[0]
    bad = [_map(dict(PINS, id=value)) for value in ("", " x", None, 17, "a\nb")]
    bad.extend([_map(dict(PINS, id="p"), dict(HEAT, id="p")), _map(PINS, dict(HEAT, id=auto)),
                _map(PINS, selected_layer_id="missing"), _map(PINS, selected_layer_id=[]),
                _example("line", {"x": [DAY], "y": [VALUE]}, selected_layer_id="x")])
    for idx, obj in enumerate(bad):
        obj["client_ref"] = f"bad-{idx}"
        if idx % 2:
            obj.pop("dataset_fields")
    result = site.invoke("editor_validate", drafts=[*bad, _map(PINS)])
    assert not site.calls and result["items"][-1]["status"] == "valid", result
    for item in result["items"][:-1]:
        assert item["status"] == "invalid" and item["errors"][0]["code"] == "wizard_layer_identity_invalid", item


def _old_chart(site):
    chart = example()
    original = _data(site, chart)
    chart["dataset_fields"].append(deepcopy(EXTRA))
    return chart, original


def test_expanded_schema_remains_complete_and_binding_preservation_is_opt_in(site):
    chart, original = _old_chart(site)
    latest = _data(site, chart)
    assert [a["field"]["guid"] for a in latest["sources"]["updates"]] == ["start", "end", "extra-param", "previous"]
    chart["wizard"]["expected_sources"] = deepcopy(original["sources"])
    before = deepcopy(chart)
    assert _data(site, chart) == original
    assert before == chart
    chart["wizard"].pop("expected_sources")
    assert _data(site, chart) == latest and not site.calls


def test_omitted_and_empty_updates_are_distinct(enterprise_26_10):
    site = enterprise_26_10
    chart = _map(HEAT)
    chart["dataset_fields"].append(deepcopy(EXTRA))
    for expected in ({"datasetsIds": ["synthetic-dataset"]}, {"datasetsIds": ["synthetic-dataset"], "updates": []}):
        chart["wizard"]["expected_sources"] = expected
        assert _data(site, chart)["sources"] == expected


def test_mismatched_bindings_report_the_exact_path_without_values(enterprise_26_10):
    site = enterprise_26_10
    chart, original = _old_chart(site)
    expectation = deepcopy(original["sources"])
    chart["wizard"]["expected_sources"] = expectation
    expectation["updates"][1]["field"]["default_value"] = "private-sentinel"
    result = site.invoke("editor_validate", drafts=[chart, _map(PINS)])
    invalid, valid = result["items"]
    error, = invalid["errors"]
    assert valid["status"] == "valid" and invalid["status"] == "invalid" and not site.calls
    assert error["code"] == "wizard_sources_mismatch", error
    assert error["path"] == "wizard/expected_sources/updates/1/field/default_value"
    assert "/data/sources/updates/1/field/default_value" in error["message"] and "private-sentinel" not in str(error)


def test_reference_order_local_formulas_and_dataset_identity_cannot_be_overridden(enterprise_26_10):
    site = enterprise_26_10
    chart, old = _old_chart(site)
    expected = old["sources"]
    first, second, local = expected["updates"]
    for changes in ({"datasetsIds": ["other"]}, {"updates": [first, second]}, {"updates": [second, first, local]},
                    {"updates": [first, first, second, local]}, {"updates": [first, second, dict(local, action="update_field")]},
                    {"updates": [first, second, dict(local, field=dict(local["field"], formula="0"))]},
                    {"updates": [second, local]}, {"updates": None}, {"other": 1}):
        chart["wizard"]["expected_sources"] = {**expected, **changes}
        with pytest.raises(ValueError, match="expected_sources"):
            _wire(site, chart)
    assert not site.calls


def _provider_map(site, monkeypatch, *, with_binding=False):
    state = _stub(site, "WizardChart", True, monkeypatch)
    state["entry"].update(type="ymap_wizard_node", publishedId="next")
    fields = _dataset()["dataset"]["result_schema"]
    fields.append({"guid": POINT, "title": "Site", "calc_mode": "direct", "type": "DIMENSION",
                   "cast": "geopoint", "data_type": "geopoint", "source": "coordinates", "valid": True})
    if with_binding:
        fields.append(dict(EXTRA, guid="existing", title="Existing"))
    chart = _map({"type": "geopoint", "geopoint": POINT, "size": "field"}, dict(HEAT, id="heat"),
                 dataset_id="dataset", selected_layer_id="heat")
    chart["dataset_fields"] = fields
    chart["wizard"]["expected_sources"] = _data(site, chart)["sources"]
    fields.append(deepcopy(EXTRA))
    site.routes["getDataset"]["dataset"]["result_schema"] = deepcopy(fields)
    return chart, state


def _save(site, chart):
    return site.invoke("object_create", operation_id="copy", destination=BOOK, drafts=[chart], delivery_mode="save")


def test_actual_request_matches_preview_and_published_readback(site, monkeypatch):
    chart, state = _provider_map(site, monkeypatch, with_binding=True)
    entry = state["entry"]
    entry["publishedId"] = "prior"
    request = json.loads(_wire(site, chart))
    original = deepcopy(chart)
    # The real entry point must fetch the complete provider schema, even without draft metadata.
    chart.pop("dataset_fields")
    result = _save(site, chart)
    _assert_success(site, result, "createWizardChart")
    assert request == dict(site.calls)["createWizardChart"]
    assert result["results"][0]["write_verified"]
    assert entry["data"] == request["data"]
    assert entry["data"]["sources"] == original["wizard"]["expected_sources"]
    assert site.routes["getDataset"]["dataset"]["result_schema"] == original["dataset_fields"]
    target = {"object_type": "wizard_chart", "object_id": entry["entryId"]}
    patch = {"data": _data(site, original)}
    diff = site.invoke("object_diff", **target, patch=patch)
    assert diff["ok"] and not diff["changes"], diff
    again = site.invoke("object_update", changes=[dict(target, patch=patch, expected_revision="next")],
                        operation_id="same")
    assert again["results"][0]["code"] == "no_change" and "updateWizardChart" not in dict(site.calls)

    def publish(payload):
        assert payload["mode"] == "publish" and payload["revId"] == entry["savedId"] == "next"
        entry["publishedId"] = entry["savedId"]
        return state

    site.routes["updateWizardChart"] = publish
    result = site.invoke("object_publish", targets=[dict(target, expected_saved_revision="next")], operation_id="publish")
    _assert_success(site, result, "updateWizardChart")
    reopened = site.invoke("object_get", **target, branch="published")
    assert reopened["object"]["revId"] == reopened["object"]["publishedId"] == "next"
    assert reopened["object"]["data"] == request["data"]


def test_fresh_parameter_drift_blocks_dispatch(enterprise_26_10, monkeypatch):
    site = enterprise_26_10
    chart, _ = _provider_map(site, monkeypatch, with_binding=True)
    site.routes["getDataset"]["dataset"]["result_schema"][-2]["default_value"] = "2025-02-01"
    result = _save(site, chart)
    assert not result["ok"] and "getDataset" in dict(site.calls) and "createWizardChart" not in dict(site.calls), result
    assert "/data/sources/updates/0/field/default_value" in str(result["results"][0])


@pytest.mark.parametrize("change", ["id", "order", "selection", "extra_binding", "extra_filter", "revision"])
def test_readback_rejects_changed_identity_and_new_bindings_without_replay(enterprise_26_10, monkeypatch, change):
    site = enterprise_26_10
    chart, state = _provider_map(site, monkeypatch)
    entry = state["entry"]
    read = site.routes["getWizardChart"]

    def drift(_request):
        out = deepcopy(read)
        row = out["entry"]
        view = row["data"]["visualization"]
        if change == "id":
            view["layers"][-1]["layerSettings"]["id"] = view["selectedLayerId"] = "renamed"
        elif change == "order":
            view["layers"].reverse()
        elif change == "selection":
            view["selectedLayerId"] = _ids(view)[0]
        elif change == "extra_binding":
            row["data"]["sources"]["updates"] = [
                {"action": "update_field", "field": dict(EXTRA, datasetId="dataset")}
            ]
        elif change == "extra_filter":
            row["data"]["sources"]["filters"] = [
                {"guid": "field", "datasetId": "dataset", "filter": {"operation": {"code": "ISNULL"}}}
            ]
        else:
            row.update(revId="different", savedId="different", publishedId="different")
        return out

    site.routes["getWizardChart"] = drift
    result = _save(site, chart)
    item, = result["results"]
    assert item["status"] == "uncertain" and not item.get("write_verified"), result
    if change != "revision":
        assert item["readback_diff"]
    if change in ("extra_binding", "extra_filter"):
        section = "updates" if change == "extra_binding" else "filters"
        assert item["readback_diff"][0]["path"] == "/data/sources/" + section
    assert entry["revId"] == "next"
    site.routes["getWizardChart"] = read
    check = site.invoke("operation_reconcile", operation_id="copy")
    assert not check["write_replayed"] and [m for m, _ in site.calls].count("createWizardChart") == 1
    assert check["results"][0]["write_verified"], check


def test_filters_survive_transfer_and_referenced_parameters_cannot_be_omitted(enterprise_26_10):
    site = enterprise_26_10
    chart, _ = _old_chart(site)
    chart["wizard"]["filters"] = [{"field_guid": "day", "operation": "GTE", "values": ["2024-01-01"]}]
    current = _data(site, chart)["sources"]
    expected = deepcopy(current)
    expected["updates"].pop(2)
    chart["wizard"]["expected_sources"] = expected
    assert _data(site, chart)["sources"] == expected
    expected["filters"][0]["filter"]["value"] = ["2024-01-02"]
    with pytest.raises(ValueError, match="/data/sources/filters/0/filter/value/0"):
        _wire(site, chart)
    chart["wizard"].pop("expected_sources")
    chart["wizard"]["filters"][0]["field_guid"] = "extra-param"
    expected = _data(site, chart)["sources"]
    expected["updates"].pop(2)
    chart["wizard"]["expected_sources"] = expected
    with pytest.raises(ValueError, match="/updates/2/field/guid"):
        _wire(site, chart)


def test_omission_checks_indirect_formula_dependencies_and_ambiguous_metadata(enterprise_26_10):
    site = enterprise_26_10
    chart, original = _old_chart(site)
    chart["wizard"]["expected_sources"] = original["sources"]
    amount = chart["dataset_fields"][1]
    amount["calc_mode"] = "formula"
    for formula in ("IF([Extra] = [Day], 1, 0)", "IF([Unknown] = [Day], 1, 0)"):
        amount["formula"] = formula
        with pytest.raises(ValueError, match="/updates/2/field/guid"):
            _wire(site, chart)
    amount["formula"] = 'IF("[Extra]" = "x", 1, 0) /* [Extra] */'
    assert _data(site, chart)["sources"] == original["sources"]


def test_duplicate_nonselected_ids_stop_snapshot_batch_before_any_write(enterprise_26_10, monkeypatch):
    site = enterprise_26_10
    chart, _ = _provider_map(site, monkeypatch)
    data = _data(site, chart)
    layers = data["visualization"]["layers"]
    layers.insert(1, deepcopy(layers[0]))
    snapshot = {"type": "ymap_wizard_node", "entryId": "original", "version": 1, "data": data}
    raw = {"object_type": "wizard_chart", "name": "Copy", "client_ref": "broken", "snapshot": {"entry": snapshot}}
    result = site.invoke("object_create", drafts=[chart, raw], operation_id="mixed", destination=BOOK)
    assert not result["ok"] and "createWizardChart" not in dict(site.calls), result
    assert "/layers/1/layerSettings/id" in str(result["results"][1])


def test_native_patch_preserves_original_ids_and_rejects_dangling_selection(enterprise_26_10, monkeypatch):
    site = enterprise_26_10
    before = {"data": _data(site, _map(dict(PINS, id="a"), dict(HEAT, id="b")))}
    entry = _stub(site, "WizardChart", False, monkeypatch)["entry"]
    entry.update(type="ymap_wizard_node", data=deepcopy(before["data"]))
    target = {"object_type": "wizard_chart", "object_id": entry["entryId"]}
    for key in ("selectedLayerId", "layers"):
        after = deepcopy(before)
        view = after["data"]["visualization"]
        if key == "selectedLayerId":
            view[key] = "gone"
        else:
            view[key][0]["layerSettings"]["id"] = "b"
        result = site.invoke("object_diff", **target, patch=after)
        assert not result["ok"] and "layer" in str(result).lower(), result
        update = site.invoke("object_update", changes=[dict(target, patch=after, expected_revision="saved")],
                             operation_id=f"invalid-{key}")
        assert not update["ok"] and "updateWizardChart" not in dict(site.calls)
    after = deepcopy(before)
    after["data"]["visualization"]["selectedLayerId"] = "a"
    preview = site.invoke("object_diff", **target, patch=after)
    assert [c["path"] for c in preview["changes"]] == ["/data/visualization/selectedLayerId"]
    assert entry["data"] == before["data"]
    result = site.invoke("object_update", changes=[dict(target, patch=after, expected_revision="saved")],
                         operation_id="select")
    _assert_success(site, result, "updateWizardChart")
    assert entry["data"] == after["data"] and _ids(entry["data"]["visualization"]) == ["a", "b"]


def test_v2_does_not_silently_drop_an_exact_sources_requirement(installation):
    site = installation("yacloud", api_version="2")
    obj = _example("line", {"x": [DAY], "y": [VALUE]}, expected_sources={"datasetsIds": ["synthetic-dataset"]})
    result = site.invoke("editor_validate", drafts=[obj])
    assert not site.calls and not result["ok"], result
    error, = result["items"][0]["errors"]
    assert error["code"] == "native_feature_unavailable" and error["path"] == "wizard/expected_sources", error
    assert "createWizardChart" in error["message"] and "v3" in error["message"]
