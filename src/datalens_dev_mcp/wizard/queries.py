"""Reviewable Wizard query candidates. Never change an exact-copy request in place."""

from __future__ import annotations

from copy import deepcopy

from datalens_dev_mcp.dataset.contracts import changes_group_scope, field_dependencies


def matching_charts(source, drafts, items):
    """A single import with its full original schema. Never link by title or field overlap."""
    if "snapshot" not in source or sum(i["object_type"] == "dataset" for i in items) != 1:
        return []
    fields = source["snapshot"]["dataset"]["result_schema"]
    charts = [(d, i) for d, i in zip(drafts, items, strict=True) if i["object_type"] == "wizard_chart"]
    ids = []
    for d, item in charts:
        if item["status"] != "valid" or d.get("dataset_fields") != fields:
            return []
        local = d["wizard"].get("local_fields", [])
        titles = [(f.get("title") or "").casefold() for f in fields + local]
        if len(titles) != len(set(titles)) or any(t.startswith("dl_input_") for t in titles):
            return []
        target = d["wizard"]["dataset_id"]
        if isinstance(target, dict) and target != {"$object_ref": source["client_ref"]}:
            return []
        if target not in ids:
            ids.append(target)
    return charts if len(ids) == 1 else []


def grouping_formulas(charts):
    return {
        f["formula"]
        for d, _ in charts
        for f in d["wizard"].get("local_fields", ())
        if f.get("type") == "DIMENSION" and f.get("data_type") == "string" and f.get("formula")
    }


def _values(data):
    if isinstance(data, str):
        yield data
    elif isinstance(data, list):
        for value in data:
            yield from _values(value)
    elif isinstance(data, dict):
        for key, value in data.items():
            yield key
            yield from _values(value)


def _trim(spec, dataset):
    source = spec.get("expected_sources")
    if not source or not source.get("updates") or not isinstance(spec.get("dataset_id"), str):
        return 0
    # Every local calculation participates, including hidden ranks, LODs and
    # nested filters. Preserve parameters used only by source SQL or controls.
    local = spec.get("local_fields", [])
    schema = dataset + local
    fields = {f["guid"]: f for f in schema}
    if len(fields) != len(schema):
        return 0
    direct = {f["guid"] for f in local}
    strings = set(_values({k: v for k, v in spec.items() if k != "expected_sources"}))
    strings.update(_values(source.get("filters")))
    direct.update(k for k, v in fields.items() if k in strings or v.get("title") in strings)
    referenced, complete = field_dependencies(fields, direct)
    if not complete:
        return 0
    unused = {
        f["guid"]
        for f in dataset
        if f.get("calc_mode") == "parameter" and f.get("template_enabled") is False and f["guid"] not in referenced
    }
    before = len(source["updates"])
    source["updates"] = [
        x
        for x in source["updates"]
        if not (
            x["action"] == "update_field"
            and x["field"]["guid"] in unused
            and x["field"].get("calc_mode") == "parameter"
            and x["field"].get("datasetId") == spec["dataset_id"]
        )
    ]
    return before - len(source["updates"])


def grouped_scope(draft, replacements):
    """A page of groups may depend on much larger intermediate results."""
    spec = draft["wizard"]
    local = spec.get("local_fields", ())
    dynamic = {f["guid"] for f in local if f.get("type") == "DIMENSION" and f.get("formula") in replacements}
    if not dynamic:
        return False
    fields = {f["guid"]: f for f in (*draft["dataset_fields"], *local)}
    roots = {g for role in spec["roles"].values() for g in role if isinstance(g, str)}
    roots.update(item["field_guid"] for item in spec.get("sort", ()) if "field_guid" in item)
    # A reference in EXCLUDE or a filter alone does not add a grouping column.
    dimensions = {g for g in roots if fields.get(g, {}).get("type") == "DIMENSION"}
    if not dynamic.intersection(field_dependencies(fields, dimensions)[0]):
        return False
    roots.update(item["field_guid"] for item in spec.get("filters", ()) if "field_guid" in item)
    used, _ = field_dependencies(fields, roots)
    return any(
        field.get("type") == "MEASURE" and changes_group_scope(field.get("formula") or "")
        for guid in used if (field := fields.get(guid))
    )


def chart_candidate(draft, fields, replacements):
    chart = deepcopy(draft)
    chart["dataset_fields"] = fields
    spec = chart["wizard"]
    updated = {}
    boundaries = 0
    for f in spec.get("local_fields", ()):
        old = f.get("formula")
        if old in replacements and f.get("type") == "DIMENSION" and f.get("data_type") == "string":
            updated[f["guid"]] = f["formula"] = replacements[old]
        key = chart["client_ref"], f["guid"], old
        if key in replacements:
            updated[f["guid"]] = f["formula"] = replacements[key]
            boundaries += 1
    for change in spec.get("expected_sources", {}).get("updates", ()):
        f = change["field"]
        if change["action"] == "add_field" and f["guid"] in updated:
            f["formula"] = updated[f["guid"]]
    removed = _trim(spec, fields)
    return chart, {
        "dynamic_fields": len(updated) - boundaries,
        "date_boundaries": boundaries,
        "parameter_updates_removed": removed,
    }
