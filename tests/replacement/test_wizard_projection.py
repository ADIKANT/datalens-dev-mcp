"""Native selectors and charts keep one Dataset and resolve the same public GUIDs."""

from copy import deepcopy
from pathlib import Path

import pytest
from test_enterprise_dataset_join import _create, _revision_routes, _validate_join

from datalens_dev_mcp.authoring.artifacts import resolve_artifact
from datalens_dev_mcp.authoring.validation import validate_drafts

SQL = """SELECT
  f.units AS units,
  CAST(ifNull(nullIf(toString(a.area_value), ''), 'Unknown') AS Nullable(String)) AS area,
  CAST(ifNull(nullIf(toString(o.owner_value), ''), 'Other') AS Nullable(String)) AS owner
FROM demo.sales AS f
LEFT JOIN (SELECT toString(code) AS k, if(uniqUpTo(1)(label)=1, any(label), NULL) AS area_value
           FROM demo.areas GROUP BY toString(code)) AS a ON toString(f.area_id)=a.k
LEFT JOIN (SELECT toString(code) AS ref, if(uniqUpTo(1)(name)=1, any(name), NULL) AS owner_value
           FROM demo.owners GROUP BY toString(code)) AS o ON toString(f.owner_id)=o.ref
WHERE f.day >= toDate('{{start_day}}')"""


def draft(sql=SQL):
    return {
        "object_type": "dataset",
        "name": "Sales",
        "client_ref": "sales",
        "dataset": {
            "connection_id": "connection",
            "template_enabled": True,
            "source": {"alias": "facts", "source_type": "CH_SUBSELECT", "parameters": {"manual": True, "subsql": sql}},
            "parameters": [
                {
                    "name": "start_day",
                    "guid": "start",
                    "type": "date",
                    "default": "2024-02-29",
                    "template_enabled": True,
                }
            ],
            "fields": [
                {
                    "guid": "units",
                    "title": "Units",
                    "source": "units",
                    "kind": "measure",
                    "cast": "integer",
                    "aggregation": "sum",
                },
                {"guid": "a", "title": "Area", "source": "area", "kind": "dimension", "cast": "string"},
                {"guid": "b", "title": "Owner", "source": "owner", "kind": "dimension", "cast": "string"},
                {
                    "guid": "caption",
                    "title": "Caption",
                    "kind": "dimension",
                    "cast": "string",
                    "formula": 'IFNULL([Area], "N/A")',
                },
            ],
        },
    }


def prepare(folder, original, **kwargs):
    previous = deepcopy(original)
    result = validate_drafts(
        [original], installation="enterprise", project_selectors=True, output_dir=str(folder), **kwargs
    )
    assert result["ok"] and result["provider_writes"] == 0, result["items"][0]["errors"]
    assert previous == original
    (item,) = result["items"]
    return item


def projected(folder, original, **kwargs):
    item = prepare(folder, original, **kwargs)
    assert item["selector_projection"]["status"] == "projected"
    assert "wizard_projection" in item["checks"]
    assert any(v["code"] == "optional_join_unverified" for v in item["warnings"])
    ref = item["draft_reference"]
    assert Path(ref["artifact_path"]).is_relative_to(folder)
    result = resolve_artifact(ref)
    assert validate_drafts([result], installation="enterprise")["ok"]
    return result


def test_wizard_option_cost_is_paid_by_the_affected_fields_only(tmp_path):
    source = draft()
    plain = validate_drafts([source], installation="enterprise")["items"][0]
    assert plain["status"] == "valid" and "draft_reference" not in plain
    result = projected(tmp_path, source)
    spec = result["dataset"]
    assert spec["parameters"] == source["dataset"]["parameters"] and spec["template_enabled"]
    assert "source" not in spec and len(spec["sources"]) == 3
    tables = {s["alias"]: s["parameters"]["subsql"] for s in spec["sources"]}
    assert "JOIN" not in tables["facts"] and "WHERE f.day >= toDate('{{start_day}}')" in tables["facts"]
    assert {"demo.areas", "demo.owners"} == {
        next(n for n in ("demo.areas", "demo.owners") if n in sql) for name, sql in tables.items() if name != "facts"
    }
    assert len(spec["relations"]) == 2
    for edge in spec["relations"]:
        assert edge["left"] == "facts" and edge["join_type"] == "left" and edge["required"] is False
        (condition,) = edge["conditions"]
        assert condition["left"] in tables["facts"] and condition["right"] in tables[edge["right"]]
    fields = {v["guid"]: v for v in spec["fields"] if not v.get("hidden")}
    assert set(fields) == {"units", "a", "b", "caption"}
    assert fields["units"] == dict(source["dataset"]["fields"][0], source_alias="facts")
    assert fields["caption"] == source["dataset"]["fields"][-1]
    for key in ("a", "b"):
        assert fields[key]["formula"].startswith("IFNULL(") and "source" not in fields[key]
    assert prepare(tmp_path, result)["selector_projection"]["status"] == "unchanged"


def test_each_relation_reaches_the_sdk_and_saved_dataset(wire, tmp_path):
    data = projected(tmp_path, draft())
    # The stub provider verifies the native graph independently of the draft.
    revisions, _ = _revision_routes(wire, data)
    result = _create(wire, data)
    assert result["ok"], result
    state = revisions["first"]
    avatars = {row["id"]: row for row in state["source_avatars"]}
    (root,) = [a for a in avatars.values() if a["is_root"]]
    assert root["title"] == "facts"
    assert {r["right_avatar_id"] for r in state["avatar_relations"]} == set(avatars) - {root["id"]}
    assert all(e["left_avatar_id"] == root["id"] and e["required"] is False for e in state["avatar_relations"])
    assert {f["guid"] for f in state["result_schema"] if not f.get("hidden")} == {"a", "b", "units", "start", "caption"}


@pytest.mark.parametrize(
    "sql",
    [
        SQL.replace("LEFT JOIN", "INNER JOIN"),
        SQL.replace("GROUP BY toString(code)", "GROUP BY toString(code), changed"),
        SQL + " AND area_value != owner_value",
        SQL + " AND f.units > 0 LIMIT 3",
        SQL.replace("any(label)", "rand()").replace("any(name)", "now()"),
        SQL + " UNION DISTINCT " + SQL,
    ],
)
def test_unsafe_removal_never_creates_an_artifact(tmp_path, sql):
    item = prepare(tmp_path, draft(sql))
    assert item["selector_projection"]["status"] == "unchanged"
    assert "draft_reference" not in item and not list(tmp_path.iterdir())


def test_lookup_choices_are_scoped_to_the_connection_and_column_types(tmp_path):
    raw = SQL.replace("toString(f.area_id)", "f.area_id").replace("toString(code) AS k", "code AS k")
    raw = raw.replace("GROUP BY toString(code)) AS a", "GROUP BY code) AS a")
    tables = {
        "demo.sales": {"area_id": "Nullable(Decimal(20, 4))", "owner_id": "String", "units": "Int32", "day": "Date"},
        "demo.areas": {"code": "Decimal(38, 0)", "label": "String"},
    }
    natural = projected(tmp_path, draft(raw), clickhouse_columns={"elsewhere": tables})["dataset"]
    assert len(natural["relations"]) == 1 and "demo.areas" in natural["sources"][0]["parameters"]["subsql"]
    typed = projected(tmp_path, draft(raw), clickhouse_columns={"connection": tables})["dataset"]
    assert len(typed["relations"]) == 2
    facts = typed["sources"][0]["parameters"]["subsql"]
    assert "f.area_id = toDecimal128(f.area_id, 0)" in facts and "JOIN" not in facts
    tables["demo.sales"]["area_id"] = "Float64"
    unknown = projected(tmp_path, draft(raw), clickhouse_columns={"connection": tables})["dataset"]
    assert unknown == natural


def native():
    spec = draft()["dataset"]
    fields = [
        {
            "guid": f["guid"],
            "title": f["title"],
            "type": f["kind"].upper(),
            "data_type": f["cast"],
            "cast": f["cast"],
            "calc_mode": "direct",
            "avatar_id": "base",
            "source": f["source"],
            "aggregation": f.get("aggregation", "none"),
            "hidden": False,
        }
        for f in spec["fields"]
        if "source" in f
    ]
    source = {
        **spec["source"],
        "id": "main",
        "title": "Facts",
        "connection_id": "connection",
        "parameter_hash": "old",
        "raw_schema": [{"name": f["source"]} for f in fields],
    }
    source.pop("alias")
    return {
        "object_type": "dataset",
        "name": "Copy",
        "client_ref": "copy",
        "snapshot": {
            "id": "template",
            "dataset": {
                "sources": [source],
                "result_schema": fields,
                "avatar_relations": [],
                "source_avatars": [{"id": "base", "title": "Facts", "source_id": "main", "is_root": True}],
                "data_export_forbidden": True,
                "rls": {},
                "rls2": {},
            },
        },
    }


def test_snapshot_preserves_visible_fields_and_creates_exact_dependency_edges(tmp_path):
    original = native()
    result = projected(tmp_path, original)
    assert result == projected(tmp_path, original)
    before = original["snapshot"]["dataset"]
    ds = result["snapshot"]["dataset"]
    assert ds["data_export_forbidden"] is True and ds["rls"] == ds["rls2"] == {}
    assert all(s["connection_id"] == "connection" and "parameter_hash" not in s for s in ds["sources"])
    assert {s["id"] for s in ds["sources"]} == {v["source_id"] for v in ds["source_avatars"]}
    assert ds["source_avatars"][0] == before["source_avatars"][0]
    assert all(r["required"] is False and r["left_avatar_id"] == "base" for r in ds["avatar_relations"])
    view = {f["guid"]: f for f in ds["result_schema"]}
    assert [f["guid"] for f in view.values() if not f["hidden"]] == ["units", "a", "b"]
    assert view["units"] == before["result_schema"][0]
    edges = ds["result_schema_aux"]["inter_dependencies"]["deps"]
    assert {v["dep_field_id"] for v in edges} == {"a", "b"}
    for edge in edges:
        visible = view[edge["dep_field_id"]]
        assert visible["calc_mode"] == "formula" and visible["avatar_id"] is None
        a, b = edge["ref_field_ids"]
        assert visible["guid_formula"] == f"IFNULL([{a}], [{b}])" and view[a]["hidden"] and view[b]["hidden"]
        assert view[a]["avatar_id"] != "base" and view[b]["avatar_id"] == "base"


@pytest.mark.parametrize(
    ("key", "rule"),
    [
        ("rls", {"a": "rule"}),
        ("rls2", {"a": ["rule"]}),
        ("obligatory_filters", [{"field": "a"}]),
        ("extract", {"mode": "full"}),
        ("query_settings", {"limit": 1}),
    ],
)
def test_protected_imports_and_extracts_remain_untouched(tmp_path, key, rule):
    original = native()
    original["snapshot"]["dataset"][key] = rule
    item = prepare(tmp_path, original)
    assert item["selector_projection"]["status"] == "unchanged" and "draft_reference" not in item


def test_partial_lift_preserves_filter_and_all_union_arms(tmp_path):
    left = SQL + " AND a.area_value != 'Closed'"
    right = SQL.replace("demo.owners", "demo.agents")
    source = draft(f"({left})\nUNION ALL\n({right})")
    spec = projected(tmp_path, source)["dataset"]
    fact, *others = [s["parameters"]["subsql"] for s in spec["sources"]]
    assert fact.count("FROM demo.areas") == 1 and fact.count("UNION ALL") == 1
    assert "a.area_value != 'Closed'" in fact
    assert "CAST(NULL AS Nullable(String))" in fact
    assert len(others) == 2
    (lookup,) = [text for text in others if "demo.owners" in text]
    assert "demo.agents" in lookup and "UNION ALL" in lookup
    for branch in ("'0|'", "'1|'"):
        assert branch in fact and branch in lookup


def test_missing_or_changed_secondary_source_fails_before_creation(wire, tmp_path):
    data = projected(tmp_path, draft())

    def drop_edge(body):
        reply = _validate_join(body)
        reply["dataset"]["avatar_relations"].pop()
        return reply

    assert not _create(wire, data, drop_edge)["ok"]
    assert "createDataset" not in dict(wire.calls)


def test_multiple_parents_overlapping_children_and_disconnected_sources_are_rejected(tmp_path):
    data = projected(tmp_path, draft())
    for key, other in (("left", "right"), ("right", "right"), ("right", "left")):
        bad = deepcopy(data)
        a, b = bad["dataset"]["relations"]
        b[key] = a[other]
        result = validate_drafts([bad], installation="enterprise")
        assert not result["ok"]
        assert "dataset_relation_alias_invalid" in {e["code"] for e in result["items"][0]["errors"]}


def test_chained_mapping_keeps_measure_gate_and_disambiguates_missing_codes(tmp_path):
    source = draft("""SELECT
    CAST(if(a.active = 'Y' AND m.status != 0, toFloat64(f.units), NULL) AS Nullable(Float64)) AS units,
    CAST(ifNull(nullIf(toString(a.description), ''), 'n/a') AS Nullable(String)) AS area,
    f.owner AS owner
    FROM demo.sales AS f
    LEFT JOIN (
      SELECT code AS id, if(uniqUpTo(1)(zone)=1, any(zone), NULL) AS territory,
             if(uniqUpTo(1)(ok)=1, any(ok), NULL) AS status FROM demo.mapping GROUP BY code
    ) AS m ON f.area_id = m.id
    LEFT JOIN (
      SELECT code AS k, if(uniqUpTo(1)(label)=1, any(label), NULL) AS description,
             if(uniqUpTo(1)(enabled)=1, any(enabled), NULL) AS active FROM demo.areas GROUP BY code
    ) AS a ON m.territory = a.k""")
    source["dataset"]["fields"][0] = {
        "guid": "units",
        "title": "Units",
        "kind": "dimension",
        "source": "units",
        "cast": "float",
    }
    schema = {
        "connection": {
            "demo.sales": {"area_id": "String", "units": "UInt64", "owner": "String"},
            "demo.mapping": {"code": "Nullable(String)", "zone": "String", "ok": "UInt8"},
            "demo.areas": {"code": "String", "label": "String", "enabled": "String"},
        }
    }
    ds = projected(tmp_path, source, clickhouse_columns=schema)["dataset"]
    left, right = [s["parameters"]["subsql"] for s in ds["sources"]]
    assert "toFloat64(f.units)" in left and "JOIN" not in left and "demo.mapping" in right
    assert "m.territory = a.k" in right and "a.active = 'Y'" in right and "m.status" in right
    assert ds["fields"][0]["formula"].endswith("], NULL)")
    schema["connection"]["demo.mapping"]["zone"] = "Float64"
    assert "draft_reference" not in prepare(tmp_path, source, clickhouse_columns=schema)
    schema["connection"]["demo.mapping"]["zone"] = "String"
    schema["connection"]["demo.sales"]["units"] = "String"
    assert "draft_reference" not in prepare(tmp_path, source, clickhouse_columns=schema)


def composite_cte():
    text = """SELECT f.units AS units, f.short_name AS area, f.owner AS owner FROM (
      WITH toUInt32(1) AS zone, areas AS (
        SELECT toString(country) AS k1, toString(code) AS k2,
          if(uniqExact(trim(toString(name)))=1, min(trim(toString(name))), 'n/a') AS label
        FROM demo.areas WHERE enabled=zone GROUP BY k1, k2)
      SELECT s.units AS units, ifNull(trim(toString(coalesce(nullIf(a.label, ''), s.code))), '') AS short_name,
             s.owner AS owner
      FROM demo.sales AS s LEFT JOIN areas AS a ON toString(s.country)=a.k1 AND toString(s.code)=a.k2
      WHERE s.day = toDate('{{start_day}}')
      UNION ALL
      SELECT h.units AS units, h.code AS short_name, h.owner AS owner FROM demo.history AS h
    ) AS f"""
    schema = {
        "connection": {"demo.areas": {"country": "Int32", "code": "String", "name": "String", "enabled": "UInt32"}}
    }
    return text, schema


def test_composite_cte_is_optional_without_concatenating_nullable_identifiers(tmp_path):
    text, schema = composite_cte()
    ds = projected(tmp_path, draft(text), clickhouse_columns=schema)["dataset"]
    (relation,) = ds["relations"]
    assert len(relation["conditions"]) == 2
    left, right = [s["parameters"]["subsql"] for s in ds["sources"]]
    assert "LEFT JOIN areas" not in left and "s.code" in left and "h.code AS short_name" in left
    assert "WHERE enabled=zone" in right and "toUInt32(1)" in right and "a.label" in right
    assert "demo.areas" not in left and "toUInt32(1) AS zone" in left
    assert "uniqExact(trim(toString(name)))" in right and "'n/a'" in right
    partial = text.replace(" AND toString(s.code)=a.k2", "")
    assert "draft_reference" not in prepare(tmp_path, draft(partial), clickhouse_columns=schema)
    captured = text.replace("f.owner AS owner", "concat(area, f.owner) AS owner")
    assert "draft_reference" not in prepare(tmp_path, draft(captured), clickhouse_columns=schema)


def test_move_only_the_last_reference_and_retain_unproven_distincts(tmp_path):
    text, schema = composite_cte()
    shared = text.replace("h.code AS short_name", "b.label AS short_name").replace(
        "demo.history AS h", "demo.history AS h LEFT JOIN areas AS b ON toString(h.country)=b.k1 AND toString(h.code)=b.k2"
    )
    ds = projected(tmp_path / "shared", draft(shared), clickhouse_columns=schema)["dataset"]
    left, right = [s["parameters"]["subsql"] for s in ds["sources"]]
    assert "LEFT JOIN areas AS b" in left and "LEFT JOIN areas AS a" not in left
    assert all("demo.areas" in q and "uniqExact(trim(toString(name)))" in q for q in (left, right))

    # SQL without a verified physical label type can still move the lookup.
    schema["connection"]["demo.areas"].pop("name")
    alone = text.replace("toUInt32(1) AS zone, ", "").replace("enabled=zone", "enabled=1")
    ds = projected(tmp_path / "alone", draft(alone), clickhouse_columns=schema)["dataset"]
    left, right = [s["parameters"]["subsql"] for s in ds["sources"]]
    assert "WITH" not in left and "demo.areas" not in left
    assert "uniqExact(trim(toString(name)))=1" in right and "WHERE enabled=1" in right


def test_later_union_arms_share_only_equivalent_composite_lookups(tmp_path):
    text, schema = composite_cte()
    prefix, body = text.split("SELECT s.units", 1)
    current, history = body.split("UNION ALL")
    current = "SELECT s.units" + current
    history, suffix = history.split(") AS f")
    archive = current.replace("demo.sales", "demo.archive").replace("s.", "h.").replace(" AS s ", " AS h ")
    # The leading arm is direct. Both later arms use the same dictionary but different fallbacks.
    archive = archive.replace("''), h.code", "''), 'Archived'").replace("areas AS a", "areas AS b").replace("a.", "b.")
    sql = f"{prefix}{history} UNION ALL {current} UNION ALL {archive}) AS f{suffix}"
    item = prepare(tmp_path, draft(sql), clickhouse_columns=schema)
    assert item["selector_projection"]["fact_joins_removed"] == 2
    doc = resolve_artifact(item["draft_reference"])
    ds = doc["dataset"]
    assert validate_drafts([doc], installation="enterprise")["ok"]
    fact, labels = [s["parameters"]["subsql"] for s in ds["sources"]]
    assert "JOIN" not in fact and "demo.areas" not in fact
    assert labels.count("demo.areas") == 1 and "UNION" not in labels
    first, second, last = fact.split("UNION ALL")
    assert first.count("CAST(NULL AS Nullable(String))") == 2 and "h.code AS short_name" in first
    assert "s.code" in second and "s.country" in second and "'Archived'" in last and "h.country" in last
    assert fact.count("toDate('{{start_day}}')") == 2
    (relation,) = ds["relations"]
    assert not relation["required"] and len(relation["conditions"]) == 2
    # A filter on the last arm still needs its own join and its CTE definition.
    filtered = sql.replace("WHERE h.day", "WHERE b.label != 'skip' AND h.day")
    checked = prepare(tmp_path, draft(filtered), clickhouse_columns=schema)
    assert checked["selector_projection"]["fact_joins_removed"] == 1
    root = resolve_artifact(checked["draft_reference"])["dataset"]["sources"][0]["parameters"]["subsql"]
    assert root.count("LEFT JOIN areas") == 1 and "demo.areas" in root and "WHERE b.label" in root
    # Reusing the same output is unsafe when the last join maps keys in a different order.
    swapped = sql.replace("h.country)=b.k1", "h.country)=b.k2").replace("h.code)=b.k2", "h.code)=b.k1")
    kept = projected(tmp_path / "swapped", draft(swapped), clickhouse_columns=schema)["dataset"]
    root = kept["sources"][0]["parameters"]["subsql"]
    assert "LEFT JOIN areas AS b" in root and "LEFT JOIN areas AS a" not in root


def test_local_cte_in_another_arm_cannot_be_replaced_with_the_outer_dictionary(tmp_path):
    text, schema = composite_cte()
    prefix = text.split("SELECT s.units")[0]
    first = "SELECT s.units" + text.split("SELECT s.units")[1].split("UNION ALL")[0]
    original = prefix + first + "UNION ALL " + prefix.split("FROM (")[1].replace("enabled=zone", "enabled=2") + first + ") AS f"
    ds = projected(tmp_path, draft(original), clickhouse_columns=schema)["dataset"]
    fact, labels = [s["parameters"]["subsql"] for s in ds["sources"]]
    assert fact.count("LEFT JOIN areas") == 1 and "enabled=2" in fact
    assert "enabled=zone" in labels and "enabled=2" not in labels


def test_plain_uppercase_keys_require_string_evidence_on_both_sides(tmp_path):
    text, schema = composite_cte()
    for col in ("code", "country"):
        for prefix in ("s.", ""):
            text = text.replace(f"toString({prefix}{col})", f"upper({prefix}{col})")
    text = text.replace("trim(toString(name))", "name")
    tables = schema["connection"]
    tables["demo.areas"]["country"] = "Nullable(String)"
    tables["demo.sales"] = {"country": "String", "code": "Nullable(String)", "owner": "String",
                            "units": "Int32", "day": "Date"}
    ds = projected(tmp_path, draft(text), clickhouse_columns=schema)["dataset"]
    root, labels = [s["parameters"]["subsql"] for s in ds["sources"]]
    assert "upper(s.country)" in root.lower() and "upper(code)" in labels.lower()
    assert "uniqExact(name)" in labels and "JOIN" not in root
    for table in ("demo.sales", "demo.areas"):
        unknown = deepcopy(schema)
        unknown["connection"][table]["country"] = "FixedString(4)"
        assert "draft_reference" not in prepare(tmp_path, draft(text), clickhouse_columns=unknown)


def test_exact_label_check_has_a_separate_candidate_only_with_string_evidence(tmp_path):
    text, schema = composite_cte()
    original = draft(text)
    item = prepare(tmp_path, original, prepare_queries=True, clickhouse_columns=schema)
    baseline = resolve_artifact(item["draft_reference"])
    alternative = resolve_artifact(item["trial_reference"])
    regular, trial = [obj["dataset"]["sources"][1]["parameters"] for obj in (baseline, alternative)]
    label = "trim(toString(name))"
    assert f"uniqExact({label})=1" in regular["subsql"]
    assert trial["subsql"] == regular["subsql"].replace(f"uniqExact({label})=1", f"min({label})=max({label})")
    assert item["selector_projection"]["single_label_checks"] == 1
    assert "wizard_label_trial" in {warning["code"] for warning in item["warnings"]}
    assert validate_drafts([alternative], installation="enterprise")["ok"]
    trial["subsql"] = regular["subsql"]
    assert baseline == alternative
    assert "trial_reference" not in prepare(tmp_path, original, clickhouse_columns=schema)
    schema["connection"]["demo.areas"]["name"] = "Float64"
    unknown = prepare(tmp_path, original, prepare_queries=True, clickhouse_columns=schema)
    assert "draft_reference" in unknown and "trial_reference" not in unknown


def test_alias_shadowing_and_physical_columns_keep_nonunique_groups_in_place(tmp_path):
    expr = SQL.replace("GROUP BY toString(code)", "GROUP BY k", 1)
    schema = {"connection": {"demo.areas": {"code": "String", "k": "Int32", "label": "String"}}}
    ds = projected(tmp_path, draft(expr), clickhouse_columns=schema)["dataset"]
    assert "demo.areas" in ds["sources"][0]["parameters"]["subsql"]
    assert len(ds["relations"]) == 1
    with pytest.raises(ValueError, match="project_selectors"):
        validate_drafts([draft()], clickhouse_columns=schema)


@pytest.mark.parametrize(
    "text",
    [
        SQL.replace("a.area_value", "a.k").replace("o.owner_value", "o.ref"),
        SQL.replace("f.units AS units", "length(tuple(*)) AS units"),
        "WITH areas AS (SELECT code, label FROM demo.areas WHERE enabled), "
        "owners AS (SELECT code, name FROM demo.owners WHERE enabled) "
        + SQL.replace("demo.areas", "areas").replace("demo.owners", "owners"),
        "WITH 'Constant' AS label, 'Constant' AS name " + SQL,
        SQL.replace("f.area_id", "f.area_id + 1").replace("f.owner_id", "f.owner_id + 1"),
    ],
)
def test_captured_inputs_and_nullable_key_defaults_stay_in_place(tmp_path, text):
    item = prepare(tmp_path, draft(text))
    assert "draft_reference" not in item
    assert item["selector_projection"]["status"] == "unchanged"


def test_dropping_only_one_of_several_lookups_still_checks_hidden_dependencies(tmp_path):
    from datalens_dev_mcp.api.errors import InputContractError
    from datalens_dev_mcp.dataset.sources import check_join_edit

    before = projected(tmp_path, native())["snapshot"]["dataset"]
    state = deepcopy(before)
    avatar = state["source_avatars"].pop()
    state["sources"].pop()
    state["avatar_relations"].pop()
    fields = [v for v in state["result_schema"] if v.get("avatar_id") != avatar["id"]]
    state["result_schema"] = fields
    with pytest.raises(InputContractError, match="formula still uses"):
        check_join_edit(before, state)
    fields[:] = [f for f in fields if f["guid"] != "b"]
    with pytest.raises(InputContractError, match="still references"):
        check_join_edit(before, state)
    state["result_schema_aux"]["inter_dependencies"]["deps"].pop()
    check_join_edit(before, state)
