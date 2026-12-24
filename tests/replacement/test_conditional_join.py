"""A parameter changes the value of CASE without erasing the other branch's dependencies."""
import json
import sqlite3
from contextlib import closing
from copy import deepcopy
from pathlib import Path

import pytest
from test_enterprise_dataset_join import TARGET, _create
from test_public_provider_writes import _stub

from datalens_dev_mcp.dataset.contracts import validate_visualization_fields

CASE = 'CASE [View] WHEN "area" THEN [Safe label] ELSE [Code] END'
HELPER = 'IFNULL([Label], "Unknown")'


def conditional_dataset():
    guide = Path(__file__).parents[2] / "skills/datalens-dataset-wizard/references/conditional-join.md"
    draft = json.loads(guide.read_text(encoding="utf-8").split("```json")[1].split("```")[0])
    draft["dataset"]["connection_id"] = "connection"
    return draft


def optional(result):
    return [w for w in result.get("warnings", []) if w["code"] == "optional_join_unverified"]


@pytest.fixture
def conditional(enterprise_26_10, monkeypatch):
    site = enterprise_26_10
    row = _stub(site, "Dataset", True, monkeypatch)
    draft = conditional_dataset()
    result = _create(site, draft)
    assert result["ok"] and result["results"][0]["write_verified"], result
    assert draft == conditional_dataset()
    row["publishedId"] = row["savedId"]
    row["dataset"]["revision_id"] = "inner"
    site.routes["validateDataset"] = row
    return site, row


def preview(site, guid, *, mode=None, **kwargs):
    site.routes["getDatasetData"] = {"schema": [{"guid": guid, "name": "Result", "type": "string"}],
                                    "rows": [["sample"]]}
    params = [{"guid": "mode", "value": mode}] if mode else []
    return site.invoke("dataset_preview", dataset_id="dataset", workbook_id="book", columns=[guid],
                       params=params, limit=4, **kwargs)


def test_case_keeps_both_branches_and_the_hidden_dependency(conditional):
    site, row = conditional
    before = deepcopy(row)
    fields = row["dataset"]["result_schema"]
    by_id = {field["guid"]: field for field in fields}
    assert by_id["mode"]["default_value"] == "code" and not by_id["mode"].get("template_enabled")
    assert by_id["area"]["hidden"] is True and by_id["area"]["formula"] == HELPER
    assert by_id["display"]["formula"] == CASE
    assert validate_visualization_fields(fields, ["display"])["field_guids"] == ["area", "display", "fk", "label", "mode"]
    for guid in ("area", "display"):
        warning, = optional(preview(site, guid, mode="code"))
        assert warning["path"] == "dataset/avatar_relations/0/required"
        assert warning["right_reference"] == "via_formula" and warning["sql_verified"] is False
        assert CASE not in str(warning) and HELPER not in str(warning) and "SELECT" not in str(warning)
    assert row == before


def test_preview_rejects_changed_indirect_formula_only_when_consumed(conditional):
    site, _ = conditional
    supplied = [{"guid": "display", "formula": CASE}, {"guid": "area", "formula": '"private-marker"'},
                {"guid": "fk"}, {"guid": "mode"}]
    start = len(site.calls)
    result = preview(site, "display", fields=supplied, mode="code")
    assert not result["ok"] and result["issues"][0]["code"] == "unsaved_calculated_field"
    assert result["issues"][0]["path"] == "fields/1/guid" and result["query_calls"] == 0
    assert "private-marker" not in str(result)
    assert [m for m, _ in site.calls[start:]] == ["getDataset"]
    assert preview(site, "fk", fields=supplied, mode="area")["ok"]


def test_optional_join_scope_in_validation_and_formula_only_diff(conditional):
    site, row = conditional
    result = site.invoke("editor_validate", drafts=[conditional_dataset()])
    checked = site.invoke("dataset_validate", dataset_id="dataset", provider=True)
    fields = deepcopy(row["dataset"]["result_schema"])
    field = next(f for f in fields if f["guid"] == "display")
    field["formula"] = 'CASE [View] WHEN "code" THEN [Code] ELSE [Safe label] END'
    diff = site.invoke("object_diff", **TARGET, patch={"dataset": {"result_schema": fields}}, include_proposed=True)
    assert diff["ok"] and diff["proposed"]["dataset"]["result_schema"] == fields
    for obj in (result["items"][0], checked, diff):
        warning, = optional(obj)
        assert "CASE" in warning["message"] and "right_reference" not in warning
    assert not optional(site.invoke("object_diff", **TARGET, patch={"dataset": {"description": "Title"}}))
    assert "updateDataset" not in dict(site.calls)


def test_filter_dependencies_and_unresolved_names_are_scoped(conditional):
    site, row = conditional
    for field, expected in (("label", "direct"), ("display", "via_formula")):
        data = preview(site, "fk", filters=[{"guid": field, "operation": "eq", "values": ["private-value"]}])
        assert data["ok"] and "private-value" not in str(data["warnings"]), data
        assert optional(data)[0]["right_reference"] == expected
        assert site.calls[-1][1]["columns"] == ["fk"]
    both = preview(site, "display", filters=[{"guid": "label", "operation": "eq", "values": ["North"]}])
    assert optional(both)[0]["right_reference"] == "direct"
    fields = {f["guid"]: f for f in row["dataset"]["result_schema"]}
    right = fields["label"].pop("avatar_id")
    assert optional(preview(site, "display"))[0]["right_reference"] == "unknown"
    fields["label"]["avatar_id"] = right
    fields["display"]["formula"] = 'IFNULL([Code], "[Label]") /* [Safe label] */'
    assert optional(preview(site, "display"))[0]["right_reference"] == "not_detected"
    fields["display"]["formula"] = "[Missing]"
    assert optional(preview(site, "display"))[0]["right_reference"] == "unknown"
    fields["display"]["formula"] = "[Safe label]"
    fields["area"]["formula"] = "[Display]"
    assert optional(preview(site, "display"))[0]["right_reference"] == "unknown"
    fields["area"]["formula"] = HELPER
    fields["display"]["formula"] = CASE
    fields["pk"]["title"] = "Safe label"
    assert optional(preview(site, "display"))[0]["right_reference"] == "unknown"


def test_optional_advice_is_not_applied_to_unrelated_relations(conditional):
    site, row = conditional
    state = row["dataset"]
    link, = state["avatar_relations"]
    for required in (True, None):
        if required is None:
            del link["required"]
        else:
            link["required"] = required
        assert not optional(preview(site, "display"))
    link.update(required=False, join_type="inner")
    assert not optional(preview(site, "display"))
    link["join_type"] = "left"
    # A third SQL source must not cause an advisory for a link between two physical tables.
    state["sources"].append(dict(state["sources"][0], id="other", title="Extra"))
    for source in state["sources"][:2]:
        source.update(source_type="CH_TABLE", parameters={"db_name": "db", "table_name": "synthetic"})
    data = preview(site, "display")
    assert data["ok"] and not optional(data), data


def test_cloud_uses_saved_avatar_identity_and_keeps_parameter_bindings(conditional, installation):
    _, row = conditional
    site = installation("yacloud")
    state = row["dataset"]
    # General provider snapshots may use different IDs for a source and its avatar.
    for avatar in state["source_avatars"]:
        old = avatar["id"]
        avatar["id"] = new = "avatar-" + old
        for field in state["result_schema"]:
            if field.get("avatar_id") == old:
                field["avatar_id"] = new
        for key in ("left_avatar_id", "right_avatar_id"):
            if state["avatar_relations"][0][key] == old:
                state["avatar_relations"][0][key] = new
    site.routes["getDataset"] = row
    result = preview(site, "display", mode="code")
    assert result["ok"] and optional(result)[0]["right_reference"] == "via_formula", result
    assert site.calls[-1][1]["params"] == [{"guid": "mode", "value": "code"}]
    assert site.calls[-1][1]["columns"] == ["display"]


def test_wizard_does_not_materialize_hidden_branches_in_the_projection(conditional, tmp_path):
    site, row = conditional
    fields = site.invoke("object_get", **TARGET, branch="published")["object"]["dataset"]["result_schema"]
    roles = {"KPI": {"measures": ["amount"]}, "Code": {"columns": ["fk", "amount"]},
             "Label": {"columns": ["label", "amount"]}, "Display": {"columns": ["display", "amount"]}}
    drafts = [{"object_type": "wizard_chart", "name": name, "client_ref": name, "dataset_fields": fields,
               "wizard": {"dataset_id": "dataset", "visualization": "indicator" if name == "KPI" else "flat_table",
                          "roles": role}} for name, role in roles.items()]
    initial = deepcopy(row["dataset"])
    start = len(site.calls)
    result = site.invoke("editor_validate", drafts=drafts, output_dir=str(tmp_path / "wizard"),
                         destination={"workbook_id": "book"})
    assert result["ok"] and not result["provider_writes"] and len(site.calls) == start, result
    for item, role in zip(result["items"], roles.values(), strict=True):
        body = json.loads(Path(item["prepared_request"]["artifact_path"]).read_bytes())
        site.registry.validate("createWizardChart", body)
        data = body["data"]
        section, = role
        assert [f["guid"] for f in data["visualization"][section]["items"]] == role[section]
        assert not data["sources"].get("filters") and not data["visualization"].get("sort", {}).get("items")
        update, = data["sources"]["updates"]
        assert update["action"] == "update_field" and update["field"]["guid"] == "mode"
        assert update["field"]["calc_mode"] == "parameter"
    assert fields == initial["result_schema"] and row["dataset"] == initial


def test_same_values_can_have_different_dependencies_in_both_windows(conditional):
    site, row = conditional
    sql = {src["title"]: src["parameters"]["subsql"] for src in row["dataset"]["sources"]}
    checks = [("amount", None, "not_detected"), ("fk", None, "not_detected"), ("label", None, "direct"),
              ("display", None, "via_formula"), ("display", "area", "via_formula"), ("display", None, "via_formula")]
    # Independent value control for the guide. A mock API request cannot verify a ClickHouse plan.
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TEMP TABLE facts AS " + sql["facts"])
        db.execute("CREATE TEMP TABLE areas AS " + sql["areas"])
        for days, total in [(["2024-02-28"], 7), (["2024-02-28", "2024-02-29"], 12)]:
            filters = [{"guid": "day", "operation": "in", "values": days}]
            rows = db.execute(
                "SELECT f.area_key, a.label, IFNULL(a.label, 'Unknown'), f.amount "
                "FROM facts f LEFT JOIN areas a ON f.area_key = a.area_key WHERE f.event_day <= ? ORDER BY f.event_day",
                (days[-1],),
            ).fetchall()
            assert rows == [("01", "North", "North", 7), ("1", None, "Unknown", 5)][:len(days)]
            assert sum(r[-1] for r in rows) == total
            for guid, mode, usage in checks:
                columns = ["amount"] if guid == "amount" else [guid, "amount"]
                index = 1 if guid == "label" else 2 if mode == "area" else 0
                sample = [[total]] if guid == "amount" else [[r[index], r[-1]] for r in rows]
                params = [{"guid": "mode", "value": mode}] if mode else []
                site.routes["getDatasetData"] = {
                    "schema": [{"guid": k, "name": k, "type": "integer" if k == "amount" else "string"} for k in columns],
                    "rows": sample,
                }
                start = len(site.calls)
                result = site.invoke("dataset_preview", dataset_id="dataset", workbook_id="book", columns=columns,
                                     filters=filters, params=params, limit=4)
                assert result["ok"] and result["complete"] and result["rows"] == sample, result
                assert [m for m, _ in site.calls[start:]] == ["getDataset", "getDatasetData"]
                request = site.calls[-1][1]
                assert request["columns"] == columns and request["filters"] == filters
                assert request.get("params", []) == params and request["workbookId"] == "book"
                warning, = optional(result)
                assert warning["right_reference"] == usage and warning["sql_verified"] is False


def test_minimal_fields_only_preview_has_no_extra_metadata_reads(conditional):
    site, _ = conditional
    start = len(site.calls)
    site.routes["getDatasetData"] = {"schema": [{"guid": "fk", "name": "Code", "type": "string"}], "rows": [["01"]]}
    result = site.invoke("dataset_preview", dataset_id="dataset", columns=["fk"], fields=[{"guid": "fk"}], limit=2)
    assert result["ok"] and not optional(result), result
    assert [m for m, _ in site.calls[start:]] == ["getDatasetData"]
