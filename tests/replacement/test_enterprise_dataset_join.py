"""Two SQL sources on one connection, with independent Dataset and source field identities."""

import json
import sqlite3
from contextlib import closing
from copy import deepcopy
from pathlib import Path

import pytest
from test_enterprise_connection_read import _validate_typed, untagged_clickhouse
from test_period_parameters import dated_dataset, dated_validation
from test_public_provider_writes import _stub

from datalens_dev_mcp.authoring.validation import validate_drafts

TARGET = {"object_type": "dataset", "object_id": "dataset"}
FACTS = "SELECT 'a' AS area_key, 7 AS amount WHERE toDate('{{as_of}}') > toDate('2000-01-01') AND '{{window}}' != ''"
AREAS = "SELECT 'a' AS area_key, 'North' AS label"
FORMULA = 'IFNULL([Area label], "Unknown")'


def joined_dataset():
    draft = dated_dataset()
    spec = draft["dataset"]
    del spec["source"]
    # Reverse declaration order so neither the root nor any field can use a positional fallback.
    spec["sources"] = [
        {"alias": alias, "source_type": "CH_SUBSELECT", "parameters": {"manual": True, "subsql": sql}}
        for alias, sql in (("areas", AREAS), ("facts", FACTS))
    ]
    spec["relations"] = [{"left": "facts", "right": "areas", "join_type": "left", "required": False,
                          "conditions": [{"left": "area_key", "right": "area_key", "operator": "eq"}]}]
    spec["fields"] = [
        {"guid": "fk", "title": "Fact key", "source_alias": "facts", "source": "area_key",
         "kind": "dimension", "cast": "string", "hidden": True},
        {"guid": "pk", "title": "Area key", "source_alias": "areas", "source": "area_key",
         "kind": "dimension", "cast": "string", "hidden": True},
        {"guid": "label", "title": "Area label", "source_alias": "areas", "source": "label",
         "kind": "dimension", "cast": "string", "hidden": True},
        {"guid": "amount", "title": "Amount", "source_alias": "facts", "source": "amount",
         "kind": "measure", "cast": "integer", "aggregation": "sum"},
        {"guid": "area", "title": "Area", "formula": FORMULA, "kind": "dimension", "cast": "string"},
    ]
    return draft


def _validate_join(body):
    reply = _validate_typed(body)
    state = reply["dataset"]
    for op in body["data"]["updates"]:
        if op["action"] == "update_field":
            field, = [f for f in state["result_schema"] if f["guid"] == op["field"]["guid"]]
            field.update(op["field"])
        if op["action"] == "add_avatar_relation":
            state["avatar_relations"].append({**deepcopy(op["avatar_relation"]), "managed_by": "user"})
    return reply


def _create(site, draft, validate=_validate_join):
    site.routes["getConnection"] = {**untagged_clickhouse(), "id": "connection"}
    site.routes["validateDataset"] = validate
    return site.invoke("object_create", drafts=[draft], destination={"workbook_id": "book"},
                       operation_id="create", delivery_mode="save")


def _check_graph(state, *, required=False, sql=AREAS):
    sources = {row["title"]: row for row in state["sources"]}
    assert {k: (s["connection_id"], s["source_type"], s["parameters"]["subsql"]) for k, s in sources.items()} == {
        "facts": ("connection", "CH_SUBSELECT", FACTS), "areas": ("connection", "CH_SUBSELECT", sql),
    }
    avatars = {row["title"]: row for row in state["source_avatars"]}
    assert len({row["id"] for row in avatars.values()}) == 2
    assert {k: row["source_id"] for k, row in avatars.items()} == {k: row["id"] for k, row in sources.items()}
    assert avatars["facts"]["is_root"] is True and avatars["areas"]["is_root"] is False
    relation, = state["avatar_relations"]
    assert relation["left_avatar_id"] == avatars["facts"]["id"]
    assert relation["right_avatar_id"] == avatars["areas"]["id"]
    assert relation["required"] is required and relation["join_type"] == "left"
    key = {"calc_mode": "direct", "source": "area_key"}
    assert relation["conditions"] == [{"left": key, "right": key, "type": "binary", "operator": "eq"}]
    fields = {row["guid"]: row for row in state["result_schema"]}
    assert fields["fk"]["source"] == fields["pk"]["source"] == "area_key"
    for guid, alias in (("fk", "facts"), ("pk", "areas"), ("label", "areas"), ("amount", "facts")):
        assert fields[guid]["avatar_id"] == avatars[alias]["id"]
        assert fields[guid]["hidden"] is (guid != "amount")
    assert fields["area"]["formula"] == FORMULA
    assert state["template_enabled"] is True
    for guid, kind, default in (("report_date", "date", "2024-02-29"), ("period", "string", "full")):
        param = fields[guid]
        assert param["template_enabled"] is True and param["calc_mode"] == "parameter"
        assert param["default_value"] == default and param["cast"] == kind
    assert fields["period"]["value_constraint"]["pattern"] == "^(full|day|week|month|quarter|ytd|year)$"


def _revision_routes(site, draft):
    revisions = {}
    pointers = {"savedId": None, "publishedId": None}

    def get(body):
        assert body["datasetId"] == "dataset"
        rev = body.get("rev_id") or pointers["savedId"]
        assert rev in revisions
        return {"id": "dataset", "workbook_id": "book", "name": draft["name"], "revId": rev, **pointers,
                "dataset": deepcopy(revisions[rev])}

    def store(body):
        create = "datasetId" not in body
        data = body if create else body["data"]
        assert body["workbook_id" if create else "workbookId"] == "book"
        publishing = data.get("mode") == "publish"
        if publishing:
            assert data["dataset"] == revisions[pointers["savedId"]]
        rev = "first" if create else "third" if publishing else "second"
        revisions[rev] = {**deepcopy(data["dataset"]), "revision_id": "inner-" + rev}
        pointers["savedId"] = rev
        if create or publishing:
            pointers["publishedId"] = rev
        return get({"datasetId": "dataset"})

    site.routes.update(createDataset=store, getDataset=get, updateDataset=store)
    return revisions, get


def test_joined_dataset_round_trip_and_one_source_edit(wire):
    site = wire
    assert site.invoke("auth_check")["ok"]
    draft = joined_dataset()
    validation = site.invoke("editor_validate", drafts=[draft])
    assert validation["ok"], validation
    assert [(w["code"], w["path"]) for w in validation["items"][0]["warnings"]] == [
        ("optional_join_unverified", "drafts/0/dataset/relations/0/required"),
    ]
    revisions, get = _revision_routes(site, draft)
    result = _create(site, draft)
    assert result["ok"] and result["results"][0]["write_verified"], result
    assert draft == joined_dataset()
    actions = dict(site.calls)["validateDataset"]["data"]["updates"]
    assert [op["disable_fields_update"] for op in actions if op["action"] == "add_source_avatar"] == [True, True]
    assert not any(op["action"] in ("refresh_source", "update_setting") for op in actions)
    assert [m for m, _ in site.calls].count("getConnection") == 1
    _check_graph(dict(site.calls)["createDataset"]["dataset"])

    def reopen(branch, expected):
        result = site.invoke("object_get", **TARGET, branch=branch)
        assert result["ok"] and result["identity"]["revision_id"] == expected, result
        state = result["object"]["dataset"]
        assert state == revisions[expected]
        return state

    original = reopen("published", "first")
    _check_graph(original)
    site.routes["validateDataset"] = lambda body: get(body)
    checked = site.invoke("dataset_validate", dataset_id="dataset", provider=True, include_provider_state=True)
    assert checked["ok"] and checked["validated_dataset"] == original, checked
    assert dict(site.calls)["validateDataset"] == {
        "workbookId": "book", "datasetId": "dataset", "data": {"dataset": original},
    }
    edited = deepcopy(original)
    lookup, = [row for row in edited["source_avatars"] if row["title"] == "areas"]
    index, = [i for i, row in enumerate(edited["sources"]) if row["id"] == lookup["source_id"]]
    changed = AREAS.replace("North", "East")
    edited["sources"][index]["parameters"]["subsql"] = changed
    patch = {"dataset": {"sources": edited["sources"]}}
    preview = site.invoke("object_diff", **TARGET, patch=patch, include_proposed=True)
    assert preview["ok"] and preview["proposed"]["dataset"] == edited, preview
    diff, = preview["changes"]
    assert diff["path"].endswith(f"/dataset/sources/{index}/parameters/subsql")
    update = site.invoke("object_update", changes=[dict(TARGET, expected_revision="first", patch=patch)],
                         operation_id="edit")
    assert update["ok"] and update["results"][0]["write_verified"], update
    assert dict(site.calls)["updateDataset"] == {
        "datasetId": "dataset", "workbookId": "book", "data": {"dataset": edited, "mode": "save"},
    }
    saved = reopen("saved", "second")
    _check_graph(saved, sql=changed)
    assert reopen("published", "first") == original
    publish = site.invoke("object_update", delivery_mode="publish", operation_id="publish", changes=[
        dict(TARGET, expected_revision="second", patch={"dataset": saved}),
    ])
    assert publish["ok"] and publish["results"][0]["write_verified"], publish
    _check_graph(reopen("published", "third"), sql=changed)
    assert [m for m, _ in site.calls if m in ("createDataset", "updateDataset")] == [
        "createDataset", "updateDataset", "updateDataset",
    ]


def _without_lookup(state):
    root, = [a for a in state["source_avatars"] if a["is_root"]]
    fields = [deepcopy(f) for f in state["result_schema"] if f["guid"] not in {"pk", "label"}]
    next(f for f in fields if f["guid"] == "area")["formula"] = 'IFNULL([Fact key], "Unknown")'
    return {"dataset": {
        "sources": [s for s in state["sources"] if s["id"] == root["source_id"]],
        "source_avatars": [root], "avatar_relations": [], "result_schema": fields,
        "result_schema_aux": {"inter_dependencies": {"deps": [
            {"dep_field_id": "area", "ref_field_ids": ["fk"]},
        ]}},
    }}


def test_remove_lookup_preserves_visible_fields_across_save_publish_and_preview(wire):
    site = wire
    draft = joined_dataset()
    revisions, get = _revision_routes(site, draft)
    assert _create(site, draft)["ok"]
    revisions["first"]["result_schema_aux"] = {"inter_dependencies": {"deps": [
        {"dep_field_id": "area", "ref_field_ids": ["label"]},
    ]}}
    before = site.invoke("object_get", **TARGET, branch="published")["object"]["dataset"]
    patch = _without_lookup(before)
    diff = site.invoke("object_diff", **TARGET, patch=patch, include_proposed=True)
    assert diff["ok"] and diff["proposed"]["dataset"] == {**before, **patch["dataset"]}
    assert all(m != "updateDataset" for m, _ in site.calls)
    save = site.invoke("object_update", changes=[dict(TARGET, expected_revision="first", patch=patch)],
                       operation_id="remove-lookup")
    assert save["ok"] and save["results"][0]["write_verified"], save
    assert site.invoke("object_get", **TARGET, branch="published")["object"]["dataset"] == before
    saved = site.invoke("object_get", **TARGET, branch="saved")["object"]["dataset"]
    site.routes["validateDataset"] = lambda body: get(body)
    assert site.invoke("dataset_validate", dataset_id="dataset", provider=True)["ok"]
    publish = site.invoke("object_update", delivery_mode="publish", operation_id="publish-facts",
                          changes=[dict(TARGET, expected_revision="second", patch={"dataset": saved})])
    assert publish["ok"] and publish["results"][0]["write_verified"], publish
    for _ in range(2):
        read = site.invoke("object_get", **TARGET, branch="published")
        assert read["ok"] and read["identity"]["revision_id"] == "third"
        final = read["object"]["dataset"]
        assert final == {**saved, "revision_id": "inner-third"}
        assert [f["guid"] for f in final["result_schema"] if not f.get("hidden")] == [
            f["guid"] for f in before["result_schema"] if not f.get("hidden")]
        assert {f["guid"] for f in before["result_schema"]} - {f["guid"] for f in final["result_schema"]} == {
            "pk", "label"}
        source, = final["sources"]
        avatar, = final["source_avatars"]
        assert source["title"] == "facts" and avatar["source_id"] == source["id"] and not final["avatar_relations"]
        assert final["result_schema_aux"]["inter_dependencies"]["deps"] == [
            {"dep_field_id": "area", "ref_field_ids": ["fk"]}]
    site.routes["getDatasetData"] = {"schema": [{"guid": "area", "name": "Area", "type": "string"}],
                                     "rows": [["a"]]}
    preview = site.invoke("dataset_preview", dataset_id="dataset", workbook_id="book", columns=["area"], limit=4)
    assert preview["ok"] and preview["rows"] == [["a"]], preview
    assert "optional_join_unverified" not in {w["code"] for w in preview.get("warnings", [])}
    receipt = site.invoke("operation_reconcile", operation_id="publish-facts")
    assert receipt["status"] == "completed" and not receipt["write_replayed"]
    assert [body["data"]["mode"] for method, body in site.calls if method == "updateDataset"] == ["save", "publish"]


def test_ambiguous_direct_field_is_local_to_one_draft():
    broken = joined_dataset()
    del broken["dataset"]["fields"][0]["source_alias"]
    valid = dict(joined_dataset(), client_ref="other", name="Other")
    result = validate_drafts([broken, valid], installation="enterprise")
    bad, good = result["items"]
    assert good["status"] == "valid" and bad["status"] == "invalid"
    assert [(e["code"], e["path"]) for e in bad["errors"]] == [
        ("dataset_source_alias_required", "dataset/fields/0/source_alias"),
    ]


@pytest.mark.parametrize(("path", "value", "code"), [
    (("source",), {}, "sources_invalid"),
    (("sources", 0, "alias"), "Facts", "source_alias_duplicate"),
    (("sources", 1, "connection_id"), "foreign", "source_setting_unsupported"),
    (("sources", 0, "source_type"), "CH_TABLE", "source_type_unsupported"),
    (("sources", 1, "parameters"), {"subsql": ""}, "source_parameters_invalid"),
    (("relations", 0, "left"), "areas", "relation_alias_invalid"),
    (("relations", 0, "right"), "missing", "relation_alias_invalid"),
    (("relations", 0, "required"), "false", "relation_required_invalid"),
    (("relations", 0, "conditions"), [], "relation_condition_invalid"),
    (("relations", 0, "conditions", 0, "operator"), "ne", "relation_condition_invalid"),
    (("fields", 1, "source_alias"), "missing", "source_alias_unknown"),
    (("fields", 2, "avatar_id"), "other", "field_binding_invalid"),
    (("fields", 3, "hidden"), 1, "field_hidden_invalid"),
    (("fields", 4, "source_alias"), "facts", "field_binding_invalid"),
    (("fields", 4, "formula"), 'IFNULL([area_key], "Unknown")', "formula_reference_invalid"),
])
def test_unresolved_or_conflicting_binding_fails_before_provider(enterprise_26_10, path, value, code):
    site = enterprise_26_10
    draft = joined_dataset()
    target = draft["dataset"]
    for step in path[:-1]:
        target = target[step]
    target[path[-1]] = value
    validation = site.invoke("editor_validate", drafts=[draft])
    assert not validation["ok"] and "dataset_" + code in {e["code"] for e in validation["items"][0]["errors"]}
    assert not _create(site, draft)["ok"]
    assert not site.calls and FACTS not in str(validation)


def _corrupt(state, drift):
    relation, = state["avatar_relations"]
    fields = {row["guid"]: row for row in state["result_schema"]}
    if drift == "missing":
        state["avatar_relations"].clear()
    elif drift == "required":
        relation["required"] = True
    elif drift == "default":
        del relation["required"]
    elif drift == "key":
        relation["conditions"][0]["right"]["source"] = "other"
    elif drift == "endpoint":
        relation["right_avatar_id"] = relation["left_avatar_id"]
    elif drift == "title":
        state["source_avatars"][1]["title"] = "wrong"
    elif drift == "root":
        state["source_avatars"][1]["is_root"] = True
    elif drift == "binding":
        fields["pk"]["avatar_id"] = fields["fk"]["avatar_id"]
    elif drift == "hidden":
        del fields["label"]["hidden"]
    elif drift == "formula":
        fields["area"]["formula"] = '"Unknown"'
    elif drift == "parameter":
        fields["period"]["default_value"] = "day"
    elif drift == "subsql":
        state["sources"][0]["parameters"]["subsql"] = "SELECT 'private-marker' AS area_key"
    else:
        raise AssertionError(drift)


@pytest.mark.parametrize("drift", [
    "missing", "required", "default", "key", "endpoint", "title", "root", "binding", "hidden", "formula", "parameter",
])
def test_valid_flags_do_not_authorize_a_changed_join(enterprise_26_10, drift):
    def validate(body):
        reply = _validate_join(body)
        _corrupt(reply["dataset"], drift)
        return reply

    result = _create(enterprise_26_10, joined_dataset(), validate)
    item, = result["results"]
    assert not result["ok"] and item["code"] == "input_error"
    assert item["dispatch_state"] == "not_dispatched" and item["effect_outcome"] == "not_applied"
    assert [m for m, _ in enterprise_26_10.calls] == ["getConnection", "validateDataset"]
    assert FACTS not in str(result) and AREAS not in str(result)


def test_required_join_and_hidden_calculation_without_templates(enterprise_26_10, monkeypatch):
    site = enterprise_26_10
    row = _stub(site, "Dataset", True, monkeypatch)
    draft = joined_dataset()
    spec = draft["dataset"]
    del spec["parameters"], spec["template_enabled"]
    spec["sources"][1]["parameters"]["subsql"] = "SELECT 'a' AS area_key, 7 AS amount"
    spec["sources"][0]["parameters"]["subsql"] = "SELECT 'a' AS code, 'North' AS label"
    spec["fields"][1]["source"] = "code"
    spec["relations"][0]["conditions"][0]["right"] = "code"
    spec["relations"][0]["required"] = True
    spec["fields"][-1]["hidden"] = True
    result = _create(site, draft)
    assert result["ok"], result
    assert not site.invoke("editor_validate", drafts=[draft])["items"][0]["warnings"]
    relation, = row["dataset"]["avatar_relations"]
    assert relation["required"] is True
    condition, = relation["conditions"]
    assert condition["left"]["source"] == "area_key" and condition["right"]["source"] == "code"
    assert row["dataset"]["result_schema"][-1]["hidden"] is True
    actions = dict(site.calls)["validateDataset"]["data"]["updates"]
    assert [op["disable_fields_update"] for op in actions if op["action"] == "add_source_avatar"] == [True, True]
    assert not any(op["action"] == "refresh_source" for op in actions)


@pytest.fixture
def saved_join(enterprise_26_10, monkeypatch):
    site = enterprise_26_10
    row = _stub(site, "Dataset", True, monkeypatch)
    created = _create(site, joined_dataset())
    assert created["ok"], created
    row["dataset"]["revision_id"] = "inner"
    return site, row


def test_saved_validation_cannot_confirm_a_different_relation(saved_join):
    site, row = saved_join
    other = deepcopy(row)
    _corrupt(other["dataset"], "key")
    site.routes["validateDataset"] = other
    result = site.invoke("dataset_validate", dataset_id="dataset", provider=True, include_provider_state=True)
    assert not result["ok"] and result["code"] == "dataset_join_changed"
    assert result["validation"]["status"] == "unverified" and "validated_dataset" not in result


@pytest.mark.parametrize("drift", ["required", "hidden", "formula", "parameter", "subsql"])
def test_partial_source_edit_verifies_preserved_components(saved_join, drift):
    site, row = saved_join

    def update(body):
        row["dataset"] = deepcopy(body["data"]["dataset"])
        row.update(revId="changed", savedId="changed")
        _corrupt(row["dataset"], drift)
        return row

    site.routes["updateDataset"] = update
    sources = deepcopy(row["dataset"]["sources"])
    sources[1]["parameters"]["subsql"] = AREAS.replace("North", "East")
    result = site.invoke("object_update", changes=[
        dict(TARGET, expected_revision="next", patch={"dataset": {"sources": sources}}),
    ], operation_id="partial")
    item, = result["results"]
    assert not result["ok"] and item["code"] == "readback_mismatch" and item["status"] == "uncertain", item
    assert item["readback_diff"] and [m for m, _ in site.calls].count("updateDataset") == 1
    assert FACTS not in str(result) and AREAS not in str(result) and "private-marker" not in str(result)
    if drift == "subsql":
        difference, = item["readback_diff"]
        assert difference["path"] == "/dataset/sources/0/parameters/subsql"
        assert difference["expected"] == difference["observed"] == {"value_omitted": True}
        retained = site.invoke("operation_get", operation_id="partial")
        assert retained["results"][0]["readback_diff"] == item["readback_diff"]
        assert FACTS not in str(retained) and "private-marker" not in str(retained)


def test_partial_list_cannot_remove_a_join_endpoint(saved_join):
    site, row = saved_join
    patch = {"dataset": {"sources": row["dataset"]["sources"][:1]}}
    preview = site.invoke("object_diff", **TARGET, patch=patch, include_proposed=True)
    assert not preview["ok"]
    result = site.invoke("object_update", changes=[dict(TARGET, expected_revision="next", patch=patch)], operation_id="bad")
    assert not result["ok"] and "updateDataset" not in dict(site.calls)


@pytest.mark.parametrize("leftover", ["dependency", "owner", "formula", "avatar", "field"])
def test_removed_lookup_cannot_leave_dangling_references(saved_join, leftover):
    site, row = saved_join
    before = row["dataset"]
    before["result_schema_aux"] = {"inter_dependencies": {"deps": [
        {"dep_field_id": "area", "ref_field_ids": ["label"]},
    ]}}
    patch = _without_lookup(before)
    state = patch["dataset"]
    dep, = state["result_schema_aux"]["inter_dependencies"]["deps"]
    if leftover == "dependency":
        del state["result_schema_aux"]  # A partial patch would inherit the stale reference.
    elif leftover == "owner":
        dep["dep_field_id"] = "pk"
    elif leftover == "formula":
        next(f for f in state["result_schema"] if f["guid"] == "area")["formula"] = FORMULA
    elif leftover == "avatar":
        del state["source_avatars"]
    else:
        state["result_schema"].append(next(f for f in before["result_schema"] if f["guid"] == "label"))
    diff = site.invoke("object_diff", **TARGET, patch=patch, include_proposed=True)
    assert not diff["ok"] and "proposed" not in diff
    result = site.invoke("object_update", changes=[dict(TARGET, expected_revision="next", patch=patch)],
                         operation_id="orphan")
    assert not result["ok"] and "updateDataset" not in dict(site.calls)
    assert FACTS not in str(result) and AREAS not in str(result)


def test_removed_lookup_restored_by_provider_is_not_a_permutation(saved_join):
    site, row = saved_join
    patch = _without_lookup(row["dataset"])

    def stale(body):
        row["dataset"] = deepcopy(body["data"]["dataset"])
        edge, = row["dataset"]["result_schema_aux"]["inter_dependencies"]["deps"]
        edge["ref_field_ids"] = ["label"]
        row.update(revId="changed", savedId="changed")
        return row

    site.routes["updateDataset"] = stale
    result = site.invoke("object_update", changes=[dict(TARGET, expected_revision="next", patch=patch)],
                         operation_id="stale-lookup")
    item, = result["results"]
    assert item["status"] == "uncertain" and item["code"] == "readback_mismatch"
    assert [d["path"] for d in item["readback_diff"]] == [
        "/dataset/result_schema_aux/inter_dependencies/deps/0/ref_field_ids/0"]
    checked = site.invoke("operation_reconcile", operation_id="stale-lookup")
    assert not checked["write_replayed"] and not checked["results"][0].get("write_verified")
    assert [m for m, _ in site.calls].count("updateDataset") == 1


def test_cloud_keeps_its_own_validation_shape(installation, monkeypatch):
    site = installation("yacloud")
    row = _stub(site, "Dataset", True, monkeypatch)

    def validate(body):
        assert not body["data"]["dataset"]["result_schema"]
        reply = dated_validation(body)
        op, = [op for op in body["data"]["updates"] if op["action"] == "add_avatar_relation"]
        reply["dataset"]["avatar_relations"].append({**op["avatar_relation"], "managed_by": "user"})
        return reply

    site.routes["validateDataset"] = validate
    result = site.invoke("object_create", drafts=[joined_dataset()], destination={"workbook_id": "book"},
                         operation_id="cloud")
    assert result["ok"] and result["results"][0]["write_verified"], result
    _check_graph(row["dataset"])


def test_chart_and_preview_request_only_consumed_guids(saved_join, tmp_path):
    site, row = saved_join
    row["publishedId"] = row["savedId"]
    read = site.invoke("object_get", **TARGET, branch="published")
    assert read["ok"]
    fields = read["object"]["dataset"]["result_schema"]
    columns = [["amount"], ["area", "amount"]]
    drafts = [{"object_type": "wizard_chart", "name": name, "client_ref": name, "dataset_fields": fields,
               "wizard": {"dataset_id": "dataset", "visualization": "flat_table", "roles": {"columns": guids}}}
              for name, guids in zip(("Summary", "Breakdown"), columns)]
    result = site.invoke("editor_validate", drafts=drafts, output_dir=str(tmp_path / "requests"),
                         destination={"workbook_id": "book"})
    assert result["ok"] and not result["provider_writes"], result
    for item, guids in zip(result["items"], columns):
        body = json.loads(Path(item["prepared_request"]["artifact_path"]).read_bytes())
        site.registry.validate("createWizardChart", body)
        data = body["data"]
        assert [f["guid"] for f in data["visualization"]["columns"]["items"]] == guids
        assert not data["sources"].get("filters")
        updates = data["sources"].get("updates", [])
        assert [(op["action"], op["field"]["guid"]) for op in updates] == [
            ("update_field", "report_date"), ("update_field", "period"),
        ]
        assert all(op["field"]["calc_mode"] == "parameter" for op in updates)
        assert not data["visualization"].get("sort", {}).get("items")

    params = [{"guid": "period", "value": "day"}, {"guid": "report_date", "value": "2024-03-01"}]
    for guids, sample, selections in zip(columns, ([[7]], [["North", 7]]), ([], params)):
        site.routes["getDatasetData"] = {
            "schema": [{"guid": k, "name": k.title(), "type": "integer" if k == "amount" else "string"} for k in guids],
            "rows": sample,
        }
        preview = site.invoke("dataset_preview", dataset_id="dataset", columns=guids,
                              params=selections, limit=3, workbook_id="book")
        assert preview["ok"] and preview["rows"] == sample, preview
        request = dict(site.calls)["getDatasetData"]
        assert request["columns"] == guids and request["workbookId"] == "book"
        assert request.get("params", []) == selections and not request.get("filters")
        assert "branch" not in request and "rev_id" not in request
    assert [m for m, _ in site.calls].count("getDatasetData") == 2


def test_guide_has_an_independent_grain_and_missing_key_control(enterprise_26_10, monkeypatch):
    site = enterprise_26_10
    guide = Path(__file__).parents[2] / "skills/datalens-dataset-wizard/references/dataset-wizard-contracts.md"
    example = guide.read_text(encoding="utf-8").split("## Two SQL sources in one Dataset")[1]
    draft = json.loads(example.split("```json")[1].split("```")[0])
    draft["dataset"]["connection_id"] = "connection"
    row = _stub(site, "Dataset", True, monkeypatch)
    assert site.invoke("editor_validate", drafts=[draft])["ok"]
    result = _create(site, draft)
    assert result["ok"], result
    state = row["dataset"]
    relation, = state["avatar_relations"]
    avatars = {r["id"]: r["source_id"] for r in state["source_avatars"]}
    sql = {r["id"]: r["parameters"]["subsql"] for r in state["sources"]}
    left = sql[avatars[relation["left_avatar_id"]]]
    right = sql[avatars[relation["right_avatar_id"]]]
    assert relation["join_type"] == "left" and relation["required"] is False
    assert next(f["formula"] for f in state["result_schema"] if f["guid"] == "area") == FORMULA

    # Independent relational control for the portable example, never a provider execution claim.
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute(f"CREATE TEMP TABLE facts AS {left}")
        db.execute(f"CREATE TEMP TABLE areas AS {right}")
        joined = " FROM facts f LEFT JOIN areas a ON f.area_key = a.area_key"
        assert db.execute("SELECT SUM(amount) FROM facts").fetchone() == (12,)
        rows = db.execute("SELECT IFNULL(a.label, 'Unknown'), SUM(f.amount)" + joined + " GROUP BY 1").fetchall()
        assert dict(rows) == {"North": 7, "Unknown": 5}
        db.execute("INSERT INTO areas VALUES ('a', 'South')")
        assert db.execute("SELECT SUM(f.amount)" + joined).fetchone() == (19,)


def test_duplicate_helper_titles_block_the_batch_before_a_valid_sibling(enterprise_26_10):
    site = enterprise_26_10
    bad = joined_dataset()
    bad["dataset"]["fields"][0]["title"] = "Area key"
    valid = dict(dated_dataset(), client_ref="before", name="Other")
    check = site.invoke("editor_validate", drafts=[valid, bad])
    assert [row["status"] for row in check["items"]] == ["valid", "invalid"]
    error, = check["items"][1]["errors"]
    assert error["code"] == "field_title_duplicate" and error["path"] == "dataset/fields[1].title"
    result = site.invoke("object_create", drafts=[valid, bad], destination={"workbook_id": "book"}, operation_id="batch")
    assert not result["ok"] and not site.calls


def test_source_refresh_metadata_and_formula_diff_by_guid(saved_join):
    site, row = saved_join
    refreshed = deepcopy(row)
    source = refreshed["dataset"]["sources"][1]
    source.update(parameter_hash="refreshed", raw_schema=[])
    site.routes["validateDataset"] = refreshed
    result = site.invoke("dataset_validate", dataset_id="dataset", provider=True, refresh_source_ids=[source["id"]],
                         include_provider_state=True)
    assert result["ok"] and result["validated_dataset"] == refreshed["dataset"], result
    fields = deepcopy(row["dataset"]["result_schema"])
    index, = [i for i, field in enumerate(fields) if field["guid"] == "area"]
    fields[index]["formula"] = FORMULA.replace("Unknown", "Other")
    patch = {"dataset": {"result_schema": fields}}
    result = site.invoke("object_diff", **TARGET, patch=patch, include_proposed=True)
    change, = result["changes"]
    assert change["path"] == f"/dataset/result_schema/{index}/formula"
    assert change["before"] == FORMULA and change["after"] == fields[index]["formula"]
    fields.reverse()
    result = site.invoke("object_diff", **TARGET, patch=patch, include_proposed=True)
    assert [d["path"] for d in result["changes"]] == ["/dataset/result_schema"]
