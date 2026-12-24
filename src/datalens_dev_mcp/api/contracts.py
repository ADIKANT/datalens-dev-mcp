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


class _InvalidReference(ValueError):
    """Identify only the envelope section, never an untrusted reference target."""

    def __init__(self, section: str):
        super().__init__("Invalid local schema reference")
        self.path = "/" + section + "/$ref"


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
    if not isinstance(security, list) or not all(isinstance(rule, dict) for rule in security):
        raise TypeError("Expected OpenAPI security requirements")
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
    related = {}
    for section in ("request_schema", "response_schema", "parameters"):
        try:
            related.update(dependencies(wire[section], schemas))
        except ValueError as exc:
            raise _InvalidReference(section) from exc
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
    invalid_refs = {}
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
            except (ValueError, TypeError, AttributeError, KeyError, IndexError, RecursionError) as exc:
                if rejected is None:
                    raise
                rejected.add(name)
                if isinstance(exc, _InvalidReference):
                    invalid_refs[name] = exc.path
    result = {"api_version": version, "operations": routes, "schemas": schemas, "text_digests": text_hashes}
    if invalid_refs:
        result["invalid_refs"] = invalid_refs
    return result


def _classify(key: str, old: Any, new: Any, added: bool, removed: bool) -> str:
    if key == "description_digest":
        return "text_review"
    if key == "required" and isinstance(old, list) and isinstance(new, list):
        if not all(isinstance(item, str) for item in [*old, *new]):
            return "breaking"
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


def _set_values(values: Any) -> set[str]:
    """Compare literal values without treating True as 1 or sorting inside a literal."""
    if not isinstance(values, list):
        raise TypeError("Expected a schema list")
    unique = {digest(item) for item in values}
    if len(unique) != len(values):
        raise ValueError("Duplicate schema value")
    return unique


def body_mismatch(prior: JSON, found: JSON, packaged: JSON, installed: JSON) -> tuple[str, str] | None:
    """Compare v3 JSON contracts by direction. Paths come only from the reviewed side.

    The release diff still records every change, including local component names.
    This walk pairs reachable schemas, so a change in an unrelated schema, header
    or description cannot change the verdict on an optional property.
    """
    for part in ("request_schema", "response_schema"):
        try:
            issue = _schema_mismatch(prior[part], found[part], packaged, installed, part)
        except (ValueError, TypeError, AttributeError, IndexError, KeyError, RecursionError):
            return "invalid_schema", "/" + part
        if issue:
            return issue
    return None


def _schema_mismatch(expected: JSON, actual: JSON, packaged: JSON, installed: JSON, part: str) -> tuple[str, str] | None:
    seen: set[tuple[int, int]] = set()
    request = part == "request_schema"

    def visit(old: Any, new: Any, path: str) -> tuple[str, str] | None:
        if not isinstance(old, dict) or not isinstance(new, dict):
            return None if digest(old) == digest(new) else ("schema_changed", path)
        if "$ref" in old or "$ref" in new:
            # A sibling constraint still applies in OpenAPI 3.1.
            if (any("$ref" in node and len(node) > 1 for node in (old, new))
                    and ("$ref" not in old or "$ref" not in new
                         or {**old, "$ref": None} != {**new, "$ref": None})):
                return "reference_changed", path + "/$ref"
            if "$ref" in old:
                old = packaged[old["$ref"][len(REF):]]
            if "$ref" in new:
                new = installed[new["$ref"][len(REF):]]
            if "$ref" in old or "$ref" in new:
                return "reference_changed", path + "/$ref"
            pair = (id(old), id(new))
            if pair in seen:
                return None
            seen.add(pair)

        required, supplied = old.get("required", []), new.get("required", [])
        if (not isinstance(supplied, list) or not all(isinstance(v, str) for v in supplied)
                or len(set(supplied)) != len(supplied)):
            return "invalid_schema", path + "/required"
        if request and set(supplied) - set(required):
            return "required_field_added", path + "/required"
        if not request and set(required) - set(supplied):
            return "required_field_removed", path + "/required"

        for key in sorted(old.keys() | new.keys()):
            if key == "required":
                continue
            # Never copy an installation-only keyword, field, reference or value.
            location = path + "/" + key if key in old else path
            before, after = old.get(key), new.get(key)
            if key == "properties" and isinstance(after, dict):
                for field, schema in (before or {}).items():
                    child = location + "/" + field.replace("~", "~0").replace("/", "~1")
                    if field not in after:
                        return "field_removed", child
                    if issue := visit(schema, after[field], child):
                        return issue
            elif key == "not" and request and key not in old:
                # An exclusive pair of newly added optional fields (e.g. branch/revId)
                # cannot exclude any request previously valid in a closed object.
                added = new.get("properties", {}).keys() - old.get("properties", {}).keys()
                if (old.get("additionalProperties") is not False or not isinstance(after, dict)
                        or set(after) != {"required"} or not isinstance(after["required"], list)
                        or len(after["required"]) != 2 or len(set(after["required"])) != 2
                        or not set(after["required"]) <= added):
                    return "constraint_changed", path + "/not"
            elif key in ("items", "additionalProperties") and key in old and key in new:
                if issue := visit(before, after, location):
                    return issue
            elif key in ("oneOf", "anyOf", "allOf", "prefixItems") and key in old and key in new:
                left, right = _ref_branches(before), _ref_branches(after)
                if key in ("oneOf", "anyOf") and left and right:
                    # A mapped connector family can advertise a new provider subtype.
                    mapping = new.get("discriminator", {}).get("mapping", {})
                    if left.keys() - right.keys() or not (right.keys() - left.keys()) <= set(mapping.values()):
                        return "variant_changed", location
                    pairs = [(i, right[ref]) for ref, i in left.items()]
                elif len(before) == len(after):
                    pairs = [(i, i) for i in range(len(before))]
                else:
                    return "variant_changed", location
                for i, j in pairs:
                    if issue := visit(before[i], after[j], location + "/" + str(i)):
                        return issue
            elif key == "discriminator" and key in old and key in new:
                mapping = after.get("mapping", {})
                if (before.get("propertyName") != after.get("propertyName")
                        or any(mapping.get(k) != v for k, v in before.get("mapping", {}).items())):
                    return "discriminator_changed", location
            elif key in ("type", "enum") and isinstance(before, list) and isinstance(after, list):
                allowed, supplied = _set_values(before), _set_values(after)
                if allowed != supplied and not (request and key == "enum" and allowed < supplied):
                    return key + "_changed", location
            elif key not in old or key not in new or digest(before) != digest(after):
                return (key + "_changed" if key in ("type", "enum") else "constraint_changed"), location
        return None

    return visit(expected, actual, "/" + part)
