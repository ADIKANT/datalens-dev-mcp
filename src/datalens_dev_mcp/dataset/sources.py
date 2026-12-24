"""Validate typed Dataset aliases before resolving them to SDK source and avatar IDs."""

from collections.abc import Mapping

from datalens_dev_mcp.dataset.contracts import formula_references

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
        if "source" in spec or not isinstance(sources, list) or len(sources) != 2:
            issue("sources_invalid", "sources", "Use either one source or two CH_SUBSELECT sources and one LEFT relation")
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
            issue("source_type_unsupported", path + "/source_type", "Typed LEFT relations require two CH_SUBSELECT sources")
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
            if joined and isinstance(formula, str) and any(ref not in names for ref in formula_references(formula)):
                issue("formula_reference_invalid", path + "/formula", "Use exact, unique Dataset field or parameter titles")
        elif joined and not _text(alias):
            issue("source_alias_required", path + "/source_alias", "Set source_alias on every direct field of a joined Dataset")
        elif "source_alias" in field and (not _text(alias) or alias not in aliases):
            issue("source_alias_unknown", path + "/source_alias", "source_alias must match a declared source alias exactly")
    return errors


def _relation_issues(relations, aliases, issue):
    if not isinstance(relations, list) or len(relations) != 1 or not isinstance(relations[0], Mapping):
        issue("relation_invalid", "relations", "Two sources require exactly one LEFT relation")
        return
    relation = relations[0]
    path = "relations/0"
    if set(relation) - {"left", "right", "join_type", "required", "conditions"} or relation.get("join_type") != "left":
        issue("relation_invalid", path, "Use a LEFT relation with left, right, join_type, required and conditions")
    left, right = relation.get("left"), relation.get("right")
    if not _text(left) or not _text(right) or {left, right} != aliases:
        issue("relation_alias_invalid", path, "left and right must name two distinct declared source aliases")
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
    """Select stable authoring fields for a joined SQL pair, excluding refresh metadata."""
    sources = state.get("sources")
    if (not state.get("avatar_relations") or not isinstance(sources, list) or len(sources) != 2
            or not all(isinstance(s, Mapping) and s.get("source_type") == "CH_SUBSELECT" for s in sources)):
        return {}
    result = {key: state[key] for key in ("template_enabled",) if key in state}
    for section, keys in _BINDINGS.items():
        rows = state.get(section)
        if not isinstance(rows, list) or not all(isinstance(row, Mapping) for row in rows):
            return {}
        result[section] = [{key: row[key] for key in keys if key in row} for row in rows]
    return result


def check_join_edit(before: Mapping, after: Mapping) -> None:
    """Atomic list patches must not strand a retained avatar, field or relation."""
    from datalens_dev_mcp.api.errors import InputContractError

    if not after.get("avatar_relations") or all(before.get(k) == after.get(k) for k in _BINDINGS):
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
