"""Validate typed Dataset aliases before resolving them to SDK source and avatar IDs."""

from collections.abc import Mapping

from datalens_dev_mcp.api.errors import InputContractError
from datalens_dev_mcp.dataset.contracts import formula_references
from datalens_dev_mcp.dataset.system_parameters import SYSTEM_PARAMETERS, UNKNOWN, reserved

DATASET_SETTINGS = {"connection_id", "source", "sources", "relations", "fields", "parameters",
                    "description", "template_enabled"}


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def source_issues(spec: Mapping) -> list[dict[str, str]]:
    """Use the same source contract for local validation and SDK construction."""
    errors = []

    def issue(code, path, message):
        errors.append({"code": "dataset_" + code, "path": "dataset/" + path, "message": message})

    joined = "sources" in spec or "relations" in spec
    if joined:
        sources = spec.get("sources")
        if "source" in spec or not isinstance(sources, list) or len(sources) < 2:
            issue("sources_invalid", "sources", "Use one source or join CH_SUBSELECT sources to a common root")
            return errors
    else:
        sources = [spec.get("source")]

    aliases = set()
    for i, row in enumerate(sources):
        path = f"sources/{i}" if joined else "source"
        if not isinstance(row, Mapping):
            issue("source_missing", path, "typed Dataset requires a source object")
            continue
        for key in sorted(set(row) - {"alias", "source_type", "parameters"}):
            issue("source_setting_unsupported", f"{path}/{key}", "Unsupported source setting. Use dataset.connection_id")
        alias, kind, params = row.get("alias"), row.get("source_type"), row.get("parameters", {})
        if not _text(alias) or (joined and alias.strip() != alias):
            issue("source_alias_missing", path + "/alias", "Use a nonempty source alias without surrounding spaces")
        elif alias.casefold() in {name.casefold() for name in aliases}:
            issue("source_alias_duplicate", path + "/alias", "Each Dataset source needs a distinct alias")
        else:
            aliases.add(alias)
        if not _text(kind):
            issue("source_type_missing", path + "/source_type", "Dataset source requires a source_type")
        elif joined and kind.upper() != "CH_SUBSELECT":
            issue("source_type_unsupported", path + "/source_type", "Typed LEFT relations require CH_SUBSELECT sources")
        if not isinstance(params, Mapping):
            issue("source_parameters_invalid", path + "/parameters", "Dataset source parameters must be an object")
        elif joined and (set(params) - {"subsql", "manual"} or not _text(params.get("subsql"))
                         or ("manual" in params and type(params["manual"]) is not bool)):
            issue("source_parameters_invalid", path + "/parameters", "Provide subsql and optionally a boolean manual flag")
    if errors:
        return errors
    if joined:
        _relation_issues(spec.get("relations"), aliases, issue)

    fields = spec.get("fields")
    if not isinstance(fields, list):
        return errors
    params = spec.get("parameters")
    names = {f.get("title") or f.get("name") for f in fields
             if isinstance(f, Mapping) and _text(f.get("title") or f.get("name"))}
    if isinstance(params, list):
        names.update(p["name"] for p in params if isinstance(p, Mapping) and _text(p.get("name")))
    for i, field in enumerate(fields):
        if not isinstance(field, Mapping):
            continue
        path = f"fields/{i}"
        alias = field.get("source_alias")
        if "hidden" in field and type(field["hidden"]) is not bool:
            issue("field_hidden_invalid", path + "/hidden", "Field visibility requires a boolean hidden flag")
        if joined and {"source_id", "avatar_id", "connection_id"} & field.keys():
            issue("field_binding_invalid", path, "Use source_alias for a direct field. Provider IDs are assigned on create")
        formula = field.get("formula")
        if formula is not None:
            if "source_alias" in field or (joined and "source" in field):
                issue("field_binding_invalid", path, "A formula references Dataset field titles without source bindings")
            refs = set(formula_references(formula)) - SYSTEM_PARAMETERS if isinstance(formula, str) else set()
            if any(map(reserved, refs)):
                issue("unknown_system_parameter", path + "/formula", UNKNOWN)
            elif joined and refs - names:
                issue("formula_reference_invalid", path + "/formula", "Use exact, unique Dataset field or parameter titles")
        elif joined and not _text(alias):
            issue("source_alias_required", path + "/source_alias", "Set source_alias on every direct field of a joined Dataset")
        elif "source_alias" in field and (not _text(alias) or alias not in aliases):
            issue("source_alias_unknown", path + "/source_alias", "source_alias must match a declared source alias exactly")
    return errors


def _relation_issues(relations, aliases, issue):
    if (not isinstance(relations, list) or len(relations) != len(aliases) - 1
            or not all(isinstance(row, Mapping) for row in relations)):
        issue("relation_invalid", "relations", "Provide one LEFT relation per secondary source")
        return
    root = relations[0].get("left")
    seen = set()
    for index, relation in enumerate(relations):
        path = f"relations/{index}"
        right = relation.get("right")
        if (not _text(root) or root not in aliases or relation.get("left") != root
                or not _text(right) or right not in aliases or right == root or right in seen):
            issue("relation_alias_invalid", path, "Use one common left source and each other source exactly once")
        else:
            seen.add(right)
        _check_relation(relation, path, issue)


def _check_relation(relation, path, issue):
    if set(relation) - {"left", "right", "join_type", "required", "conditions"} or relation.get("join_type") != "left":
        issue("relation_invalid", path, "Use a LEFT relation with left, right, join_type, required and conditions")
    if type(relation.get("required")) is not bool:
        issue("relation_required_invalid", path + "/required", "Set required explicitly to true or false")
    conditions = relation.get("conditions")
    if not isinstance(conditions, list) or not conditions:
        issue("relation_condition_invalid", path + "/conditions", "Provide a direct equality key for each side")
        return
    for i, pair in enumerate(conditions):
        if (not isinstance(pair, Mapping) or set(pair) != {"left", "right", "operator"} or pair["operator"] != "eq"
                or not _text(pair["left"]) or not _text(pair["right"])):
            issue("relation_condition_invalid", f"{path}/conditions/{i}", "Use operator eq and two physical column names")


# Provider validation may refresh raw schema, parameter hashes and component status.
# These are the authored bindings that a source-only edit must preserve.
_BINDINGS = {
    "sources": ("id", "title", "source_type", "connection_id", "parameters"),
    "source_avatars": ("id", "source_id", "title", "is_root"),
    "avatar_relations": ("id", "left_avatar_id", "right_avatar_id", "join_type", "conditions", "required"),
    "result_schema": ("guid", "title", "type", "calc_mode", "source", "avatar_id", "formula", "cast", "aggregation",
                      "hidden", "template_enabled", "default_value", "value_constraint"),
}


def join_intent(state: Mapping) -> dict:
    """Select stable authoring fields for joined SQL sources, excluding refresh metadata."""
    sources = state.get("sources")
    if (not state.get("avatar_relations") or not isinstance(sources, list) or len(sources) < 2
            or not all(isinstance(s, Mapping) and s.get("source_type") == "CH_SUBSELECT" for s in sources)):
        return {}
    result = {key: state[key] for key in ("template_enabled",) if key in state}
    for section, keys in _BINDINGS.items():
        rows = state.get(section)
        if not isinstance(rows, list) or not all(isinstance(row, Mapping) for row in rows):
            return {}
        result[section] = [{key: row[key] for key in keys if key in row} for row in rows]
    return result


def _check_removed_fields(previous: list, fields: list, auxiliary: Mapping | None) -> None:
    """Check actual removals, including stale edges inherited from a partial patch."""
    def values(rows, key):
        return {f[key] for f in rows if _text(f.get(key))}

    removed = values(previous, "guid") - values(fields, "guid")
    if not removed:
        return
    removed_titles = values(previous, "title") - values(fields, "title")
    for field in fields:
        formula = field.get("formula")
        if isinstance(formula, str) and removed_titles.intersection(formula_references(formula)):
            raise InputContractError("A Dataset formula still uses a removed field. Update it in the same patch")
    if auxiliary is None:
        return
    graph = auxiliary.get("inter_dependencies", {}) if isinstance(auxiliary, Mapping) else None
    deps = graph.get("deps", []) if isinstance(graph, Mapping) else None
    if not isinstance(deps, list):
        raise InputContractError("Check Dataset result_schema_aux.inter_dependencies.deps before removing fields")
    for edge in deps:
        refs = edge.get("ref_field_ids") if isinstance(edge, Mapping) else None
        if (not isinstance(refs, list) or not _text(edge.get("dep_field_id"))
                or not all(_text(ref) for ref in refs)):
            raise InputContractError("Cannot verify Dataset field dependencies after removing fields")
        if edge["dep_field_id"] in removed or removed.intersection(refs):
            raise InputContractError("Dataset result_schema_aux.inter_dependencies.deps still references a removed "
                                     "field. Update both dependency owners and references in the same patch")


def check_join_edit(before: Mapping, after: Mapping) -> None:
    """Check retained bindings even when the last relation is removed."""
    if all(before.get(k) == after.get(k) for k in _BINDINGS):
        return
    if not join_intent(before):
        return

    def index(key):
        rows = after.get(key)
        if (not isinstance(rows, list)
                or not all(isinstance(row, Mapping) and _text(row.get("id")) for row in rows)
                or len({row["id"] for row in rows}) != len(rows)):
            raise InputContractError(f"Dataset {key} must retain unique IDs")
        return {row["id"]: row for row in rows}

    sources = index("sources")
    avatars = index("source_avatars")
    if not sources or not avatars:
        raise InputContractError("Retain the Dataset source and its avatar when removing a join")
    for avatar in avatars.values():
        key = avatar.get("source_id")
        if not _text(key) or key not in sources:
            raise InputContractError("A Dataset avatar lost its source. Patch the complete sources list by ID")
    for relation in index("avatar_relations").values():
        left, right = relation.get("left_avatar_id"), relation.get("right_avatar_id")
        if not _text(left) or not _text(right) or left == right or left not in avatars or right not in avatars:
            raise InputContractError("A Dataset relation requires two distinct existing source avatars")
    fields = after.get("result_schema")
    if not isinstance(fields, list) or not all(isinstance(field, Mapping) for field in fields):
        raise InputContractError("A joined Dataset requires the complete result_schema")
    for field in fields:
        if field.get("calc_mode") == "direct":
            avatar_id = field.get("avatar_id")
            if not _text(avatar_id) or avatar_id not in avatars:
                raise InputContractError("A joined Dataset direct field requires an existing source avatar")
    _check_removed_fields(before["result_schema"], fields, after.get("result_schema_aux"))
