from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

EDITOR_CONTRACTS = {
    "table_node": {
        "required_tabs": {"meta.json", "params.js", "sources.js", "prepare.js", "config.js"},
        "optional_tabs": {"controls.js", "activities.js"},
        "runtime": "editor_table",
    },
    "d3_node": {
        "required_tabs": {"meta.json", "params.js", "sources.js", "prepare.js", "controls.js"},
        "optional_tabs": {"config.js", "activities.js"},
        "runtime": "gravity_charts",
    },
    "advanced-chart_node": {
        "required_tabs": {"meta.json", "params.js", "sources.js", "prepare.js", "controls.js"},
        "optional_tabs": {"activities.js"},
        "runtime": "advanced_chart",
    },
    "markdown_node": {"required_tabs": {"meta.json", "params.js", "prepare.js"},
                      "optional_tabs": {"sources.js", "controls.js"}, "runtime": "markdown"},
    "control_node": {
        "required_tabs": {"meta.json", "params.js", "controls.js"},
        "optional_tabs": {"sources.js", "activities.js"},
        "runtime": "selector",
    },
}

# This matrix describes static drafts, not response.required. SDK create fills
# omitted provider-required tabs with empty source; narrow updates preserve them.
TAB_FIELDS = {"meta.json": "meta", **{f"{name}.js": name for name in
              ("params", "sources", "prepare", "controls", "config", "activities")}}


def allowed_editor_fields(variant: str, registry: Any = None, *, method: str = "createEditorChart") -> set[str]:
    from datalens_dev_mcp.api.schemas import OperationRegistry, resolve

    registry = registry or OperationRegistry.load()
    variant = {"table": "table_node", "gravity_charts": "d3_node", "markdown": "markdown_node",
               "selector": "control_node", "advanced_chart": "advanced-chart_node"}.get(variant, variant)
    if method not in registry.catalog()["operations"]:
        return set()
    request = resolve(registry.get(method)["request_schema"], registry.schemas)
    entry = request.get("properties", {}).get("entry", {})
    union = entry.get("allOf", [entry])[0]
    ref = union.get("discriminator", {}).get("mapping", {}).get(variant)
    if not ref:
        return set()
    subtype = resolve({"$ref": ref}, registry.schemas)
    data = resolve(subtype.get("properties", {}).get("data", {}), registry.schemas)
    return set(data.get("properties", {})) & set(TAB_FIELDS.values())


def validate_editor_draft(draft: Mapping[str, Any], *, registry: Any = None) -> dict[str, Any]:
    from datalens_dev_mcp.authoring.advice import advice

    return {**validate_editor_contract(draft, registry=registry), "warnings": advice(draft)}


def validate_editor_contract(draft: Mapping[str, Any], *, registry: Any = None) -> dict[str, Any]:
    """Keep the complete static check independent of caller-owned advice and paths."""
    issues: list[dict[str, str]] = []
    variant = str(draft.get("variant") or "")
    contract = EDITOR_CONTRACTS.get(variant)
    tabs = draft.get("tabs") if isinstance(draft.get("tabs"), Mapping) else {}
    if contract is None:
        issues.append(
            {
                "code": "editor_variant_unsupported",
                "path": "variant",
                "message": f"unsupported Editor variant: {variant}",
            }
        )
        required: set[str] = set()
        runtime = "unknown"
    else:
        required = set(contract["required_tabs"])
        runtime = str(contract["runtime"])
    scope = draft.get("validation_scope", "complete_draft")
    if not isinstance(scope, str) or scope not in {"complete_draft", "supplied_tabs"}:
        issues.append({"code": "editor_validation_scope_invalid", "path": "validation_scope",
                       "message": "validation_scope must be complete_draft or supplied_tabs"})
    missing = sorted(required - set(tabs)) if scope != "supplied_tabs" else []
    if not isinstance(draft.get("tabs"), Mapping) or not tabs:
        issues.append({"code": "editor_tabs_invalid", "path": "tabs", "message": "tabs must be a nonempty source mapping"})
    if missing:
        issues.append(
            {"code": "editor_tabs_missing", "path": "tabs", "message": "missing required tabs: " + ", ".join(missing)}
        )
    if contract is not None:
        allowed = allowed_editor_fields(variant, registry)
        unknown = sorted(key for key in tabs if TAB_FIELDS.get(key) not in allowed)
        if not allowed:
            issues.append({
                "code": "editor_contract_unavailable",
                "path": "variant",
                "message": (
                    "The active schema does not establish supported tabs for this Editor variant. "
                    "Check createEditorChart and editor_variant with dl_capabilities before changing the draft."
                ),
            })
        elif unknown:
            issues.append(
                {
                    "code": "editor_tabs_unsupported",
                    "path": "tabs",
                    "message": "unsupported tabs for variant: " + ", ".join(unknown),
                }
            )
    for name, source in tabs.items():
        if not isinstance(source, str):
            issues.append({"code": "editor_tab_source_invalid", "path": f"tabs/{name}",
                           "message": "Editor tab must contain source text"})
    aliases = draft.get("source_aliases") or []
    if not isinstance(aliases, list) or any(
        not isinstance(alias, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", alias) for alias in aliases
    ):
        issues.append(
            {
                "code": "source_alias_invalid",
                "path": "source_aliases",
                "message": "source aliases must be JavaScript identifiers",
            }
        )
    elif len(aliases) != len(set(aliases)):
        issues.append(
            {"code": "source_alias_duplicate", "path": "source_aliases", "message": "source aliases must be unique"}
        )
    issues.extend(validate_editor_source(tabs, variant=variant, activities=bool(contract and "activities" in allowed),
                                         full=None if scope == "supplied_tabs" else tabs))
    return {
        "ok": not issues,
        "variant": variant,
        "issues": issues,
        "runtime": {
            "kind": runtime,
            "validation_scope": scope,
            "checked_tabs": sorted(tabs),
            "static_source_checked": True,
            "live_result_checked": False,
            "live_result_status": "static/source contract checked; live result not checked",
            "node_runtime_assumed": False,
        },
    }


def validate_editor_source(tabs: Mapping[str, Any], *, variant: str = "", activities: bool = False,
                           full: Mapping | None = None) -> list[dict[str, str]]:
    """Validate supplied source fragments without requiring/re-authoring other tabs."""
    issues: list[dict[str, str]] = []
    from datalens_dev_mcp.editor.analysis import activity_issue, syntax_error, tree

    for filename, value in tabs.items():
        if not str(filename).endswith(".js") or not isinstance(value, str):
            continue
        root = tree(value)
        if error := syntax_error(root, value):
            issues.append({"code": "js_syntax_invalid", "path": f"tabs/{filename}", "message": error})
        elif variant and "runActivity" in value:
            active = None if full is None else bool(str(full.get("activities.js") or full.get("activities") or "").strip())
            if reason := activity_issue(root, variant, activities, active, filename.removesuffix(".js")):
                issues.append({"code": reason[0], "path": f"tabs/{filename}", "message": reason[1]})
    source_text = "\n".join(str(value) for value in tabs.values())
    # Skip comments and unrelated literals before recognizing an actual import.
    tokens = re.findall(r"//[^\n]*|/\*[\s\S]*?\*/|'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"|`(?:\\.|[^`\\])*`|[A-Za-z_$][\w$]*|[^\s]", source_text)
    imports = False
    for index, token in enumerate(tokens):
        if token in {"'libs/sql/v1'", '"libs/sql/v1"'}:
            previous = [part for part in tokens[:index] if not part.startswith(("//", "/*"))]
            imports = imports or previous[-2:] == ["require", "("] or previous[-1:] in (["from"], ["import"])
    if imports:
        issues.append(
            {
                "code": "unsupported_sql_library",
                "path": "tabs",
                "message": "Editor runtime does not provide libs/sql/v1",
            }
        )
    # A constant callback can intentionally ignore arguments; its signature is
    # not proof of an invalid runtime contract.
    return issues
