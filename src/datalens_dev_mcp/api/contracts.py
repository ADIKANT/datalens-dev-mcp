"""Offline OpenAPI normalization shared by release checks and installation discovery.

Only local component references are resolved. Descriptions are fingerprinted for
review without shipping documentation, examples, hosts or installation data.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

JSON = dict[str, Any]
REF = "#/components/schemas/"
TEXT = frozenset({"description", "title", "summary", "example", "examples", "externalDocs", "$comment"})
METHOD = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,127}")
HTTP_METHODS = {"get", "put", "post", "patch", "delete", "options", "head", "trace"}


def digest(data: Any) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def structural(schema: Any, *, names: bool = False) -> Any:
    """Retain a property named 'description' even though schema descriptions are text."""
    if isinstance(schema, list):
        return [structural(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    if not names and any(key in schema for key in ("$id", "$dynamicRef", "$recursiveRef")):
        raise ValueError("Only local OpenAPI component references are supported")
    return {k: v if k in {"default", "const", "enum"} and not names else
            structural(v, names=not names and k in {"properties", "$defs", "patternProperties", "mapping",
                                                     "dependentSchemas"})
            for k, v in schema.items() if names or k not in TEXT}


def references(value: Any):
    if isinstance(value, list):
        for item in value:
            yield from references(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            if key == "$ref":
                if not isinstance(item, str) or not item.startswith(REF) or "/" in item[len(REF):]:
                    raise ValueError("External or invalid schema reference")
                yield item[len(REF):]
            else:
                yield from references(item)


def dependencies(schema: Any, schemas: JSON) -> JSON:
    pending = set(references(schema))
    found: JSON = {}
    while pending:
        name = pending.pop()
        if name in found:
            continue
        if name not in schemas:
            raise ValueError("Unresolved schema reference")
        found[name] = schemas[name]
        pending.update(references(schemas[name]))
    return dict(sorted(found.items()))


def _local(value: JSON, spec: JSON, section: str) -> JSON:
    if "$ref" not in value:
        return value
    ref = value["$ref"]
    if not ref.startswith(f"#/components/{section}/"):
        raise ValueError("Unexpected reference in OpenAPI operation")
    return spec["components"][section][ref.rsplit("/", 1)[-1]]


def _body(value: JSON) -> JSON:
    formats = value.get("content", {})
    if not formats:
        return {"type": "null"}
    variants = [fmt.get("schema", {}) for fmt in formats.values()]
    return variants[0] if len(variants) == 1 else {"anyOf": variants}


def _auth_operation(version: str) -> JSON:
    # Separate Enterprise documentation, never inferred from the Cloud contract.
    def body(field: str) -> JSON:
        return {"content": {"application/json": {"schema": {
            "type": "object", "properties": {field: {"type": "string"}}, "required": [field]}}}}
    return {"tags": ["Auth"], "security": [], "parameters": [{"name": "x-dl-api-version", "in": "header",
            "required": True, "schema": {"type": "string", "const": version}}],
            "requestBody": body("saToken"), "responses": {"200": body("accessToken")}}


def _contract(spec: JSON, version: str, path: str, verbs: JSON, verb: str, name: str,
              schemas: JSON, hashes: JSON, text_hashes: JSON) -> JSON:
    op = verbs[verb]
    params = [_local(p, spec, "parameters") for p in verbs.get("parameters", []) + op.get("parameters", [])]
    body = _local(op.get("requestBody", {}), spec, "requestBodies")
    request = _body(body) if body else {"type": "object", "properties": {}, "additionalProperties": False}
    responses = [_body(_local(response, spec, "responses")) for status, response in op.get("responses", {}).items()
                 if str(status).startswith("2")]
    response = responses[0] if len(responses) == 1 else {"anyOf": responses} if responses else {}
    security = op.get("security", spec.get("security", []))
    schemes = spec.get("components", {}).get("securitySchemes", {})
    required_schemes = {key for rule in security for key in rule}
    formats = sorted(body.get("content", {}))
    wire = {
        "security_scheme_digest": digest(structural({key: schemes.get(key) for key in required_schemes})) if schemes else None,
        "request_formats": formats,
        "response_formats": {str(code): sorted(_local(item, spec, "responses").get("content", {}))
                             for code, item in op.get("responses", {}).items() if str(code).startswith("2")},
        "endpoint": path, "http_method": verb.upper(),
        "parameters": structural(params), "security": security,
        "request_schema": structural(request), "response_schema": structural(response),
        "request_required": bool(body.get("required", False)),
    }
    related = dependencies([wire["request_schema"], wire["response_schema"], wire["parameters"]], schemas)
    return {
        **wire, "method": name, "api_version": version,
        "authorization_scope": op.get("x-mcp-scope"), "provider_mcp_disabled": bool(op.get("x-mcp-disabled")),
        "experimental": bool(op.get("x-experimental")) or "experimental" in op.get("summary", "").lower(),
        "deprecated": bool(op.get("deprecated")), "group": (op.get("tags") or ["Unknown"])[0],
        "schema_digest": digest([wire, {k: hashes[k] for k in related}]),
        "description_digest": digest([op, params, {k: text_hashes[k] for k in related}]),
    }


def normalize(spec: JSON, *, include_token_exchange: bool = False, rejected: set[str] | None = None) -> JSON:
    """Fail closed on import. During live discovery quarantine individual broken contracts."""
    version = str(spec.get("info", {}).get("version", ""))
    if not version.isdecimal() or not isinstance(spec.get("paths"), dict) or not spec["paths"]:
        raise ValueError("Expected DataLens Public API with a numeric version and routes")
    definitions = spec.get("components", {}).get("schemas", {})
    schemas, hashes, text_hashes = {}, {}, {}
    for name, schema in definitions.items():
        try:
            value = structural(schema)
            if not isinstance(value, dict):
                raise TypeError("Expected an object schema")
            hashes[name] = digest(value)
            text_hashes[name] = digest(schema)
            schemas[name] = value
        except (ValueError, TypeError, RecursionError):
            if rejected is None:
                raise
    paths = dict(spec["paths"])
    if include_token_exchange:
        paths.setdefault("/rpc/exchangeServiceAccountToken", {"post": _auth_operation(version)})
    routes: JSON = {}
    for path, verbs in sorted(paths.items()):
        if not isinstance(verbs, dict):
            if rejected is None:
                raise ValueError("Malformed OpenAPI path")
            rejected.add(path.rsplit("/", 1)[-1])
            continue
        for verb, op in sorted(verbs.items()):
            if verb not in HTTP_METHODS:
                continue
            endpoint = path.rsplit("/", 1)[-1]
            name = (op.get("operationId") if isinstance(op, dict) else None) or endpoint
            if not isinstance(name, str) or not METHOD.fullmatch(name) or name in routes:
                if rejected is None:
                    raise ValueError("Invalid or duplicate OpenAPI method")
                if isinstance(name, str) and METHOD.fullmatch(name):
                    rejected.add(name)
                    routes.pop(name, None)
                continue
            try:
                routes[name] = _contract(spec, version, path, verbs, verb, name, schemas, hashes, text_hashes)
            except (ValueError, TypeError, AttributeError, KeyError, IndexError, RecursionError):
                if rejected is None:
                    raise
                rejected.add(name)
    return {"api_version": version, "operations": routes, "schemas": schemas, "text_digests": text_hashes}


def _classify(key: str, old: Any, new: Any, added: bool, removed: bool) -> str:
    if key == "description_digest":
        return "text_review"
    if key == "required" and isinstance(old, list) and isinstance(new, list):
        return "breaking" if set(new) - set(old) else "compatible"
    if key in {"security", "security_scheme_digest", "request_formats", "response_formats", "parameters", "authorization_scope", "provider_mcp_disabled", "experimental",
               "deprecated", "default", "writeOnly", "readOnly", "group"}:
        return "adaptation"
    if key in {"enum", "type"} and isinstance(old, list) and isinstance(new, list) and all(item in new for item in old):
        return "compatible"
    if removed:
        return "removed"
    if added and key not in {"required", "additionalProperties", "type", "enum", "pattern", "const",
                             "minimum", "maximum", "minLength", "maxLength", "minItems", "maxItems"}:
        return "compatible"
    return "breaking"


def _change_type(path: str, old: Any, new: Any) -> str:
    key = path.rsplit("/", 1)[-1]
    if ("/oneOf/" in path or "/anyOf/" in path) and key.isdecimal():
        return "union_variant"
    if key in {"type", "nullable"}:
        def allows_null(schema_type):
            return "null" in (schema_type if isinstance(schema_type, list) else [schema_type])

        if key == "nullable" or allows_null(old) != allows_null(new):
            return "nullability"
        return "type"
    if key in {"maximum", "minimum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "minItems",
               "maxItems", "minLength", "maxLength", "minProperties", "maxProperties", "pattern", "uniqueItems"}:
        return "constraint"
    if key == "parameters":
        before = {p.get("name"): p for p in (old or []) if isinstance(p, dict)}
        after = {p.get("name"): p for p in (new or []) if isinstance(p, dict)}
        if before.get("x-dl-api-version") != after.get("x-dl-api-version"):
            return "version_header"
    return {"required": "required_fields", "enum": "enum", "default": "default", "deprecated": "deprecated",
            "security": "authorization", "authorization_scope": "scope", "security_scheme_digest": "authorization",
            "endpoint": "path", "http_method": "verb", "api_version": "version", "parameters": "parameters",
            "experimental": "experimental", "oneOf": "union_variant", "anyOf": "union_variant",
            "description_digest": "description"}.get(key, "structure")


def _ref_branches(variants: list) -> dict[str, int] | None:
    """Only compare by identity when every variant is a distinct local schema reference."""
    refs = {}
    for i, branch in enumerate(variants):
        if not isinstance(branch, dict) or set(branch) != {"$ref"}:
            return None
        ref = branch["$ref"]
        if not isinstance(ref, str) or not ref.startswith(REF) or ref in refs:
            return None
        refs[ref] = i
    return refs


def _ref_changes(before: list, after: list, prefix: str) -> list[JSON] | None:
    old, new = _ref_branches(before), _ref_branches(after)
    if old is None or new is None:
        return None
    delta = [
        {"path": f"{prefix}/{i}", "kind": "removed", "change": "union_variant", "severity": "removed"}
        for ref, i in old.items() if ref not in new
    ]
    delta.extend(
        {"path": f"{prefix}/{i}", "kind": "added", "change": "union_variant", "severity": "compatible"}
        for ref, i in new.items() if ref not in old
    )
    return delta or [{"path": prefix, "kind": "changed", "change": "variant_order", "severity": "compatible"}]


def structural_changes(before: Any, after: Any, prefix: str = "") -> list[JSON]:
    """Paths and kinds only. Raw examples, defaults and provider descriptions stay private."""
    if before == after and type(before) is type(after):
        return []
    if isinstance(before, dict) and isinstance(after, dict):
        keys = sorted(before.keys() | after.keys())
    elif isinstance(before, list) and isinstance(after, list) and prefix.rsplit("/", 1)[-1] not in {
        "type", "required", "enum", "parameters", "security"
    }:
        if prefix.rsplit("/", 1)[-1] in {"oneOf", "anyOf"}:
            variants = _ref_changes(before, after, prefix)
            if variants is not None:
                return variants
        keys = [str(i) for i in range(max(len(before), len(after)))]
        before, after = ({str(i): item for i, item in enumerate(items)} for items in (before, after))
    else:
        key = prefix.rsplit("/", 1)[-1]
        return [{"path": prefix, "kind": "changed", "change": _change_type(prefix, before, after),
                 "severity": _classify(key, before, after, False, False)}]
    result = []
    for key in keys:
        path = f"{prefix}/{key}"
        if key in before and key in after:
            result.extend(structural_changes(before[key], after[key], path))
        else:
            added = key not in before
            result.append({"path": path, "kind": "added" if added else "removed",
                           "change": _change_type(path, before.get(key), after.get(key)),
                           "severity": _classify(key, before.get(key), after.get(key), added, not added)})
    return result


def compare(previous: JSON, current: JSON) -> JSON:
    old, new = previous["operations"], current["operations"]
    changes: JSON = {}
    added = sorted(new.keys() - old.keys())
    removed = sorted(old.keys() - new.keys())
    renamed = {}
    for key in removed:
        matches = [candidate for candidate in added if (
            old[key]["endpoint"] == new[candidate]["endpoint"] or
            (old[key]["request_schema"] == new[candidate]["request_schema"]
             and old[key]["response_schema"] == new[candidate]["response_schema"]
             and old[key]["group"] == new[candidate]["group"]))]
        if len(matches) == 1:
            renamed[key] = matches[0]
    fields = ("endpoint", "http_method", "api_version", "security", "parameters", "authorization_scope",
              "provider_mcp_disabled", "experimental", "deprecated", "request_schema", "response_schema",
              "request_required", "group", "security_scheme_digest", "request_formats", "response_formats")
    schema_changes = structural_changes(previous["schemas"], current["schemas"], "schemas")
    affected = {change["path"].split("/")[1] for change in schema_changes}
    for key in sorted(old.keys() & new.keys()):
        before, after = old[key], new[key]
        delta = structural_changes({k: before.get(k) for k in fields}, {k: after.get(k) for k in fields})
        if before["schema_digest"] != after["schema_digest"]:
            used = set()
            for contract, catalog in ((before, previous), (after, current)):
                used.update(dependencies([contract[k] for k in ("parameters", "request_schema", "response_schema")],
                                         catalog["schemas"]))
            if used & affected:
                delta.extend(change for change in schema_changes if change["path"].split("/")[1] in used)
        if not delta and before.get("description_digest") != after.get("description_digest"):
            delta.append({"path": "description_digest", "kind": "changed", "change": "description",
                          "severity": "text_review"})
        if delta:
            changes[key] = delta
    return {"added": added, "removed": removed, "possible_renames": renamed, "changed": changes,
            "schema_changes": schema_changes, "new_operations_require_review": added,
            "api_version_changed": previous["api_version"] != current["api_version"]}
