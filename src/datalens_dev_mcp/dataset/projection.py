"""Generate a private, optional Wizard candidate without changing its Dataset consumers."""

from __future__ import annotations

from copy import deepcopy
from uuid import NAMESPACE_OID, uuid5

from sqlglot.errors import SqlglotError

from datalens_dev_mcp.authoring.selector_sql import Unsupported, require
from datalens_dev_mcp.dataset.lookup_sql import split_lookups


def _check_source(row):
    require(
        row["source_type"] == "CH_SUBSELECT"
        and set(row["parameters"]) <= {"manual", "subsql"}
        and row["parameters"].get("manual", True) is True
    )
    return row["parameters"]["subsql"]


def _snapshot_source(dataset):
    """Only single-root imports without row policies, extracts or mandatory filters."""
    require(
        not any(
            v
            for k, v in dataset.items()
            if k.startswith("rls") or k in {"obligatory_filters", "avatar_relations", "query_settings"}
        )
    )
    require(
        (dataset.get("extract") or {}).get("mode", "disabled") == "disabled"
        and (dataset.get("cache_invalidation_source") or {}).get("mode", "off") == "off"
        and not (dataset.get("component_errors") or {}).get("items")
    )
    (source,) = dataset["sources"]
    (root,) = dataset["source_avatars"]
    require(
        root["is_root"] is True
        and root["source_id"] == source["id"]
        and source["connection_id"]
        and all(
            not v.get("virtual") and v.get("valid", True) and v.get("managed_by", "user") == "user"
            for v in (source, root)
        )
    )
    require(all(f.get("avatar_id") == root["id"] for f in dataset["result_schema"] if f["calc_mode"] == "direct"))
    return source


def _raw(name, kind="string"):
    return {
        "name": name,
        "title": name,
        "description": "",
        "lock_aggregation": False,
        "has_auto_aggregation": False,
        "nullable": True,
        "user_type": kind,
        "native_type": {
            "name": kind,
            "nullable": True,
            "lowcardinality": False,
            "native_type_class_name": "clickhouse_native_type",
        },
    }


def _native_sources(ds, source, plan):
    (avatar,) = ds["source_avatars"]
    root = avatar["id"]
    raw = source["raw_schema"]
    original = {c["name"] for c in raw}
    require(len(original) == len(raw))
    source.pop("parameter_hash", None)
    bindings = [root]
    for lookup in plan.lookups:
        key = lookup.key
        require(original.isdisjoint(lookup.keys) and set(lookup.labels + lookup.flags) <= original)
        raw.extend(_raw(k) for k in lookup.keys)
        ids = [str(uuid5(NAMESPACE_OID, f"{root}/{key}/{part}")) for part in ("source", "avatar", "relation")]
        source_id, right, relation_id = ids
        require(root not in ids and source["id"] not in ids and key not in {source["title"], avatar["title"]})
        ds["sources"].append(
            {
                "id": source_id,
                "title": key,
                "connection_id": source["connection_id"],
                "source_type": "CH_SUBSELECT",
                "parameters": {"subsql": lookup.query, "manual": True},
                "virtual": False,
                "managed_by": "user",
                "index_info_set": None,
                "error": None,
                "raw_schema": [_raw(c) for c in [*lookup.keys, *lookup.labels, *lookup.flags]],
                "valid": True,
            }
        )
        ds["source_avatars"].append(dict(avatar, title=key, source_id=source_id, id=right, is_root=False))
        conditions = []
        for name in lookup.keys:
            condition = {"source": name, "calc_mode": "direct"}
            conditions.append({"type": "binary", "operator": "eq", "left": condition, "right": condition.copy()})
        ds["avatar_relations"].append(
            {
                "id": relation_id,
                "left_avatar_id": root,
                "right_avatar_id": right,
                "join_type": "left",
                "managed_by": "user",
                "required": False,
                "virtual": False,
                "conditions": conditions,
            }
        )
        bindings.append(right)
    return bindings


def _typed_sources(ds, source, plan):
    ds.pop("source")
    root = source["alias"]
    ds["sources"] = [source]
    ds["relations"] = []
    for lookup in plan.lookups:
        key = lookup.key
        ds["sources"].append(
            {"alias": key, "source_type": "CH_SUBSELECT", "parameters": {"subsql": lookup.query, "manual": True}}
        )
        ds["relations"].append(
            {
                "left": root,
                "right": key,
                "join_type": "left",
                "required": False,
                "conditions": [{"left": k, "right": k, "operator": "eq"} for k in lookup.keys],
            }
        )
    for field in ds["fields"]:
        if field.get("formula") is None:
            field["source_alias"] = root
    return [row["alias"] for row in ds["sources"]]


def _bind_fields(ds, plan, bindings, native, groups, dates):
    fields = ds["result_schema" if native else "fields"]
    direct = {}
    taken = set()
    for f in fields:
        taken.update([f["guid"].casefold(), (f.get("title") or f["name"]).casefold()])
        if f.get("source"):
            direct.setdefault(f["source"], []).append(f)
    for par in ds.get("parameters", []):
        taken.update([par["guid"].casefold(), par["name"].casefold()])
    helpers = {}
    if native:
        deps = ds.setdefault("result_schema_aux", {}).setdefault("inter_dependencies", {}).setdefault("deps", [])

    def helper(binding, name, kind):
        key = binding, name, kind
        if key in helpers:
            return helpers[key]
        guid = f"dl_input_{len(helpers) + 1}"
        require(guid not in taken)
        taken.add(guid)
        helpers[key] = guid
        raw = {"guid": guid, "title": guid, "source": name, "cast": kind, "hidden": True}
        if native:
            raw.update(
                avatar_id=binding,
                type="DIMENSION",
                calc_mode="direct",
                aggregation="none",
                valid=True,
                virtual=False,
                managed_by="user",
                initial_data_type=kind,
                data_type=kind,
                autoaggregated=False,
                has_auto_aggregation=False,
                lock_aggregation=False,
                aggregation_locked=False,
                ui_settings="",
                description="",
                formula="",
                guid_formula="",
                value_constraint=None,
                default_value=None,
            )
        else:
            raw.update(source_alias=binding, kind="dimension")
        fields.append(raw)
        return guid

    root = bindings[0]
    replacements = {}
    for name, references in dates.items():
        field = helper(root, name, "date")
        for reference in references:
            replacements[reference] = f"[{field}]"
    for binding, lookup in zip(bindings[1:], plan.lookups, strict=True):
        for name in lookup.labels + lookup.flags:
            # A flag gates a numeric or string fact. Ordinary labels restore
            # the original arm's fallback on a missing or unmatched key.
            flag = name in lookup.flags
            if name in groups:
                remote = helper(binding, name, "string")
                local = helper(root, name, "string")
                group = groups[name]
                for formula in group.formulas:
                    replacements[formula] = group.bind(remote, local)
                continue
            (original,) = direct[name]
            kind = original.get("cast", "string")
            require(
                (original.get("kind") or original["type"]).lower() == "dimension"
                and original.get("aggregation", "none") == "none"
                and not original.get("formula")
                and (kind == "string" or (flag and kind == "float"))
            )
            remote = helper(binding, name, "string")
            local = helper(root, name if flag else plan.defaults[name], kind)
            calc = f"IF([{remote}] = '1', [{local}], NULL)" if flag else f"IFNULL([{remote}], [{local}])"
            original["formula"] = calc
            if native:
                require(original["calc_mode"] == "direct" and original["data_type"] == kind)
                original.update(
                    calc_mode="formula", guid_formula=calc, source="", avatar_id=None, aggregation_locked=True
                )
                deps.append({"dep_field_id": original["guid"], "ref_field_ids": [remote, local]})
            else:
                original.pop("source")
                original.pop("source_alias")
    if not native:
        for f in fields:
            if f.get("kind") == "dimension" and f.get("cast") == "string" and f.get("formula") in replacements:
                f["formula"] = replacements[f["formula"]]
    return len(helpers), replacements


def project_dataset(draft, schema, report, *, domains=None, formulas=(), charts=()):
    """Return a separate candidate only for recognized and independently testable contracts."""
    report.update(status="unchanged", reason="unsupported_contract")
    try:
        native = "snapshot" in draft
        require(native != ("dataset" in draft) and "recipe_id" not in draft)
        candidate = deepcopy(draft)
        ds = candidate["snapshot"]["dataset"] if native else candidate["dataset"]
        if native and any(v for k, v in ds.items() if k.startswith("rls") or k == "obligatory_filters"):
            report.update(reason="protected_dataset")
            return None
        source = _snapshot_source(ds) if native else ds["source"]
        connection = source["connection_id"] if native else ds["connection_id"]
        statement = _check_source(source)
        report.update(reason="no_proven_lookup")
        plan = split_lookups(statement, schema.get(connection, {}))
        report.update(reason="unsupported_field_binding")
        groups, dates = {}, {}
        if domains:
            from datalens_dev_mcp.dataset.grouping import choose_groups

            lookup_only_bytes = len(plan.query.encode("utf-8"))
            if not native:
                formulas = {f["formula"] for f in ds["fields"] if f.get("formula")
                            and f.get("kind") == "dimension" and f.get("cast") == "string"}
            groups, dates = choose_groups(ds, native, plan, domains, formulas, charts)
            if native:
                source["raw_schema"].extend(_raw(name) for name in groups)
                source["raw_schema"].extend(_raw(name, "date") for name in dates)
        source["parameters"]["subsql"] = plan.query
        bindings = (_native_sources if native else _typed_sources)(ds, source, plan)
        helpers, replacements = _bind_fields(ds, plan, bindings, native, groups, dates)
        if plan.retained_key_joins:
            report["retained_key_joins"] = plan.retained_key_joins
        if groups or dates:
            # Even a list which skips all optional joins still embeds the root.
            # This measures the template, not the executed query or its latency.
            report["shared_root"] = {
                "lookup_only_bytes": lookup_only_bytes,
                "prepared_bytes": len(plan.query.encode("utf-8")),
            }
        report.update(
            optional_relations=len(plan.lookups),
            fact_joins_removed=plan.removed,
            projected_fields=sum(len(v.labels) + len(v.flags) for v in plan.lookups),
            hidden_fields_added=helpers,
        )
        return candidate, replacements, len(groups), len(dates) // 2
    except (
        Unsupported,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        OverflowError,
        RecursionError,
        StopIteration,
        SqlglotError,
    ):
        return None
