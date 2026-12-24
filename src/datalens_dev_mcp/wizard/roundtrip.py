"""Keep typed Wizard v3 identity stable before conversion to a create request."""
from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping
from uuid import NAMESPACE_URL, uuid5

from datalens_dev_mcp.api.errors import InputContractError
from datalens_dev_mcp.dataset.contracts import field_dependencies


class WizardProjectionError(InputContractError):
    def __init__(self, code: str, path: str, message: str):
        self.code = code
        self.path = path
        super().__init__(f"{path}: {message}")


def _layer_error(path, reason):
    return WizardProjectionError("wizard_layer_identity_invalid", path, reason)


def _check_id(value, seen, path):
    if not isinstance(value, str) or not value or not value.isprintable() or value.strip() != value:
        raise _layer_error(path, "expected a nonempty printable layer ID without surrounding spaces")
    if value in seen:
        raise _layer_error(path, "duplicate layer ID")
    seen.add(value)


def _selection(value, ids, path):
    if not isinstance(value, str) or value not in ids:
        raise _layer_error(path, "select an existing layer ID")


def validate_layer_ids(visual: Mapping) -> None:
    """Validate native IDs without rewriting a saved or imported visualization."""
    if not isinstance(visual, Mapping):
        raise _layer_error("data/visualization", "expected a visualization object")
    if visual.get("type") not in ("geolayer", "combined-chart"):
        return
    path = "data/visualization"
    layers = visual.get("layers")
    if not isinstance(layers, list) or not layers:
        raise _layer_error(f"{path}/layers", "expected at least one layer")
    seen = set()
    for index, layer in enumerate(layers):
        settings = layer.get("layerSettings") if isinstance(layer, Mapping) else None
        value = settings.get("id") if isinstance(settings, Mapping) else None
        _check_id(value, seen, f"{path}/layers/{index}/layerSettings/id")
    if "selectedLayerId" in visual:
        _selection(visual["selectedLayerId"], seen, f"{path}/selectedLayerId")


def project_layers(spec: Mapping, visual: dict | None = None) -> bool:
    """Only typed drafts get new IDs. Validate the SDK result before replacing its random IDs."""
    layers = spec.get("layers")
    if not layers:
        if "selected_layer_id" in spec:
            raise _layer_error("wizard/selected_layer_id", "a layered visualization is required")
        return False
    ids, seen = [], set()
    occurrences = Counter()
    for index, layer in enumerate(layers):
        if "id" in layer:
            value = layer["id"]
        else:
            # Moving a different layer must not change this ID. Repeated identical
            # layers still need separate IDs in their original occurrence order.
            key = json.dumps([spec["visualization"], layer], sort_keys=True, allow_nan=False, separators=(",", ":"))
            occurrences[key] += 1
            value = str(uuid5(NAMESPACE_URL, f"datalens/wizard/layer/{key}/{occurrences[key]}"))
        _check_id(value, seen, f"wizard/layers/{index}/id")
        ids.append(value)
    selected = spec.get("selected_layer_id", ids[-1])
    _selection(selected, seen, "wizard/selected_layer_id")
    if visual is not None:
        validate_layer_ids(visual)
        projected = visual.get("layers", [])
        if len(projected) != len(ids) or visual.get("selectedLayerId") != projected[-1]["layerSettings"]["id"]:
            raise _layer_error("wizard/layers", "unexpected SDK layer count or selection")
        for item, value in zip(projected, ids, strict=True):
            item["layerSettings"]["id"] = value
        visual["selectedLayerId"] = selected
    return True


def _sources_error(suffix, reason):
    return WizardProjectionError("wizard_sources_mismatch", f"wizard/expected_sources{suffix}",
                                 f"/data/sources{suffix} {reason}. Check the original chart and full dataset schema.")


def _source_guids(sources, dataset_id):
    if not isinstance(sources, dict) or sources.keys() - {"datasetsIds", "updates", "filters"}:
        raise _sources_error("", "requires datasetsIds with optional updates and filters")
    if "filters" in sources and not isinstance(sources["filters"], list):
        raise _sources_error("/filters", "must be an array")
    if not isinstance(dataset_id, str) or sources.get("datasetsIds") != [dataset_id]:
        raise _sources_error("/datasetsIds", "must match the single concrete dataset")
    updates = sources.get("updates", [])
    if not isinstance(updates, list):
        raise _sources_error("/updates", "must be an array")
    guids = set()
    for index, item in enumerate(updates):
        path = f"/updates/{index}"
        if not isinstance(item, dict) or set(item) != {"action", "field"} or not isinstance(item["field"], dict):
            raise _sources_error(path, "requires one action and field")
        if item["action"] not in ("update_field", "add_field"):
            raise _sources_error(path + "/action", "is unsupported")
        guid = item["field"].get("guid")
        if not isinstance(guid, str) or not guid.strip() or guid in guids:
            raise _sources_error(path + "/field/guid", "must be unique and nonempty")
        guids.add(guid)
    return guids


def _match(generated, expected, path=""):
    """Report only paths in the SDK projection. Never echo supplied defaults or formulas."""
    if isinstance(generated, dict) and isinstance(expected, dict):
        for key, value in generated.items():
            child = path + "/" + key.replace("~", "~0").replace("/", "~1")
            if key not in expected:
                raise _sources_error(child, "is missing from the supplied snapshot")
            _match(value, expected[key], child)
        if expected.keys() - generated.keys():
            raise _sources_error(path, "has unexpected fields in the supplied snapshot")
    elif isinstance(generated, list) and isinstance(expected, list):
        for index, (left, right) in enumerate(zip(generated, expected)):
            _match(left, right, f"{path}/{index}")
        if len(generated) != len(expected):
            raise _sources_error(f"{path}/{min(len(generated), len(expected))}", "has no matching item")
    elif type(generated) is not type(expected) or generated != expected:
        raise _sources_error(path, "differs from the SDK projection")


def _field_ids(node):
    if isinstance(node, dict):
        if isinstance(node.get("guid"), str):
            yield node["guid"]
        for child in node.values():
            yield from _field_ids(child)
    elif isinstance(node, list):
        for child in node:
            yield from _field_ids(child)


def project_sources(spec: Mapping, data: dict | None = None, dataset=None) -> bool:
    """The caller can constrain the projection but cannot inject fields or override defaults."""
    if "expected_sources" not in spec:
        return False
    expected = spec["expected_sources"]
    keep = _source_guids(expected, spec["dataset_id"])
    if data is None:
        return False
    generated = data["sources"]
    current = _source_guids(generated, dataset.id)
    if current == keep and ("updates" in generated) == ("updates" in expected):
        _match(generated, expected)
        return False
    parameters = {p.guid for p in dataset.parameters}
    schema = [*dataset.result_schema, *spec.get("local_fields", [])]
    fields = {field["guid"]: field for field in schema}
    selected = set(_field_ids(data["visualization"])) | set(_field_ids(generated.get("filters")))
    selected.update(field["guid"] for field in spec.get("local_fields", []))
    referenced, resolved = field_dependencies(fields, selected)
    updates = []
    for index, update in enumerate(generated.get("updates", [])):
        field = update["field"]
        guid = field["guid"]
        if (guid not in keep and update["action"] == "update_field" and field.get("calc_mode") == "parameter"
                and field.get("datasetId") == dataset.id and guid in parameters):
            if not resolved or len(fields) != len(schema):
                raise _sources_error(f"/updates/{index}/field/guid", "cannot be omitted with unresolved dependencies")
            if guid in referenced:
                raise _sources_error(f"/updates/{index}/field/guid", "is required by a chart field")
            continue
        updates.append(update)
    projected = {key: value for key, value in generated.items() if key != "updates"}
    if updates or "updates" in expected:
        projected["updates"] = updates
    _match(projected, expected)
    data["sources"] = projected
    return True
