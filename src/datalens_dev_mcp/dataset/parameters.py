"""Preserve typed Dataset parameters across SDK actions and native validation results."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from copy import deepcopy
from datetime import date, datetime

from datalens_dev_mcp.api.errors import InputContractError
from datalens_dev_mcp.dataset.system_parameters import NOT_SETTABLE, reserved, validate_template

# Avoid running arbitrary regular expressions or enabling free-form SQL substitutions.
_CHOICES = re.compile(r"\^\((?:\?:)?([A-Za-z0-9_]+(?:\|[A-Za-z0-9_]+)*)\)\$")
_OPTIONS = {"name", "guid", "type", "default", "template_enabled", "value_constraint"}


def _valid_default(kind, value):
    if kind == "string":
        return isinstance(value, str)
    if kind == "integer":
        return type(value) is int
    if kind == "float":
        return type(value) is int or (type(value) is float and math.isfinite(value))
    if kind == "boolean":
        return type(value) is bool
    if isinstance(value, str):
        try:
            if kind == "date":
                return date.fromisoformat(value).isoformat() == value
            if kind == "datetime" and "T" in value:
                datetime.fromisoformat(value)
                return True
        except ValueError:
            return False
    return False


def typed_parameters(specification: Mapping) -> list[dict]:
    parameters = specification.get("parameters", [])
    enabled = specification.get("template_enabled", False)
    if type(enabled) is not bool or not isinstance(parameters, list):
        raise InputContractError("Dataset parameters must be an array and template_enabled a boolean")
    fields = specification.get("fields")
    guids, names = set(), set()
    for field in fields if isinstance(fields, list) else ():
        if not isinstance(field, Mapping):
            continue
        if (field.get("calc_mode") == "parameter" or "template_enabled" in field or "value_constraint" in field):
            raise InputContractError("Declare source parameters under dataset.parameters, separately from fields")
        if isinstance(field.get("guid"), str):
            guids.add(field["guid"])
        title = field.get("title") or field.get("name")
        if isinstance(title, str):
            names.add(title)
    for index, param in enumerate(parameters):
        path = f"Dataset parameter {index}"
        if not isinstance(param, dict) or set(param) - _OPTIONS:
            raise InputContractError(f"{path} requires a supported parameter definition")
        name, guid = param.get("name"), param.get("guid")
        if reserved(name) or reserved(guid):
            raise InputContractError(NOT_SETTABLE)
        if not isinstance(name, str) or not name.strip() or name in names:
            raise InputContractError(f"{path} requires a unique nonempty name")
        names.add(name)
        if "guid" in param:
            if not isinstance(guid, str) or not guid.strip() or guid in guids:
                raise InputContractError(f"{path} requires a unique nonempty field GUID")
            guids.add(guid)
        if not _valid_default(param.get("type"), param.get("default")):
            if param.get("type") == "date":
                raise InputContractError(f"{path} requires a calendar date in YYYY-MM-DD format")
            raise InputContractError(f"{path} requires a default matching the declared type")
        allow = param.get("template_enabled", False)
        if type(allow) is not bool or (allow and not enabled):
            raise InputContractError(f"{path} requires explicit Dataset and parameter template_enabled flags")
        if not allow and "value_constraint" not in param:
            continue
        if param["type"] == "date":
            # Only canonical calendar dates passed _valid_default. Do not translate them into string expressions.
            if "value_constraint" in param:
                raise InputContractError(f"{path} requires a native date without a string constraint")
        elif param["type"] == "string":
            limit = param.get("value_constraint")
            if (not isinstance(limit, dict) or set(limit) != {"type", "pattern"}
                    or limit["type"] != "regex" or not isinstance(limit["pattern"], str)
                    or not (match := _CHOICES.fullmatch(limit["pattern"]))
                    or param["default"] not in match.group(1).split("|")):
                raise InputContractError(
                    f"{path} requires an anchored list containing its default, e.g. ^(full|day)$. "
                    "Use ASCII letters, digits and underscores. Keep existing localized lists in the native snapshot."
                )
        else:
            raise InputContractError(f"{path} supports source templating only for a date or a constrained string")
    validate_template(specification, parameters, enabled)
    return parameters


def bind_parameter_actions(actions: list, parameters: list[dict]) -> None:
    """SDK 3.4 emits a scalar. AddField needs a tagged Value and the explicit source constraints."""
    definitions = {p["name"]: p for p in parameters}
    for op in actions:
        if op.get("action") != "add_field" or op["field"].get("calc_mode") != "parameter":
            continue
        field = op["field"]
        param = definitions.pop(field["title"], None)
        if (not param or field.get("cast") != param["type"] or field.get("default_value") != param["default"]
                or type(field.get("default_value")) is not type(param["default"])
                or ("guid" in param and param["guid"] != field.get("guid"))):
            raise InputContractError("Dataset parameter identity or default changed during compilation")
        field["default_value"] = {"type": param["type"], "value": param["default"]}
        for key in ("template_enabled", "value_constraint"):
            if key in param:
                field[key] = deepcopy(param[key])
    if definitions:
        raise InputContractError("Dataset parameter omitted during compilation")


def _native_default(field: dict) -> str:
    value = field["default_value"]["value"]
    return str(value).lower() if type(value) is bool else str(value)


def parameters_in_result_schema(payload: dict) -> dict:
    """Prepare Enterprise source parameters before add_source. Keep the original actions as evidence."""
    request = deepcopy(payload)
    data = request["data"]
    dataset = data["dataset"]
    actions = data["updates"]
    source_ids = {op["source"]["id"] for op in actions if op["action"] == "add_source"}
    template = any(op["action"] == "update_setting" and op["setting"] == {"name": "template_enabled", "value": True}
                   for op in actions)
    if template:
        # Probes start at add_source, before a later update_setting would take effect.
        dataset.update(template_enabled=True, load_preview_by_default=False)
        if dataset.get("source_features") == {}:
            del dataset["source_features"]
    updates = []
    for op in actions:
        if op["action"] == "add_field" and op["field"].get("calc_mode") == "parameter":
            field = op["field"]
            field["default_value"] = _native_default(field)
            dataset["result_schema"].append(field)
            continue
        if template:
            if op["action"] == "update_setting" and op["setting"]["name"] == "template_enabled":
                continue
            # The typed builder supplies every field. Auto-generation would duplicate their titles.
            if op["action"] == "add_source_avatar" and op["source_avatar"]["source_id"] in source_ids:
                op["disable_fields_update"] = True
            if (op["action"] == "refresh_source" and op["source"]["id"] in source_ids
                    and op["source"].get("force_update_fields") is True):
                continue
        updates.append(op)
    data["updates"] = updates
    return request


def check_parameter_result(expected: dict, actual: dict) -> None:
    """The provider returns a string default in a result_schema parameter."""
    if (actual.get("default_value") != _native_default(expected)
            or actual.get("data_type", expected["cast"]) != expected["cast"]):
        raise InputContractError("validateDataset changed a parameter type or default")
    if expected.get("template_enabled", False) is not actual.get("template_enabled", False):
        raise InputContractError("validateDataset changed a parameter's source permission")
    if ("value_constraint" in expected or expected.get("template_enabled")) and (
        actual.get("value_constraint") != expected.get("value_constraint")
    ):
        raise InputContractError("validateDataset changed a parameter constraint")
