"""An observed Enterprise ClickHouse reply must not change any writable contract."""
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

from datalens_dev_mcp.api.errors import DataLensApiError, InputContractError
from datalens_dev_mcp.api.schemas import OperationRegistry, example

METADATA = {"db_type": "clickhouse", "connection_request_limits": None, "allow_extracts": "off"}


def untagged_clickhouse():
    # Provider JSON before SDK decoding. No type field is added to the response.
    return {**METADATA, "id": "source", "name": "Shared source", "host": "example.invalid", "port": 8443,
            "username": "reader", "password": "*****", "secure": "on", "raw_sql_level": "template",
            "collection_id": "catalog", "workbook_id": None,
            "options": {"allow_dataset_usage": True, "allow_dashsql_usage": False}}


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
