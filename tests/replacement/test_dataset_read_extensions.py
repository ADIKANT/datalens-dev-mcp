"""Provider may list tags absent from the reviewed schema. They never enable writes."""

from copy import deepcopy

import pytest

from datalens_dev_mcp.api.errors import DataLensApiError

_TARGET = {"object_type": "dataset", "object_id": "dataset"}


def response(tag="NEW_SOURCE"):
    return {
        "id": "dataset",
        "name": "Table",
        "revId": "saved",
        "savedId": "saved",
        "publishedId": "published",
        "workbook_id": "book",
        "dataset": {
            "revision_id": "inner",
            "sources": [
                {
                    "id": "source",
                    "title": "Table",
                    "source_type": tag,
                    "connection_id": "connection",
                    "parameters": {"table_name": "items"},
                    "raw_schema": [],
                    "valid": True,
                }
            ],
            "result_schema": [],
            "source_avatars": [],
            "avatar_relations": [],
        },
        "options": {
            "source_listing": {"db_name_label": None},
            "connections": {"items": [{"replacement_types": [{"conn_type": "NEW_CONNECTOR"}]}]},
            "sources": {"compatible_types": [{"source_type": "NEW_SOURCE"}]},
        },
    }


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize("installation", ["3", "2"], indirect=True)
def test_read_preserves_opaque_sources_without_enabling_replacement(installation, edition):
    site = installation(edition)
    site.verify_export(["getDataset", "updateDataset"])
    payload = response()
    site.routes["getDataset"] = payload
    original = deepcopy(payload)
    with pytest.raises(DataLensApiError):
        site.registry.validate("getDataset", payload, response=True)
    assert site.runtime.api.read("getDataset", {"datasetId": "dataset"}) == original
    full = site.invoke("object_get", **_TARGET)
    assert full["ok"] and full["object"] == original, full
    assert full["full_state"] is False and not full["source_contract_verified"]
    assert full["warnings"][0]["code"] == "unverified_source_type"
    assert full["warnings"][0]["path"] == "/dataset/sources/0/source_type"
    projection = site.invoke("object_get", **_TARGET, view="projection", fields=["/id", "/savedId"])
    assert projection["ok"] and projection["warnings"] == full["warnings"]
    assert projection["object"] == {"/id": "dataset", "/savedId": "saved"}
    result = site.invoke(
        "object_update",
        changes=[{**_TARGET, "expected_revision": "saved", "patch": {"dataset": {"sources": []}}}],
        operation_id="update-missing",
    )
    assert not result["ok"], result
    result = site.invoke(
        "object_publish", targets=[{**_TARGET, "expected_saved_revision": "saved"}], operation_id="publish-missing"
    )
    assert not result["ok"], result
    assert {name for name, _ in site.calls} == {"getDataset"}
    assert original == payload
    with pytest.raises(DataLensApiError):
        site.registry.validate("getDataset", payload, response=True)


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_menu_is_separate_from_selected_source_and_write_acknowledgement(installation, edition):
    site = installation(edition)
    site.verify_export(["getDataset", "updateDataset"])
    site.routes["getDataset"] = response("CH_TABLE")
    answer = site.invoke("object_get", **_TARGET)
    assert answer["ok"] and answer.get("full_state", True), answer
    assert answer["object"]["options"] == response()["options"]
    assert not answer.get("warnings")
    site.registry.validate_response("updateDataset", response("CH_TABLE"))
    with pytest.raises(DataLensApiError):
        site.registry.validate_response("updateDataset", response())


@pytest.mark.parametrize(
    "change",
    [
        {"source_type": "CH_TABLE", "parameters": {"table_name": 7}},
        {"source_type": "CH_TABLE", "valid": 1},
        {"valid": "yes"},
        {"connection_id": 1},
        {"parameters": []},
        {"raw_schema": "invalid"},
        {"id": None},
        {"title": []},
        {"source_type": None},
        {"source_type": "bad\n"},
        {"source_type": "X" * 81},
    ],
)
def test_other_violations_are_never_tolerated(installation, change):
    site = installation()
    site.verify_export(["getDataset"])
    payload = response()
    payload["dataset"]["sources"][0].update(change)
    site.routes["getDataset"] = payload
    with pytest.raises(DataLensApiError):
        site.runtime.api.read("getDataset", {"datasetId": "dataset"})


@pytest.mark.parametrize(
    "options",
    [
        {"connections": {"items": [{"replacement_types": [{"conn_type": ["tag"]}]}]}},
        {"source_listing": {"db_name_label": 22}},
        {"sources": {"compatible_types": [{"source_type": "unsupported tag"}]}},
        {"connections": {"compatible_types": [{"conn_type": "NEW_CONNECTOR"}]}},
    ],
)
def test_only_specific_menu_paths_allow_well_formed_new_tags(installation, options):
    site = installation()
    site.verify_export(["getDataset"])
    site.routes["getDataset"] = {**response("CH_TABLE"), "options": options}
    with pytest.raises(DataLensApiError):
        site.runtime.api.read("getDataset", {"datasetId": "dataset"})
