"""Versioned, read-only access to the packaged provider contracts."""
from __future__ import annotations

import json
from copy import deepcopy
from functools import lru_cache
from importlib.resources import files
from typing import Any

from jsonschema import Draft202012Validator, ValidationError, validators

from datalens_dev_mcp.api.contracts import REF, dependencies, digest
from datalens_dev_mcp.api.enterprise_v3 import entries_with_favorite_notice
from datalens_dev_mcp.api.errors import DataLensApiError, InputContractError
from datalens_dev_mcp.api.policy import policy, tested_status
from datalens_dev_mcp.api.v3_variants import local_connector
from datalens_dev_mcp.dataset.system_parameters import check_inputs

JSON = dict[str, Any]
# Cloud v3 omits links on getEntries unless includeLinks is true.
_CLOUD_ENTRIES_V3 = "74b8d70150bd6634efdcb4e4894a89e54e231c0ae87d55168664659d1f4d80ec"
# Enterprise 26.10 returns these three fixed values outside the closed ClickHouse read schema.
_ENTERPRISE_CONNECTION_READ_V3 = "c75db9fe14ddcf56f3ece210ccfd68d762008b095381cd466630d40e8746f60c"
_CLICKHOUSE_READ_METADATA = {"db_type": "clickhouse", "connection_request_limits": None, "allow_extracts": "off"}
# This v3 validator accepts scalar parameter defaults on the base schema only.
_ENTERPRISE_DATASET_VALIDATION_V3 = "1d6be40c0488542a23cd1dd8607d56f224f64df75d4201c710f0a86e9135e5d7"
# Reviewed Enterprise 26.10 contracts. Check each method independently.
_ENTERPRISE_WIZARD_CREATE_V3 = "aee102574cf0e9f5c7ceeb0c5fc99b048458ad1376a0f65c624b7a80c6d3935f"
_ENTERPRISE_CHART_DATA_V3 = "80f77d30e900130f83c4abbe63d76331f4dfcfd5ab46bc1c6780197fc9a5c7ec"
# Exact Enterprise SDK V3 and the pinned V2 snapshot, including nested schemas.
_UPDATE_CONNECTION_NAME_CONFLICT = frozenset({
    "4b02b2b3c7b9c3e1e042bbd9eda8cac48d9fd279533e5ad9f29f55c832595597",
    "d27b47f507e9ede044a760ab8b771ca2147b2e33d50792a42e973c4d4eb3d881",
})


def _provider_pattern(validator, pattern, instance, schema):
    # Match ASCII hex colors in both the JavaScript /i form and the explicit case variant.
    if pattern in {r"^#(?:[\da-f]{3}|[\da-f]{6})$/i", r"^#(?:[\da-fA-F]{3}|[\da-fA-F]{6})$"}:
        pattern = r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})\Z"
    # Public API v3 requires exactly 13 characters, even before a newline.
    if pattern == r"^[0-9a-z]{13}$":
        pattern = r"^[0-9a-z]{13}\Z"
    yield from Draft202012Validator.VALIDATORS["pattern"](validator, pattern, instance, schema)


@lru_cache(maxsize=4)
def _resource(name: str) -> JSON:
    return json.loads(files("datalens_dev_mcp.schemas").joinpath(name).read_text(encoding="utf-8"))


def resolve(schema: JSON, definitions: JSON) -> JSON:
    if "$ref" in schema:
        return definitions[schema["$ref"][len(REF):]]
    return schema


def _parameter_action_definitions(definitions: JSON) -> JSON:
    """Honor only the reviewed AddField Value discriminator in Dataset validation requests.

    Several generated Value branches accept the same strings. Require both fields and
    narrow each branch by its declared tag. Keep all subtype constraints intact.
    """
    reviewed = _resource("yacloud-schemas.json")["schemas"]
    if any(definitions.get(key) != reviewed[key] for key in ("Value", "AddField")):
        return definitions
    value = reviewed["Value"]
    mapping = value["discriminator"]["mapping"]
    keys = {ref: key for key, ref in mapping.items()}
    typed = {**value, "required": ["type", "value"], "additionalProperties": False,
             "properties": {"type": {"enum": list(mapping)}, "value": {}},
             "oneOf": [{"allOf": [branch, {"properties": {"type": {"const": keys[branch["$ref"]]}}}]}
                       for branch in value["oneOf"]]}
    field = deepcopy(definitions["AddField"])
    field["properties"]["default_value"] = {"anyOf": [typed, {"type": "null"}]}
    return {**definitions, "AddField": field}


def _provider_fields(validator, allowed, instance, schema):
    # Some generated wrappers have properties:{} and forbid *all* keys,
    # including the discriminator. Field closure belongs to each subtype.
    if allowed is False and not schema.get("properties") and schema.get("oneOf") and schema.get("discriminator"):
        return
    yield from Draft202012Validator.VALIDATORS["additionalProperties"](validator, allowed, instance, schema)


def _provider_variant(validator, branches, instance, schema):
    # These generated DataLens unions put the discriminator in the mapping,
    # but omit its constraints from the alternatives. A valid field otherwise
    # satisfies several alternatives (e.g. direct, formula and parameter).
    discriminator = schema.get("discriminator") or {}
    key = discriminator.get("propertyName")
    tags = {"calc_mode", "mode", "native_type_class_name", "source_type"}
    if key in tags and isinstance(instance, dict) and key in instance:
        tag = instance[key]
        mapping = discriminator.get("mapping", {})
        ref = mapping.get(tag) if isinstance(tag, str) else None
        matches = [i for i, sub in enumerate(branches) if ref and sub.get("$ref") == ref]
        if len(matches) != 1:
            yield ValidationError("Unknown or ambiguous provider discriminator")
            return
        index = matches[0]
        yield from validator.descend(instance, branches[index], schema_path=index)
        return
    yield from Draft202012Validator.VALIDATORS["oneOf"](validator, branches, instance, schema)


ProviderValidator = validators.extend(Draft202012Validator, {
    "oneOf": _provider_variant,
    "pattern": _provider_pattern, "additionalProperties": _provider_fields,
})


def request_fields(schema: JSON, definitions: JSON, depth: int = 0) -> set[str]:
    """Top-level keys only. Provider property bags below this boundary stay open."""
    if depth > 16:
        return set()
    root = resolve(schema, definitions)
    keys = set(root.get("properties", {}))
    for kind in ("oneOf", "anyOf", "allOf"):
        for part in root.get(kind, []):
            keys.update(request_fields(part, definitions, depth + 1))
    return keys


def example(schema: JSON, definitions: JSON, depth: int = 0, *, variant: int = 0) -> Any:
    """Build a minimal synthetic wire shape without using provider examples or object data."""
    if depth > 32:
        raise ValueError("Recursive required schema")
    root = resolve(schema, definitions)

    def child(part: JSON) -> Any:
        return example(part, definitions, depth + 1)

    if "const" in root:
        return root["const"]
    if root.get("enum"):
        return root["enum"][0]
    for keyword in ("oneOf", "anyOf"):
        if branches := root.get(keyword):
            branch = branches[variant]
            value = child(branch)
            discriminator = root.get("discriminator", {})
            if isinstance(value, dict) and discriminator:
                field = discriminator["propertyName"]
                field_schema = resolve(branch, definitions).get("properties", {}).get(field, {})
                if "const" in field_schema:
                    value.setdefault(field, field_schema["const"])
                for name, ref in discriminator.get("mapping", {}).items():
                    if branch.get("$ref") == ref:
                        value.setdefault(field, name)
                        break
            return value
    if root.get("allOf"):
        parts = [child(sub) for sub in root["allOf"]]
        if all(isinstance(part, dict) for part in parts):
            return {key: val for part in parts for key, val in part.items()}
        return parts[0]
    kind = root.get("type")
    if isinstance(kind, list):
        kind = next((name for name in kind if name != "null"), "null")
    if kind == "object" or "properties" in root:
        properties = root.get("properties", {})
        keys = list(root.get("required", []))
        if set(properties) == {"key", "name", "workbookId"}:
            keys = ["name", "workbookId"]
        return {key: child(properties.get(key, {})) for key in keys}
    if kind == "array":
        if root.get("prefixItems"):
            return [child(item) for item in root["prefixItems"]]
        count = max(root.get("minItems", 0), min(root.get("maxItems", 1), 1))
        return [child(root.get("items", {})) for _ in range(count)]
    if kind in ("integer", "number"):
        return max(root.get("minimum", -1), root.get("exclusiveMinimum", -1) + 1,
                   min(1, root.get("maximum", 1), root.get("exclusiveMaximum", 2) - 1))
    if kind == "boolean":
        return False
    if kind == "string":
        size = root.get("minLength", 0)
        for base in ("synthetic", "1", "sample123abcd", "#ABC", 'name="synthetic"'):
            value = base.ljust(size, base[-1])[:root.get("maxLength")]
            if ProviderValidator(root).is_valid(value):
                return value
        raise ValueError("Missing synthetic string fixture")
    return None


class OperationRegistry:
    def __init__(self, operations: list[JSON], *, schemas: JSON | None = None,
                 metadata: JSON | None = None, request_guards: JSON | None = None) -> None:
        self._operations = {item["method"]: {**item, **policy(item)} for item in operations}
        self.schemas = schemas or {}
        self._request_schemas = {**self.schemas, **request_guards} if request_guards else self.schemas
        self.metadata = metadata or {}
        if self.metadata.get("installation_verified"):
            for item in self._operations.values():
                item["installation_available"] = True
        for item in self._operations.values():
            if item.get("tested_digest") == item.get("schema_digest") and item.get("tested_digest"):
                item.update(verification_status=tested_status(item["method"]), contract_tested=True)

    @classmethod
    @lru_cache(maxsize=4)
    def load(cls, installation: str = "yacloud", api_version: str = "3") -> OperationRegistry:
        if installation not in {"yacloud", "enterprise"}:
            raise ValueError("Unknown installation")
        if str(api_version) == "2":
            archive = _resource(f"{installation}-v2.json")
            current = _resource(f"{installation}-schemas.json")["schemas"]
            shared = {k: current[k] for k, checksum in archive["shared"].items()
                      if k in current and digest(current[k]) == checksum}
            if len(shared) != len(archive["shared"]):
                raise ValueError("Legacy schema drift. Rebuild the pinned legacy catalog")
            return cls(archive["operations"], schemas={**shared, **archive["schemas"]}, metadata=archive["metadata"])
        index = _resource("supported-operations.json")
        metadata = index["editions"][installation]
        if str(api_version) != metadata["api_version"]:
            raise ValueError("unsupported_version: no bundled contract for this API version")
        rows = [row for row in index["operations"] if row["installation"] == installation]
        return cls(rows, schemas=_resource(f"{installation}-schemas.json")["schemas"], metadata=metadata)

    def get(self, method: str) -> JSON:
        try:
            return deepcopy(self._operations[method])
        except KeyError as exc:
            raise KeyError(f"unsupported documented DataLens method: {method}") from exc

    def list(self) -> list[JSON]:
        return [deepcopy(item) for item in self._operations.values()]

    def catalog(self) -> JSON:
        return {"api_version": self.metadata["api_version"], "operations": self._operations, "schemas": self.schemas}

    def schema(self, method: str, *, detail: bool = False, section: str = "both") -> JSON:
        row = self.get(method)
        if method == "getDataset":
            row["adapter_note"] = (
                "Read-only metadata may include future menu tags and a null database label. "
                "An unknown selected source yields unverified_source_type and prevents replacement."
            )
        if row.get("legacy_format") and row["api_version"] == "2":
            if method in {"createWizardChart", "updateWizardChart"}:
                row["adapter_note"] = (
                    "v2 Wizard requires a verified version-15 template. Create supports 15 reviewed chart "
                    "types with confirmed GUIDs. Edit only annotation.description and supported display settings."
                )
            elif method in {"createDashboard", "updateDashboard"}:
                row["adapter_note"] = (
                    "v2 uses DashboardV1, schemeVersion 8 and a 36-column grid. "
                    "Edit the saved revision by native ID and preserve existing fields."
                )
            elif method == "updateHtmlPage":
                row["adapter_note"] = (
                    "v2 can publish a verified saved revision. Replacing content requires exact source "
                    "readback, unavailable through the archived metadata contract."
                )
        if method == "updateConnection":
            row["variant_source"] = "getConnection.type"
            if self._known_name_conflict(row):
                row["adapter_note"] = (
                    "SDK declares name both required and forbidden. The update adapter uses the observed "
                    "connector type and omits name as in the official reference. Rename separately."
                )
        roots = []
        for part in ("request", "response"):
            key = f"{part}_schema"
            schema = row.pop(key)
            if section not in {part, "both"}:
                continue
            shape = resolve(schema, self.schemas)
            roots.append(schema)
            if part == "request":
                row["required"] = list(shape.get("required", []))
                for base in shape.get("allOf", []):
                    row["required"].extend(resolve(base, self.schemas).get("required", []))
                row["example"] = row.get("example") or example(schema, self.schemas)
            if detail:
                row[key] = schema
            else:
                row[key] = {k: v for k, v in schema.items() if k in {"$ref", "type"}}
                row[key]["fields"] = sorted(request_fields(shape, self.schemas))
                row[key]["variants"] = len(shape.get("oneOf", shape.get("anyOf", [])))
        if detail:
            row["components"] = {"schemas": deepcopy(dependencies(roots, self.schemas))}
        return row

    def _known_name_conflict(self, operation: JSON, ref: str | None = None) -> bool:
        if operation.get("installation") != "enterprise":
            return False
        pinned = OperationRegistry.load("enterprise", operation["api_version"])
        if pinned.get("updateConnection").get("schema_digest") not in _UPDATE_CONNECTION_NAME_CONFLICT:
            return False
        # Additional connectors may change the enclosing operation's digest.
        # Adapt only the exact previously reviewed alternatives.
        mapping = pinned.schemas["ConnectionUpdate"]["discriminator"]["mapping"]
        for candidate in ([ref] if ref else mapping.values()):
            key = candidate.removeprefix(REF)
            original = pinned.schemas.get(key, {})
            if (candidate in mapping.values() and "name" in original.get("required", [])
                    and (original == self.schemas.get(key)
                         or operation["api_version"] == "3" and self.metadata.get("installation_verified")
                         and local_connector(key, original) == self.schemas.get(key))):
                return True
        return False

    def connection_update_schema(self, kind: str) -> JSON:
        """Resolve the subtype from getConnection. Its tag is not part of the patch."""
        if not isinstance(kind, str) or not kind:
            raise InputContractError("A confirmed connection type is required for updates")
        operation = self._operations["updateConnection"]
        root = resolve(operation["request_schema"], self.schemas)
        choices = resolve(root["properties"]["data"], self.schemas)
        ref = choices.get("discriminator", {}).get("mapping", {}).get(kind)
        branches = choices.get("oneOf") or choices.get("anyOf") or []
        # Cloud identifies the connector by component name, without a mapping.
        if ref is None and choices.get("anyOf"):
            ref = f"{REF}{kind}2"
        if not ref or not any(item.get("$ref") == ref for item in branches):
            raise InputContractError("Cannot determine the connector update contract for this installation")
        branch = deepcopy(resolve({"$ref": ref}, self.schemas))
        # The archived SDK marks 'name' required while forbidding that very
        # key. Both the on-premises reference and the SDK serializer omit
        # it. This does not alter the original source or any future schema.
        if (self._known_name_conflict(operation, ref)
                and "name" in branch.get("required", []) and "name" not in branch.get("properties", {})
                and branch.get("additionalProperties") is False):
            branch["required"].remove("name")
        return branch

    def _verified_enterprise_v3(self, method: str, schema_digest: str) -> bool:
        operation = self._operations.get(method, {})
        return (self.metadata.get("installation_verified") is True
                and operation.get("installation") == "enterprise" and operation.get("api_version") == "3"
                and operation.get("schema_digest") == schema_digest)

    @property
    def validates_parameters_in_result_schema(self) -> bool:
        return self._verified_enterprise_v3("validateDataset", _ENTERPRISE_DATASET_VALIDATION_V3)

    @property
    def enterprise_wizard_26_10(self) -> bool:
        return self._verified_enterprise_v3("createWizardChart", _ENTERPRISE_WIZARD_CREATE_V3)

    @property
    def enterprise_wizard_v3_draft(self) -> bool:
        """Local authoring before discovery or with the verified 26.10 Wizard contract."""
        if self.metadata.get("installation_verified"):
            return self.enterprise_wizard_26_10
        operation = self._operations.get("createWizardChart", {})
        return operation.get("installation") == "enterprise" and operation.get("api_version") == "3"

    @property
    def enterprise_chart_timing(self) -> bool:
        return self._verified_enterprise_v3("getChartData", _ENTERPRISE_CHART_DATA_V3)

    @property
    def omits_legacy_dataset_rls(self) -> bool:
        """Only the reviewed Enterprise v3 variant installs this request-only guard."""
        key = "DatasetContentInternal"
        return (self.metadata.get("installation_verified") is True
                and "rls" not in self.schemas.get(key, {}).get("properties", {})
                and self._request_schemas.get(key, {}).get("properties", {}).get("rls") is False)

    def _verified_enterprise_entries(self, operation: JSON) -> bool:
        if (not self.metadata.get("installation_verified") or operation.get("installation") != "enterprise"
                or operation["api_version"] != "3"):
            return False
        pinned = OperationRegistry.load("enterprise")
        schemas = [operation["request_schema"], operation["response_schema"]]
        if not all(operation[k] == pinned.get("getEntries")[k] for k in ("request_schema", "response_schema")):
            return False
        actual, expected = dependencies(schemas, self.schemas), dependencies(schemas, pinned.schemas)
        if actual == expected:
            return True
        expected["GetEntriesV2Result"] = entries_with_favorite_notice(expected["GetEntriesV2Result"])
        return digest(actual) == digest(expected)

    def _clickhouse_metadata(self, operation: JSON, value: Any, request: JSON | None) -> bool:
        return (operation.get("schema_digest") == _ENTERPRISE_CONNECTION_READ_V3
                and self.metadata.get("installation_verified") is True
                and operation["installation"] == "enterprise" and operation["api_version"] == "3"
                and isinstance(value, dict) and ("type" not in value or value["type"] == "clickhouse")
                and request is not None and bool(request.get("connectionId")) and value.get("id") == request["connectionId"]
                and all(k in value and value[k] == v for k, v in _CLICKHOUSE_READ_METADATA.items()))

    def connection_kind(self, value: JSON, request: JSON) -> str | None:
        """Resolve only the exact validated read branch, never infer type from an arbitrary db_type."""
        self.validate_response("getConnection", value, request=request)
        if self._clickhouse_metadata(self._operations["getConnection"], value, request):
            return "clickhouse"
        return value.get("type")

    def validate_response(self, method: str, value: Any, *, request: JSON | None = None) -> None:
        """Validate live envelopes. The strict schema and evidence gate stay unchanged."""
        operation = self._operations[method]
        schema = operation["response_schema"]
        if method == "getConnection" and self._clickhouse_metadata(operation, value, request):
            # The SDK reads db_type when type is absent. Never inject a tag to resolve an ambiguous union.
            # The unmodified projection must match exactly one branch and that branch must be ClickHouse.
            projected = {k: v for k, v in value.items() if k not in _CLICKHOUSE_READ_METADATA}
            checks = [schema, {"$ref": REF + "clickhouse1"}]
            validator = ProviderValidator({"components": {"schemas": self.schemas}, "allOf": checks})
            if error := next(validator.iter_errors(projected), None):
                raise _response_mismatch(method, error)
            return
        if (method == "getEntries" and (operation.get("schema_digest") == _CLOUD_ENTRIES_V3
                or self._verified_enterprise_entries(operation))
                and request is not None and request.get("includeLinks", False) is False
                and isinstance(value, dict) and isinstance(value.get("entries"), list)):
            # Validate a projection only. Keep an omitted field absent on the wire
            # and in the caller's result. An actual links value always takes priority.
            value = {**value, "entries": [
                {"links": None, **item} if isinstance(item, dict) and "links" not in item else item
                for item in value["entries"]
            ]}
        if (method not in {"getDataset", "createDataset", "updateDataset", "validateDataset"}
                or schema.get("$ref") != REF + "DatasetRead"):
            self.validate(method, value, response=True)
            return
        from datalens_dev_mcp.dataset.observed import metadata_extension

        validator = ProviderValidator({"components": {"schemas": self.schemas}, "allOf": [schema]})
        for error in validator.iter_errors(value):
            if not metadata_extension(method, error, self.schemas):
                raise _response_mismatch(method, error)
        if request is not None:
            parent = request.get("workbook_id" if method == "createDataset" else "workbookId")
            if parent is not None and "workbook_id" in value and value["workbook_id"] != parent:
                raise DataLensApiError("Dataset response belongs to a different workbook", method=method,
                                       remote_code="identity_mismatch", stage="response_validation",
                                       response_received=True, dispatch_state="dispatched")
        if method == "getDataset" and request is not None:
            from datalens_dev_mcp.api.revisions import check_dataset_fetch

            check_dataset_fetch(request, value)

    def validate(self, method: str, value: Any, *, response: bool = False,
                 connector_type: str | None = None) -> None:
        op = self._operations[method]
        schema = op["response_schema" if response else "request_schema"]
        root = resolve(schema, self.schemas)
        if not response:
            if not isinstance(value, dict) or set(value) - request_fields(root, self.schemas):
                raise InputContractError(f"{method}: unsupported request field")
            check_inputs(method, value)
            if method == "updateConnection" and connector_type is not None:
                schema = deepcopy(root)
                schema["properties"]["data"] = self.connection_update_schema(connector_type)
            if method == "createConnection":
                allowed = root.get("discriminator", {}).get("mapping")
                if allowed and (not isinstance(value.get("type"), str) or value["type"] not in allowed):
                    raise InputContractError("Unsupported connection type in this edition")
        elif not root and not isinstance(value, dict):
            if value is None and method in {"updateConnection", "deleteConnection", "deleteDataset"}:
                return
            raise DataLensApiError(f"{method}: expected object result", method=method,
                                   remote_code="invalid_response", response_received=True, stage="response_validation")
        definitions = self.schemas if response else self._request_schemas
        if method == "validateDataset" and not response and isinstance(value.get("data"), dict):
            updates = value["data"].get("updates")
            if isinstance(updates, list) and any(isinstance(a, dict) and a.get("action") == "add_field" for a in updates):
                definitions = _parameter_action_definitions(definitions)
        validator = ProviderValidator({"components": {"schemas": definitions}, "allOf": [schema]})
        error = next(validator.iter_errors(value), None)
        if error is None:
            return
        if response:
            raise _response_mismatch(method, error)
        location = "/".join(str(i) for i in error.absolute_path)
        raise InputContractError(f"{method}: request contract mismatch at /{location} ({error.validator})")


def _response_mismatch(method: str, error: ValidationError) -> DataLensApiError:
    location = "/".join(str(i) for i in error.absolute_path)
    return DataLensApiError(f"{method}: response contract mismatch at /{location} ({error.validator})",
                            method=method, remote_code="invalid_response", response_received=True,
                            stage="response_validation")


def get_method_schema(method: str, installation: str = "yacloud") -> JSON:
    return OperationRegistry.load(installation).get(method)


def list_methods(installation: str = "yacloud") -> list[JSON]:
    return OperationRegistry.load(installation).list()
