"""A detail table can consist of a single aggregate row, with no grouping key."""
import json
from copy import deepcopy
from pathlib import Path

import pytest
from test_native_wizard import draft, visual
from test_public_provider_objects import _dataset
from test_public_provider_writes import _assert_success, _stub

from datalens_dev_mcp.api.sdk_adapter import prepare_wizard_wire
from datalens_dev_mcp.authoring.artifacts import artifact_reference, resolve_artifact, write_private_json
from datalens_dev_mcp.authoring.validation import validate_drafts


def _table():
    fields = [{"guid": f"measure-{i}", "title": f"Amount {i}", "formula": f"[Count] + {i}",
               "type": "MEASURE", "data_type": "integer"} for i in range(12)]
    obj = draft("flat_table", dataset_id="dataset", local_fields=fields,
                roles={"columns": [f["guid"] for f in fields]},
                table={"pagination": True, "page_size": 50, "freeze_columns": 0})
    obj["dataset_fields"] = _dataset()["dataset"]["result_schema"]
    return obj


def _visual(site, obj):
    body = prepare_wizard_wire(obj, {"workbook_id": "book"}, installation="enterprise", registry=site.registry)
    return json.loads(body)["data"]["visualization"]


def _advice(site, obj):
    result = validate_drafts([obj], installation="enterprise", registry=site.registry)
    assert result["ok"], result
    return {w["code"]: w for w in result["items"][0]["warnings"]}


def test_single_row_preview_and_save_match_without_a_second_total(enterprise_26_10, tmp_path, monkeypatch):
    site = enterprise_26_10
    obj = _table()
    obj["wizard"]["column_styles"] = {"measure-0": {"bars": {"color": "#123456"}}}
    original = deepcopy(obj)
    location = {"workbook_id": "book"}
    path = tmp_path / "draft.json"
    write_private_json(path, obj)
    ref = artifact_reference(str(path))
    preview = site.invoke("editor_validate", drafts=[ref], destination=location, output_dir=str(tmp_path / "wire"))
    assert preview["ok"] and not site.calls, preview
    body = json.loads(Path(preview["items"][0]["prepared_request"]["artifact_path"]).read_bytes())
    view = body["data"]["visualization"]
    settings = view["chartSettings"]
    assert settings["totals"] == "off"
    assert (settings["pagination"], settings["limit"], settings["pinnedColumns"]) == ("on", 50, 0)
    assert [f["guid"] for f in view["columns"]["items"]] == obj["wizard"]["roles"]["columns"]
    assert len(body["data"]["sources"]["updates"]) == 12
    state = _stub(site, "WizardChart", True, monkeypatch)
    entry = state["entry"]
    entry["type"] = "table_wizard_node"
    saved = site.invoke("object_create", drafts=[ref], destination=location, delivery_mode="save", operation_id="summary")
    _assert_success(site, saved, "createWizardChart")
    assert dict(site.calls)["createWizardChart"] == body
    assert saved["results"][0]["write_verified"]

    def publish(payload):
        assert payload["mode"] == "publish" and payload["revId"] == entry["savedId"]
        entry["publishedId"] = entry["savedId"]
        return state

    site.routes["updateWizardChart"] = publish
    target = {"object_type": "wizard_chart", "object_id": entry["entryId"]}
    published = site.invoke("object_publish", targets=[dict(target, expected_saved_revision=entry["savedId"])],
                            operation_id="publish")
    _assert_success(site, published, "updateWizardChart")
    reopened = site.invoke("object_get", **target, branch="published")
    observed = reopened["object"]
    assert observed["revId"] == observed["publishedId"] == observed["savedId"]
    assert observed["data"]["visualization"] == view
    assert resolve_artifact(ref) == original


def test_explicit_total_is_preserved_and_only_the_extra_total_is_flagged(enterprise_26_10):
    site = enterprise_26_10
    obj = _table()
    spec = obj["wizard"]
    automatic = _visual(site, obj)
    assert automatic["chartSettings"]["totals"] == "off"
    assert not _advice(site, obj)
    spec["table"]["totals"] = False
    assert _visual(site, obj) == automatic and not _advice(site, obj)
    spec["table"]["totals"] = True
    explicit = _visual(site, obj)
    assert explicit["chartSettings"].pop("totals") == "on"
    automatic["chartSettings"].pop("totals")
    assert explicit == automatic
    warning = _advice(site, obj)["flat_table_totals_redundant"]
    assert warning["path"] == "drafts/0/wizard/table/totals"
    assert "totals=false" in warning["message"]
    obj.pop("dataset_fields")
    spec["table"]["totals"] = "false"
    invalid = validate_drafts([obj], installation="enterprise", registry=site.registry)
    assert not invalid["ok"] and "wizard/table/totals" in invalid["items"][0]["errors"][0]["message"]


def test_selected_field_roles_determine_grouping_without_inferring_numeric_measures(enterprise_26_10):
    site = enterprise_26_10
    obj = draft("flat_table", roles={"columns": ["revenue-guid", "orders-guid"]})
    assert _visual(site, obj)["chartSettings"]["totals"] == "off"
    spec = obj["wizard"]
    spec["roles"]["columns"].append("date-guid")
    assert _visual(site, obj)["chartSettings"]["totals"] == "on"
    assert not _advice(site, obj)
    spec["roles"]["columns"].remove("date-guid")
    spec["sort"] = [{"field_guid": "date-guid", "direction": "asc"}]
    assert _visual(site, obj)["chartSettings"]["totals"] == "on"
    del spec["sort"]
    for field in obj["dataset_fields"]:
        if field["guid"] == "orders-guid":
            del field["type"]
    assert _visual(site, obj)["chartSettings"]["totals"] == "on"
    assert "flat_table_totals_unverified" in _advice(site, obj)
    obj.pop("dataset_fields")
    assert "flat_table_totals_unverified" in _advice(site, obj)
    spec["table"] = {"totals": False}
    assert not _advice(site, obj)


@pytest.mark.parametrize("local,pagination", [(False, True), (True, False)])
def test_total_with_a_measure_filter_requires_a_separate_result_check(enterprise_26_10, local, pagination):
    site = enterprise_26_10
    guid = "seen" if local else "orders-guid"
    obj = draft("flat_table", roles={"columns": ["date-guid", "revenue-guid"]},
                table={"pagination": pagination},
                filters=[{"field_guid": "date-guid", "operation": "ISNOTNULL"},
                         {"field_guid": guid, "operation": "GT", "values": ["0"]}])
    spec = obj["wizard"]
    if local:
        spec["local_fields"] = [{"guid": guid, "title": "Observed", "formula": "COUNT([Day])",
                                 "type": "MEASURE", "data_type": "integer"}]
        spec["table"]["totals"] = True
    original = deepcopy(obj)
    warning = _advice(site, obj)["flat_table_totals_measure_filter"]
    assert warning["path"] == "drafts/0/wizard/filters/1/field_guid"
    assert "dl_chart_data" in warning["message"]
    data = json.loads(prepare_wizard_wire(obj, {"workbook_id": "book"}, installation="enterprise",
                                          registry=site.registry))["data"]
    assert data["visualization"]["chartSettings"]["totals"] == "on"
    assert [f["guid"] for f in data["sources"]["filters"]] == ["date-guid", guid]
    assert data["sources"]["filters"][1]["filter"] == {"operation": {"code": "GT"}, "value": ["0"]}
    assert obj == original and not site.calls
    spec["table"]["totals"] = False
    assert not _advice(site, obj)


@pytest.mark.parametrize("size,groups", [(10, (9, 10, 11, 20)), (50, (49, 50, 51, 100))])
def test_requested_total_needs_a_page_boundary_check_without_a_measure_filter(enterprise_26_10, size, groups):
    site = enterprise_26_10
    obj = draft("flat_table", roles={"columns": ["date-guid", "revenue-guid"]},
                table={"totals": True, "page_size": size})
    original = deepcopy(obj)
    warning = _advice(site, obj)["flat_table_totals_pagination"]
    assert warning["path"] == "drafts/0/wizard/table/totals"
    assert ", ".join(map(str, groups)) in warning["message"]
    settings = _visual(site, obj)["chartSettings"]
    assert (settings["totals"], settings["pagination"], settings["limit"]) == ("on", "on", size)
    assert obj == original and not site.calls
    obj["wizard"]["row_count"] = 1
    assert _visual(site, obj)["chartSettings"]["pagination"] == "off"
    assert not _advice(site, obj)
    obj["wizard"]["table"]["pagination"] = True
    assert "flat_table_totals_pagination" in _advice(site, obj)
    obj["wizard"]["table"]["pagination"] = False
    assert not _advice(site, obj)
    obj["wizard"]["table"].update(totals=False, pagination=True)
    assert not _advice(site, obj)


def test_null_filter_on_a_calculated_breakdown_keeps_unassigned_rows_a_business_decision(enterprise_26_10):
    site = enterprise_26_10
    obj = draft("flat_table", roles={"columns": ["bucket", "revenue-guid", "orders-guid"]},
                local_fields=[{"guid": "bucket", "title": "Group", "type": "DIMENSION", "data_type": "string",
                               "formula": "STR([Day])"}],
                filters=[{"field_guid": "bucket", "operation": "ISNOTNULL"}])
    original = deepcopy(obj)
    warning = _advice(site, obj)["flat_table_calculated_null_filter"]
    assert warning["path"] == "drafts/0/wizard/filters/0/field_guid"
    assert obj == original and not site.calls
    obj["wizard"]["filters"][0]["field_guid"] = "date-guid"
    assert not _advice(site, obj)
    obj["wizard"]["filters"] = [{"field_guid": "bucket", "operation": "EQ", "values": ["A"]}]
    assert not _advice(site, obj)


def test_native_table_recipe_defers_family_default_until_binding(enterprise_26_10, tmp_path):
    site = enterprise_26_10
    bindings = {"dataset_id": "dataset", "object_name": "Orders", "columns": [{"field_guid": "field"}]}
    for position, expected in ((None, "off"), ("bottom", "on"), ("none", "off")):
        options = {"presentation": {"table": {"total_position": position}}} if position else {}
        bundle = site.invoke("compile_recipe", recipe_id="native_detail_table", bindings=bindings,
                             output_dir=str(tmp_path / str(position)), **options)
        assert bundle["ok"], bundle
        if position is None:
            assert "flat_table_totals_unverified" in {w["code"] for w in bundle["warnings"]}
        obj = resolve_artifact(bundle["draft_reference"])
        obj["dataset_fields"] = _dataset()["dataset"]["result_schema"]
        assert _visual(site, obj)["chartSettings"]["totals"] == expected
    assert not site.calls


def test_explicit_profile_position_and_local_grouping_survive(enterprise_26_10, tmp_path):
    site = enterprise_26_10
    obj = _table()
    wizard = obj["wizard"]
    wizard["project_root"] = str(tmp_path)
    profile = tmp_path / ".datalens" / "authoring.json"
    profile.parent.mkdir()
    profile.write_text(json.dumps({"families": {"native_detail_table": {"table": {"total_position": "bottom"}}}}))
    assert _visual(site, obj)["chartSettings"]["totals"] == "on"
    assert "flat_table_totals_redundant" in _advice(site, obj)
    wizard["table"]["totals"] = False
    assert _visual(site, obj)["chartSettings"]["totals"] == "off"
    del wizard["table"]["totals"]
    profile.write_text(json.dumps({"defaults": {"table": {"page_size": 20}}}))
    wizard["local_fields"].append({"guid": "group", "title": "Bucket", "type": "DIMENSION",
                                    "data_type": "integer", "formula": "1"})
    assert _visual(site, obj)["chartSettings"]["totals"] == "off"
    wizard["roles"]["columns"].append("group")
    assert _visual(site, obj)["chartSettings"]["totals"] == "on"
    assert not _advice(site, obj)


def test_compiling_before_schema_discovery_does_not_lock_in_a_total(installation, tmp_path, pytestconfig):
    from enterprise_contracts import installed_doc

    site = installation("enterprise")
    caps = site.runtime.capabilities
    assert caps.status == "unverified"
    bindings = {"dataset_id": "dataset", "object_name": "Orders", "columns": [{"field_guid": "field"}]}
    result = site.invoke("compile_recipe", recipe_id="native_detail_table", bindings=bindings,
                         output_dir=str(tmp_path / "offline"))
    assert result["ok"] and caps.status == "unverified" and not site.calls
    obj = resolve_artifact(result["draft_reference"])
    obj["dataset_fields"] = _dataset()["dataset"]["result_schema"]
    assert _visual(site, obj)["chartSettings"]["totals"] == "on"
    caps.apply(installed_doc(pytestconfig))
    site.registry = caps.registry
    assert _visual(site, obj)["chartSettings"]["totals"] == "off"
    assert not site.calls


def test_dimension_used_only_as_filter_does_not_group_rows(enterprise_26_10):
    obj = draft("flat_table", roles={"columns": ["revenue-guid"]},
                filters=[{"field_guid": "date-guid", "operation": "EQ", "values": ["2026-01-01"]}])
    wire = prepare_wizard_wire(obj, {"workbook_id": "book"}, installation="enterprise",
                               registry=enterprise_26_10.registry)
    data = json.loads(wire)["data"]
    assert data["visualization"]["chartSettings"]["totals"] == "off"
    assert data["sources"]["filters"][0]["guid"] == "date-guid"


def test_hidden_sort_and_filter_measures_do_not_become_formatted_columns(enterprise_26_10):
    site = enterprise_26_10
    obj = draft("flat_table", roles={"columns": ["revenue-guid"]},
                local_fields=[{"guid": "rank", "title": "Rank value", "type": "MEASURE",
                               "formula": "[Orders] + 1", "data_type": "integer"}],
                sort=[{"field_guid": "rank", "direction": "desc"}],
                filters=[{"field_guid": "orders-guid", "operation": "GT", "values": ["2"]}],
                formats={"revenue-guid": {"precision": 2}})
    original = deepcopy(obj)
    assert not _advice(site, obj)
    data = json.loads(prepare_wizard_wire(obj, {"workbook_id": "book"}, installation="enterprise",
                                          registry=site.registry))["data"]
    chart = data["visualization"]
    identity = {"datasetId": obj["wizard"]["dataset_id"]}
    assert chart["columns"]["items"] == [{**identity, "guid": "revenue-guid",
                                         "formatting": {"precision": 2, "showRankDelimiter": True}}]
    assert chart["sort"]["items"] == [{**identity, "guid": "rank", "direction": "DESC"}]
    assert data["sources"]["filters"] == [{**identity, "guid": "orders-guid",
                                           "filter": {"operation": {"code": "GT"}, "value": ["2"]}}]
    assert chart["chartSettings"]["totals"] == "off"
    assert obj == original and not site.calls
    # The same filter can also supply a visible color. Only the color slot owns formatting.
    obj["wizard"]["roles"]["colors"] = ["orders-guid"]
    obj["wizard"]["formats"]["orders-guid"] = {"precision": 1}
    colored = _visual(site, obj)
    assert colored["colors"]["items"] == [{**identity, "guid": "orders-guid",
                                          "formatting": {"precision": 1, "showRankDelimiter": True}}]
    assert colored["chartSettings"]["totals"] == "off"
    obj["wizard"]["filters"][0]["field_guid"] = "missing"
    invalid = site.invoke("editor_validate", drafts=[obj])
    assert not invalid["ok"] and "absent from Dataset readback" in invalid["items"][0]["errors"][0]["message"]
    assert not site.calls


@pytest.mark.parametrize("option,setting", [("formats", {"precision": 0}), ("column_titles", "Count")])
def test_reject_hidden_measure_decorations_without_aborting_other_drafts(enterprise_26_10, option, setting):
    site = enterprise_26_10
    obj = draft("flat_table", roles={"columns": ["revenue-guid"]},
                sort=[{"field_guid": "orders-guid", "direction": "desc"}])
    obj["wizard"][option] = {"orders-guid": setting}
    obj["client_ref"] = "bound"
    unbound = deepcopy(obj)
    unbound.pop("dataset_fields")
    unbound["client_ref"] = "unbound"
    for candidate in (obj, unbound):
        result = site.invoke("editor_validate", drafts=[candidate, _table()])
        assert not result["ok"]
        failed, passed = result["items"]
        assert failed["errors"][0]["code"] == "wizard_compilation_invalid"
        assert "wizard/" + option in failed["errors"][0]["message"]
        assert not passed["errors"]
    assert not site.calls


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_unverified_and_cloud_table_defaults_stay_unchanged(edition):
    settings = visual("flat_table", edition, roles={"columns": ["revenue-guid"]})["chartSettings"]
    assert settings["totals"] == "on"


def test_verified_different_enterprise_contract_keeps_its_original_default(installation, tmp_path):
    from test_enterprise_26_10 import _active_site
    from test_enterprise_swagger import enterprise_spec

    site = _active_site(installation, tmp_path, enterprise_spec("createWizardChart"))
    obj = _table()
    assert _visual(site, obj)["chartSettings"]["totals"] == "on"
    assert not _advice(site, obj)
