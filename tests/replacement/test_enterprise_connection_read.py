"""An observed Enterprise ClickHouse reply must not change any writable contract."""
import json
from copy import deepcopy
from io import BytesIO
from urllib.error import HTTPError

import pytest
from test_access_bindings import submit
from test_dataset_parent_read import _restricted
from test_enterprise_26_10 import _capabilities, _data_doc
from test_enterprise_permissions import shared_workbook_plan
from test_period_parameters import dated_dataset, dated_validation
from test_public_provider_objects import _connection
from test_public_provider_writes import _stub
from test_typed_dashboard_graph import _dataset_validation

from datalens_dev_mcp.api.errors import DataLensApiError, InputContractError
from datalens_dev_mcp.api.schemas import OperationRegistry, example
from datalens_dev_mcp.dataset.parameters import parameters_in_result_schema

METADATA = {"db_type": "clickhouse", "connection_request_limits": None, "allow_extracts": "off"}


def untagged_clickhouse():
    # Provider JSON before SDK decoding. No type field is added to the response.
    return {**METADATA, "id": "source", "name": "Shared source", "host": "example.invalid", "port": 8443,
            "username": "reader", "password": "*****", "secure": "on", "raw_sql_level": "template",
            "collection_id": "catalog", "workbook_id": None,
            "options": {"allow_dataset_usage": True, "allow_dashsql_usage": False}}


def _validate_typed(body):
    # The installation rejects tagged add_field defaults even when they satisfy OpenAPI.
    errors = {}
    for index, op in enumerate(body["data"]["updates"]):
        field = op.get("field", {})
        if op["action"] == "add_field" and field.get("calc_mode") == "parameter":
            errors[str(index)] = {"field": {"default_value": {"value": [f"Not a valid {field['cast']}."]}}}
    if errors:
        raise HTTPError("https://example.invalid", 400, "bad request", {},
                        BytesIO(json.dumps({"data": {"updates": errors}}).encode()))
    state = _dataset_validation(body)["dataset"]
    for field in state["result_schema"]:
        if field["calc_mode"] == "parameter":
            field.update(data_type=field["cast"], valid=True, type="DIMENSION")
    for op in body["data"]["updates"]:
        if op["action"] == "update_setting" and op["setting"]["name"] == "template_enabled":
            state["template_enabled"] = op["setting"]["value"]
        if state.get("template_enabled") and (
            (op["action"] == "add_source_avatar" and not op.get("disable_fields_update"))
            or (op["action"] == "refresh_source" and op["source"].get("force_update_fields"))
        ):
            # Automatic field generation and the explicit projection claim the same column titles.
            state["component_errors"]["items"].append({
                "type": "result_schema", "errors": [{"code": "ERR.DS_API.FIELD.TITLE.CONFLICT", "level": "error"}],
            })
    choices = [{"conn_type": tag} for tag in ("mysql", "postgres", "clickhouse", "oracle", "file")]
    return {"dataset": state, "workbook_id": body["workbookId"],
            "options": {"source_listing": {"db_name_label": None},
                        "connections": {"items": [{"replacement_types": choices}]}}}


def test_enterprise_validates_the_complete_projection_before_creating(wire, monkeypatch):
    site = wire
    assert site.invoke("auth_check")["ok"]
    _stub(site, "Dataset", True, monkeypatch)
    site.routes["getConnection"] = {**untagged_clickhouse(), "id": "connection"}
    site.routes["validateDataset"] = _validate_typed
    draft = dated_dataset()
    spec = draft["dataset"]
    spec["parameters"][:0] = [
        {"name": key, "guid": key, "type": "string", "default": choice}
        for key, choice in (("units", "items"), ("locale", "ru"), ("grouping", "none"))
    ]
    spec["fields"].extend({"guid": f"f{i}", "title": f"Field {i}", "kind": "measure", "formula": f"SUM([amount]) + {i}"}
                          for i in range(22))
    original = deepcopy(draft)
    site.calls.clear()
    result = site.invoke("object_create", drafts=[draft], destination={"workbook_id": "book"}, operation_id="fields")
    assert result["ok"] and result["results"][0]["write_verified"], result
    assert [m for m, _ in site.calls] == ["getConnection", "validateDataset", "createDataset", "getDataset"]
    assert draft == original
    calls = dict(site.calls)
    request = calls["validateDataset"]
    assert request["datasetId"] == "" and request["workbookId"] == "book"
    data = request["data"]
    # A valid final state can hide failed probes if the SQL template is enabled after add_source.
    assert data["dataset"]["template_enabled"] is True and data["dataset"]["load_preview_by_default"] is False
    assert "source_features" not in data["dataset"]
    assert [op["action"] for op in data["updates"]] == ["add_source", "add_source_avatar"] + ["add_field"] * 25
    assert data["updates"][1]["disable_fields_update"] is True
    assert [a["field"]["guid"] for a in data["updates"] if a["action"] == "add_field"] == [
        f["guid"] for f in spec["fields"]]
    params = data["dataset"]["result_schema"]
    assert [(p["guid"], p["cast"], p["default_value"]) for p in params] == [
        (p["guid"], p["type"], p["default"]) for p in spec["parameters"]]
    assert [p["guid"] for p in params if p.get("template_enabled")] == ["report_date", "period"]
    assert params[-1]["value_constraint"] == spec["parameters"][-1]["value_constraint"]
    row = calls["createDataset"]
    assert row["workbook_id"] == "book" and "options" not in row["dataset"]
    assert row["dataset"]["sources"][0]["parameters"]["subsql"] == spec["source"]["parameters"]["subsql"]
    assert row["dataset"]["template_enabled"] is True
    assert {f["guid"] for f in row["dataset"]["result_schema"]} == {
        f["guid"] for f in spec["fields"] + spec["parameters"]}
    assert len(row["dataset"]["result_schema"]) == 30
    with pytest.raises(DataLensApiError):
        site.registry.validate("validateDataset", _validate_typed(request), response=True)


@pytest.mark.parametrize("change,code", [
    ("workbook", "identity_mismatch"), ("metadata", "invalid_response"), ("extra", "input_error"),
    ("missing", "input_error"), ("sql", "input_error"), ("default", "input_error"), ("unverified", "input_error"),
])
def test_validation_metadata_cannot_hide_other_drift(enterprise_26_10, monkeypatch, change, code):
    site = enterprise_26_10
    _stub(site, "Dataset", True, monkeypatch)

    def drift(body):
        reply = _validate_typed(body)
        fields = reply["dataset"]["result_schema"]
        if change == "workbook":
            reply["workbook_id"] = "other"
        if change == "metadata":
            reply["options"]["source_listing"]["db_name_label"] = 1
        if change == "extra":
            fields.append(dict(fields[-1], guid="extra"))
        if change == "missing":
            fields.pop()
        if change == "unverified":
            del fields[-1]["valid"]
        if change == "sql":
            reply["dataset"]["sources"][0]["parameters"]["subsql"] = "private-changed"
        if change == "default":
            fields[0]["default_value"] = "2024-03-01"
        return reply

    site.routes["validateDataset"] = drift
    result = site.invoke("object_create", drafts=[dated_dataset()], destination={"workbook_id": "book"},
                         operation_id="mismatch")
    item, = result["results"]
    assert not result["ok"] and "private-" not in str(result) and item["code"] == code
    assert item["effect_outcome"] == "not_applied" and item["dispatch_state"] == "not_dispatched"
    assert [m for m, _ in site.calls] == ["getConnection", "validateDataset"]


def test_template_preparation_only_removes_the_generated_field_refresh():
    added = {"action": "add_source", "source": {"id": "new"}}
    refresh = {"action": "refresh_source", "source": {"id": "new", "force_update_fields": True}}
    keep = [
        {"action": "refresh_source", "source": {"id": "new", "force_update_fields": False}},
        {"action": "refresh_source", "source": {"id": "existing", "force_update_fields": True}},
        {"action": "update_setting", "setting": {"name": "data_export_forbidden", "value": True}},
    ]
    enable = {"action": "update_setting", "setting": {"name": "template_enabled", "value": True}}
    parameter = {"action": "add_field", "field": {"calc_mode": "parameter", "template_enabled": True,
                                                   "default_value": {"type": "date", "value": "2024-02-29"}}}
    state = {"source_features": {"existing": {}}, "result_schema": []}
    original = {"data": {"dataset": state, "updates": [added, refresh, *keep, enable, parameter]}}
    before = deepcopy(original)
    prepared = parameters_in_result_schema(original)["data"]
    assert prepared["updates"] == [added, *keep] and prepared["dataset"]["source_features"] == state["source_features"]
    assert prepared["dataset"]["result_schema"][0]["default_value"] == "2024-02-29"
    prepared["updates"][0]["source"]["id"] = "different"
    assert original == before


def test_only_verified_matching_validation_moves_parameters(enterprise_26_10):
    active = enterprise_26_10.registry
    assert active.validates_parameters_in_result_schema
    unverified = OperationRegistry([active.get("validateDataset")], schemas=active.schemas)
    for registry in (unverified, _capabilities(_data_doc()).registry, OperationRegistry.load("enterprise"),
                     OperationRegistry.load("enterprise", "2"), OperationRegistry.load("yacloud")):
        assert not registry.validates_parameters_in_result_schema


def test_shared_clickhouse_typed_source_survives_validation_and_creation(wire, monkeypatch):
    site = wire
    draft = dated_dataset()
    draft["dataset"]["connection_id"] = "source"
    assert site.invoke("editor_validate", drafts=[draft])["ok"]
    plan, _, bindings = shared_workbook_plan(site)
    assert plan["ok"] and plan["permission_verified"]
    assert submit(site, plan, "shared_apply")["readback_verified"]
    assert bindings["items"][0]["isDelegated"] is False
    row = _stub(site, "Dataset", True, monkeypatch)
    row["workbook_id"] = "target"
    _restricted(site, row)
    connection = site.routes["getConnection"] = untagged_clickhouse()
    original = deepcopy(connection)

    def validate(body):
        assert body["workbookId"] == bindings["items"][0]["workbookId"] == "target"
        return {**dated_validation(body), "workbook_id": "target"}

    site.routes["validateDataset"] = validate
    site.calls.clear()
    created = site.invoke("object_create", drafts=[draft], destination={"workbook_id": "target"},
                          operation_id="shared-dates")
    assert created["ok"] and created["results"][0]["write_verified"], created
    names = [m for m, _ in site.calls]
    assert names == ["getConnection", "validateDataset", "createDataset", "getDataset", "getDataset"]
    assert site.calls[-1][1] == {"datasetId": "dataset", "workbookId": "target", "rev_id": "next"}
    assert "private-" not in str(created)
    requests = dict(site.calls)
    assert requests["getConnection"] == {"connectionId": "source"}
    assert requests["createDataset"]["workbook_id"] == "target"
    dataset = requests["createDataset"]["dataset"]
    source, = dataset["sources"]
    assert source["connection_id"] == "source" and source["source_type"] == "CH_SUBSELECT"
    assert source["parameters"]["subsql"] == draft["dataset"]["source"]["parameters"]["subsql"]
    fields = {f["guid"]: f for f in dataset["result_schema"] if f["calc_mode"] == "parameter"}
    assert dataset["template_enabled"] is True and all(f["template_enabled"] is True for f in fields.values())
    assert fields["report_date"]["default_value"] == "2024-02-29" and fields["report_date"]["cast"] == "date"
    assert fields["period"]["value_constraint"] == draft["dataset"]["parameters"][1]["value_constraint"]
    assert fields["period"]["default_value"] == "full" and fields["period"]["cast"] == "string"
    for method in ("validateDataset", "createDataset"):
        assert not any(key in str(requests[method]) for key in (*METADATA, "password", "example.invalid"))
    model = site.runtime.sdk._get_domain("connection", "source")
    assert model.type == "clickhouse" and model.id == "source"
    assert model.workbook_id is None and model.collection_id == "catalog"
    assert model.raw == model.response_snapshot == original and "type" not in model.raw
    assert site.runtime.api.read("getConnection", {"connectionId": "source"}) == original
    read = site.invoke("object_get", object_type="connection", object_id="source")
    assert read["ok"] and "password" not in read["object"] and "*****" not in str(read)
    assert read["object"] == {k: v for k, v in original.items() if k != "password"}
    assert connection == original


@pytest.mark.parametrize("change", [
    {"id": "different"}, {"type": "unknown"}, {"unexpected": "private-example"}, {"raw_sql_level": "off"},
    {"options": {"allow_dataset_usage": False}},
])
def test_invalid_or_disabled_sql_connection_stops_before_validation(enterprise_26_10, monkeypatch, change):
    site = enterprise_26_10
    _stub(site, "Dataset", True, monkeypatch)
    site.routes["getConnection"] = {**untagged_clickhouse(), "id": "connection", **change}
    site.routes["validateDataset"] = dated_validation
    result = site.invoke("object_create", drafts=[dated_dataset()], destination={"workbook_id": "book"},
                         operation_id="rejected")
    assert not result["ok"] and "private-example" not in str(result), [m for m, _ in site.calls]
    item, = result["results"]
    expected = "input_error" if "options" in change or "raw_sql_level" in change else "invalid_response"
    assert item["code"] == expected
    assert item["dispatch_state"] == "not_dispatched" and item["effect_outcome"] == "not_applied"
    assert [m for m, _ in site.calls] == ["getConnection"]


def test_provider_denial_after_connection_read_cannot_authorize_creation(wire, monkeypatch):
    site = wire
    assert site.invoke("auth_check")["ok"]
    _stub(site, "Dataset", True, monkeypatch)
    site.routes["getConnection"] = {**untagged_clickhouse(), "id": "connection"}

    def denied(body):
        assert body["workbookId"] == "book"
        raise HTTPError("https://example.invalid", 403, "denied", {}, BytesIO(b'{"message":"private-details"}'))

    site.routes["validateDataset"] = denied
    site.calls.clear()
    result = site.invoke("object_create", drafts=[dated_dataset()], destination={"workbook_id": "book"},
                         operation_id="forbidden")
    item, = result["results"]
    assert not result["ok"] and item["code"] == "permission_denied" and "private-" not in str(result)
    assert item["dispatch_state"] == "not_dispatched" and item["effect_outcome"] == "not_applied"
    assert [m for m, _ in site.calls] == ["getConnection", "validateDataset"] and len(site.tokens) == 1


def test_only_the_reviewed_reply_passes_without_widening_either_write(enterprise_26_10):
    site = enterprise_26_10
    registry = site.registry
    request = {"connectionId": "connection"}
    base = _connection(site)
    observed = {**base, **METADATA}
    registry.validate("getConnection", base, response=True)
    registry.validate_response("getConnection", observed, request=request)
    assert observed == {**base, **METADATA}
    with pytest.raises(DataLensApiError):
        registry.validate("getConnection", observed, response=True)
    other = dict(example(registry.schemas["mysql1"], registry.schemas), id="connection", type="mysql")
    registry.validate("getConnection", other, response=True)
    for bad in [
        dict(other, **METADATA), dict(observed, db_type="mysql"), dict(observed, connection_request_limits={}),
        dict(observed, allow_extracts="on"), dict(observed, port="8443"), dict(observed, options={"invalid": 1}),
        dict(observed, mdb_cluster_id="private-example"), dict(observed, type="unknown"),
        *({k: v for k, v in observed.items() if k != missing} for missing in (*METADATA, "options", "id")),
    ]:
        with pytest.raises(DataLensApiError) as refused:
            registry.validate_response("getConnection", bad, request=request)
        assert refused.value.remote_code == "invalid_response" and "private-example" not in str(refused.value)

    create = example(registry.schemas["clickhouse"], registry.schemas)
    registry.validate("createConnection", create)
    registry.validate("updateConnection", {**request, "data": {"port": 8443}}, connector_type="clickhouse")
    for key, value in METADATA.items():
        with pytest.raises(InputContractError):
            registry.validate("createConnection", {**create, key: value})
        with pytest.raises(InputContractError):
            registry.validate("updateConnection", {**request, "data": {key: value}}, connector_type="clickhouse")


def test_untagged_workbook_connection_keeps_its_location_and_sql_level(enterprise_26_10):
    site = enterprise_26_10
    row = dict(untagged_clickhouse(), workbook_id="book", collection_id=None, raw_sql_level="subselect")
    site.routes["getConnection"] = deepcopy(row)
    model = site.runtime.sdk._get_domain("connection", "source")
    assert (model.id, model.type, model.workbook_id, model.collection_id) == ("source", "clickhouse", "book", None)
    assert model.raw["raw_sql_level"] == "subselect" and model.raw == model.response_snapshot == row
    assert site.calls == [("getConnection", {"connectionId": "source"})]


def test_untagged_clickhouse_requires_a_unique_matching_read_branch(enterprise_26_10):
    registry = enterprise_26_10.registry
    request = {"connectionId": "source"}
    observed = untagged_clickhouse()
    projected = {k: v for k, v in observed.items() if k not in METADATA}
    registry.validate("getConnection", projected, response=True)
    registry.validate_response("getConnection", observed, request=request)
    assert observed == untagged_clickhouse()

    other = dict(example(registry.schemas["chyt1"], registry.schemas), id="source")
    assert "type" not in other
    registry.validate("getConnection", other, response=True)
    ambiguous = {k: v for k, v in observed.items() if k != "secure"}
    for rejected in (other | METADATA, ambiguous, dict(observed, type="mysql"), dict(observed, type=None),
                     dict(observed, type=""), dict(observed, db_type="postgres"), dict(observed, raw_sql_level="future"),
                     dict(observed, options={"allow_dataset_usage": "yes"}), dict(observed, workbook_id=1)):
        with pytest.raises(DataLensApiError) as exc:
            registry.validate_response("getConnection", rejected, request=request)
        assert exc.value.remote_code == "invalid_response"


def test_metadata_is_not_a_general_connection_extension(enterprise_26_10):
    active = enterprise_26_10.registry
    unverified = OperationRegistry([active.get("getConnection")], schemas=active.schemas)
    for registry in (unverified, _capabilities(_data_doc()).registry, OperationRegistry.load("enterprise"),
                     OperationRegistry.load("enterprise", "2"), OperationRegistry.load("yacloud")):
        base = dict(example(registry.schemas["clickhouse1"], registry.schemas), id="connection", type="clickhouse")
        request = {"connectionId": "connection"}
        registry.validate_response("getConnection", base, request=request)
        with pytest.raises(DataLensApiError):
            registry.validate_response("getConnection", {**base, **METADATA}, request=request)
