"""Reviewable Wizard query candidates. Never change an exact-copy request in place."""

from __future__ import annotations

from copy import deepcopy

from datalens_dev_mcp.dataset.contracts import changes_group_scope, field_dependencies


def matching_charts(source, drafts, items):
    """Pair complete import schemas. Multiple imports require explicit Dataset references."""
    snapshot = source.get("snapshot")
    dataset = snapshot.get("dataset") if isinstance(snapshot, dict) else None
    fields = dataset.get("result_schema") if isinstance(dataset, dict) else None
    if not isinstance(fields, list) or not fields:
        return []
    datasets = {i["client_ref"] for i in items if i["object_type"] == "dataset"}
    charts = []
    binding = None
    for d, item in zip(drafts, items, strict=True):
        if item["object_type"] != "wizard_chart":
            continue
        if item["status"] != "valid":
            return []
        target = d["wizard"]["dataset_id"]
        if isinstance(target, dict):
            if (set(target) != {"$object_ref"} or not isinstance(target["$object_ref"], str)
                    or target["$object_ref"] not in datasets):
                return []
            if target["$object_ref"] != source["client_ref"]:
                continue
        elif len(datasets) != 1:
            # A saved ID does not identify its intended copy in a mixed batch.
            return []
        if (binding is not None and target != binding) or d.get("dataset_fields") != fields:
            return []
        local = d["wizard"].get("local_fields", [])
        titles = [(f.get("title") or "").casefold() for f in fields + local]
        if len(titles) != len(set(titles)) or any(t.startswith("dl_input_") for t in titles):
            return []
        binding = target
        charts.append((d, item))
    return charts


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


def _dependencies(spec, dataset):
    # Every local calculation participates, including hidden ranks, LODs and
    # nested filters. Preserve parameters used only by source SQL or controls.
    local = spec.get("local_fields", [])
    schema = dataset + local
    fields = {f["guid"]: f for f in schema}
    if len(fields) != len(schema):
        return None
    direct = {f["guid"] for f in local}
    strings = set(_values({k: v for k, v in spec.items() if k != "expected_sources"}))
    strings.update(_values(spec.get("expected_sources", {}).get("filters")))
    direct.update(k for k, v in fields.items() if k in strings or v.get("title") in strings)
    referenced, complete = field_dependencies(fields, direct)
    return referenced if complete else None


def grouping_consumers(draft, charts, domains):
    """Describe only the supplied Wizard charts, before parameters move into source SQL."""
    if not charts or not domains:
        return {}
    from datalens_dev_mcp.authoring.selector_sql import Unsupported
    from datalens_dev_mcp.dataset.grouping import grouping_parameter

    ds = draft["snapshot"]["dataset"]
    sql = ds["sources"][0]["parameters"]["subsql"]
    # A template, a source restriction or a custom override can affect the
    # result independently of the chart expressions. Never infer dashboard links.
    params = {}
    for field in ds["result_schema"]:
        key = field["guid"]
        if key in domains and field.get("calc_mode") == "parameter" and field.get("template_enabled") is False:
            try:
                grouping_parameter(field, domains[key], True, [sql])
            except (KeyError, TypeError, Unsupported):
                continue
            params[key] = field
    if not params:
        return {}
    targets = {guid: [] for guid in params}
    for chart, _ in charts:
        wizard = chart["wizard"]
        referenced = _dependencies(wizard, chart["dataset_fields"])
        if referenced is None:
            return {}
        for change in wizard.get("expected_sources", {}).get("updates", ()):
            field = change["field"]
            guid = field["guid"]
            if guid in params and (change["action"] != "update_field" or field.get("calc_mode") != "parameter"
                                   or field.get("default_value") != params[guid].get("default_value")):
                targets.pop(guid, None)
        for guid, consumers in targets.items():
            if guid in referenced:
                consumers.append(chart["client_ref"])
    return {k: v for k, v in targets.items() if 0 < len(v) < len(charts)}


def _trim(spec, dataset):
    source = spec.get("expected_sources")
    if not source or not source.get("updates") or not isinstance(spec.get("dataset_id"), str):
        return 0
    referenced = _dependencies(spec, dataset)
    if referenced is None:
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
    """Count distinct active grouping choices when measures cross group boundaries."""
    spec = draft["wizard"]
    local = spec.get("local_fields", ())
    dynamic = {
        f["guid"]: replacements[f["formula"]]
        for f in local
        if f.get("type") == "DIMENSION" and f.get("data_type") == "string" and f.get("formula") in replacements
    }
    if not dynamic:
        return 0
    fields = {f["guid"]: f for f in (*draft["dataset_fields"], *local)}
    roots = {g for role in spec["roles"].values() for g in role if isinstance(g, str)}
    roots.update(item["field_guid"] for item in spec.get("sort", ()) if "field_guid" in item)
    # A reference in EXCLUDE or a filter alone does not add a grouping column.
    dimensions = {g for g in roots if fields.get(g, {}).get("type") == "DIMENSION"}
    selected = {dynamic[k] for k in field_dependencies(fields, dimensions)[0] if k in dynamic}
    if not selected:
        return 0
    roots.update(item["field_guid"] for item in spec.get("filters", ()) if "field_guid" in item)
    used, _ = field_dependencies(fields, roots)
    if any(
        field.get("type") == "MEASURE" and changes_group_scope(field.get("formula") or "")
        for guid in used if (field := fields.get(guid))
    ):
        return len(selected)
    return 0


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
