"""Guard the gap between SDK validation and a typed Dataset create."""

from __future__ import annotations

from copy import deepcopy

from datalens_sdk.converter.dataset import DatasetConverter
from datalens_sdk.domain.specs.raw_resource import RawCreateSpec

from datalens_dev_mcp.api.errors import InputContractError
from datalens_dev_mcp.dataset.contracts import dataset_validation_summary, dataset_workbook_context
from datalens_dev_mcp.dataset.parameters import (
    bind_parameter_actions,
    check_parameter_result,
    parameters_in_result_schema,
)


def _index(state: dict, key: str, identifier: str) -> dict:
    rows = state.get(key)
    if not isinstance(rows, list) or not rows:
        raise InputContractError(f"validateDataset returned no {key}")
    result = {}
    for row in rows:
        identity = row.get(identifier) if isinstance(row, dict) else None
        if not isinstance(identity, str) or not identity or identity in result:
            raise InputContractError(f"validateDataset returned a missing or duplicate {key}.{identifier}")
        if row.get("valid") is False or row.get("disabled") is True:
            raise InputContractError(f"validateDataset returned an invalid or disabled {key} component")
        result[identity] = row
    return result


def _check_actions(actions: list, state: dict, *, exact_fields: bool = False) -> None:
    status = dataset_validation_summary(state)["status"]
    if status == "invalid":
        raise InputContractError("validateDataset returned component errors")
    if exact_fields and status != "valid":
        raise InputContractError("validateDataset did not confirm the requested sources and fields")
    sources = _index(state, "sources", "id")
    avatars = _index(state, "source_avatars", "id")
    fields = _index(state, "result_schema", "guid")
    if exact_fields and set(fields) != {op["field"]["guid"] for op in actions if op["action"] == "add_field"}:
        raise InputContractError("validateDataset changed the set of requested field GUIDs")
    if set(sources) != {op["source"]["id"] for op in actions if op["action"] == "add_source"}:
        raise InputContractError("validateDataset changed the set of requested sources")
    joined = [op["avatar_relation"] for op in actions if op["action"] == "add_avatar_relation"]
    if joined:
        relations = _index(state, "avatar_relations", "id")
        avatar_ids = {op["source_avatar"]["id"] for op in actions if op["action"] == "add_source_avatar"}
        if set(relations) != {row["id"] for row in joined} or set(avatars) != avatar_ids:
            raise InputContractError("validateDataset changed the requested source avatars or relations")
        for relation in joined:
            actual = relations[relation["id"]]
            if (actual.get("required") is not relation["required"]
                    or any(actual.get(k) != relation[k] for k in ("join_type", "left_avatar_id", "right_avatar_id", "conditions"))):
                raise InputContractError("validateDataset changed the authored join or its required flag")
    settings = {op["setting"]["name"]: op["setting"]["value"] for op in actions if op["action"] == "update_setting"}
    if state.get("template_enabled", False) is not settings.get("template_enabled", False):
        raise InputContractError("validateDataset changed Dataset source templating")
    enabled = {a["field"]["guid"] for a in actions if a["action"] == "add_field" and a["field"].get("template_enabled")}
    if enabled != {guid for guid, field in fields.items() if field.get("template_enabled")}:
        raise InputContractError("validateDataset changed which parameters may be used by the source")
    for op in actions:
        if op["action"] == "add_source":
            expected = op["source"]
            actual = sources[expected["id"]]
            if any(actual.get(key) != expected[key] for key in ("connection_id", "source_type")):
                raise InputContractError("validateDataset changed the connection or source type")
            if joined and actual.get("title") != expected["title"]:
                raise InputContractError("validateDataset changed a source alias")
            params = actual.get("parameters") or {}
            if any(params.get(k) != v for k, v in expected.get("parameters", {}).items()):
                raise InputContractError("validateDataset changed source parameters")
        if op["action"] == "add_source_avatar":
            expected = op["source_avatar"]
            actual = avatars.get(expected["id"], {})
            if actual.get("source_id") != expected["source_id"]:
                raise InputContractError("validateDataset lost a source avatar or changed its binding")
            if joined and (actual.get("is_root") is not expected["is_root"] or actual.get("title") != expected["title"]):
                raise InputContractError("validateDataset changed the root or title of a source avatar")
        if op["action"] in ("add_field", "update_field"):
            expected = op["field"]
            actual = fields.get(expected["guid"])
            if actual is None:
                raise InputContractError("validateDataset omitted an authored field GUID")
            if "hidden" in expected and actual.get("hidden", False) is not expected["hidden"]:
                raise InputContractError("validateDataset changed an authored field's visibility")
            if expected.get("calc_mode") == "parameter":
                check_parameter_result(expected, actual)
            elif "default_value" in expected and expected["default_value"] != actual.get("default_value"):
                raise InputContractError("validateDataset changed an authored field default")
            for key in (
                "title",
                "description",
                "calc_mode",
                "source",
                "avatar_id",
                "formula",
                "cast",
                "aggregation",
                "parameter_type",
            ):
                if key in expected and expected[key] != actual.get(key):
                    raise InputContractError(f"validateDataset changed an authored field's {key}")
            if "type" in expected and str(actual.get("type", "")).lower() != expected["type"].lower():
                raise InputContractError("validateDataset changed a field role")


def check_create_policies(state: object) -> None:
    """SDK 3.4 strips every top-level rls* field except rls2 during creation."""
    if not isinstance(state, dict):
        raise InputContractError("Dataset creation requires a complete dataset object")
    for key, value in state.items():
        if isinstance(key, str) and key.startswith("rls") and key != "rls2" and not (key == "rls" and value == {}):
            raise InputContractError("The Dataset create converter cannot preserve this rls policy")


def validated_dataset_builder(client, builder, api, validation_registry, create_registry, *, parameters):
    """Freeze the validated state and use SDK raw creation once, without a second validation round trip."""
    spec = builder.to_spec()
    payload = DatasetConverter.from_domain_create_validate_step(
        sources=spec.sources,
        relations=spec.relations,
        existing_state=None,
        refresh_sources=not spec.relations,
        actions=spec.actions,
    )
    actions = payload["data"]["updates"]
    if spec.relations:
        # SDK 3.4 marks every avatar as a root. Use the declared LEFT endpoint,
        # and let only the authored fields claim names shared by sources.
        roots = {relation["left_avatar_id"] for relation in spec.relations}
        if len(roots) != 1:
            raise InputContractError("Joined sources must have a common root")
        for op in actions:
            if op["action"] == "add_source_avatar":
                avatar = op["source_avatar"]
                avatar["is_root"] = avatar["id"] in roots
                op["disable_fields_update"] = True
    bind_parameter_actions(actions, parameters)
    workbook_id = spec.location.value if spec.location.kind == "workbook" else None
    payload.update(dataset_workbook_context(validation_registry, "validateDataset", workbook_id))
    template = any(op.get("setting") == {"name": "template_enabled", "value": True} for op in actions)
    native_parameters = (bool(parameters) or template) and validation_registry.validates_parameters_in_result_schema
    if native_parameters:
        payload = parameters_in_result_schema(payload)
    validation_registry.validate("validateDataset", payload)
    reply = api.read("validateDataset", payload)
    validation_registry.validate_response("validateDataset", reply, request=payload)
    state = deepcopy(reply["dataset"])
    _check_actions(actions, state, exact_fields=native_parameters or bool(spec.relations))
    state["description"] = spec.description
    check_create_policies(state)
    state = DatasetConverter.apply_rls2_changes(state, spec.rls2_changes)
    # SDK requires a local source identity when importing a snapshot. Only
    # name, location and validated content are serialized to the provider.
    snapshot = {"id": "validated-template", "dataset": state}
    args = {"response_snapshot": snapshot, "name": spec.name, "location": spec.location}
    body = DatasetConverter.from_raw_create(RawCreateSpec(**args)).to_payload()
    if body.get("workbook_id") != workbook_id:
        raise InputContractError("Validated and created Dataset destinations must match")
    if spec.relations and any(body["dataset"].get(k) != state.get(k)
                              for k in ("sources", "source_avatars", "avatar_relations", "result_schema")):
        raise InputContractError("The Dataset converter changed the validated join or its fields")
    if (parameters or template) and (body["dataset"].get("template_enabled") != state.get("template_enabled")
                       or body["dataset"].get("result_schema") != state.get("result_schema")):
        raise InputContractError("The Dataset converter changed the validated parameter contract")
    create_registry.validate("createDataset", body)
    return client.raw.create.dataset(**args), {"name": spec.name, "dataset": body["dataset"]}
