"""Server-provided context is readable in expressions and never a writable input."""
import re
from collections.abc import Mapping

from datalens_dev_mcp.api.errors import InputContractError

CONTEXT = frozenset({"_sys.user_language", "_sys.user_timezone", "_sys.today"})
SYSTEM_PARAMETERS = CONTEXT | {"_sys.user_id", "_sys.last_cache_invalidation"}
CLOUD_CONTEXT = SYSTEM_PARAMETERS - CONTEXT
NOT_SETTABLE = "DataLens supplies system parameter values. Remove the override and keep only the reference."
UNKNOWN = "Unknown system parameter. Check the name and availability on this DataLens installation."


def reserved(value):
    return isinstance(value, str) and value.strip().startswith("_sys.")


def template_keys(value):
    return {token.strip() for token in re.findall(r"\{\{([^{}]+)\}\}", value)} if isinstance(value, str) else set()


def validate_template(specification, parameters, enabled):
    """Do not manufacture user fields to enable a template that uses only server context."""
    sources = specification.get("sources", [specification.get("source")])
    keys = set()
    for source in sources if isinstance(sources, list) else ():
        values = source.get("parameters") if isinstance(source, Mapping) else None
        if isinstance(values, Mapping):
            for value in values.values():
                keys.update(template_keys(value))
    if any(reserved(name) and name not in SYSTEM_PARAMETERS for name in keys):
        raise InputContractError(UNKNOWN)
    system = keys & SYSTEM_PARAMETERS
    ordinary = {p["name"] for p in parameters if p.get("template_enabled")}
    if system and not enabled:
        raise InputContractError("Enable dataset source templating for a system parameter reference")
    if enabled and not ordinary and not system:
        raise InputContractError("Enable a constrained source parameter before enabling Dataset templating")
    if system and keys - ordinary - system:
        raise InputContractError("Declare and constrain each additional user parameter in the source template")


def _parameter_key(value):
    if isinstance(value, Mapping):
        return next((k for k in value if reserved(k)), None)
    if isinstance(value, list):
        for item in value:
            if isinstance(item, Mapping) and (reserved(item.get("guid")) or reserved(item.get("name"))):
                return "guid" if reserved(item.get("guid")) else "name"
    return None


def dashboard_override(value):
    """Check only parameter bindings, never the user's display text or a literal value."""
    queue = [("", value)]
    while queue:
        prefix, parent = queue.pop()
        if isinstance(parent, list):
            queue.extend((f"{prefix}{i}/", row) for i, row in enumerate(parent))
        elif isinstance(parent, Mapping):
            for key, item in parent.items():
                if key in {"params", "defaults", "globalParams", "global_params", "parameters"}:
                    if _parameter_key(item):
                        return prefix + key
                elif key in {"param_name", "paramName", "fieldName", "field"} and reserved(item):
                    return prefix + key
                elif isinstance(item, (Mapping, list)):
                    queue.append((prefix + key + "/", item))
    return None


def check_inputs(method, body):
    if method in ("getChartData", "getDatasetData", "getDashScreenshot", "getChartScreenshot"):
        if _parameter_key(body.get("params")) or _parameter_key(body.get("queryParams")):
            raise InputContractError(NOT_SETTABLE)
    elif method in ("createDashboard", "updateDashboard"):
        if path := dashboard_override(body):
            raise InputContractError(path + " " + NOT_SETTABLE)
    elif method in ("createSubscription", "updateSubscription"):
        content = body.get("content")
        if isinstance(content, Mapping) and (path := dashboard_override(content.get("options"))):
            raise InputContractError("content/options/" + path + " " + NOT_SETTABLE)
    elif method in ("validateDataset", "createDataset", "updateDataset"):
        data = body.get("data", body)
        state = data.get("dataset") if isinstance(data, Mapping) else None
        fields = state.get("result_schema") if isinstance(state, Mapping) else None
        if isinstance(fields, list) and any(
                isinstance(f, Mapping) and f.get("calc_mode") == "parameter" and (
                    reserved(f.get("guid")) or reserved(f.get("title"))) for f in fields):
            raise InputContractError(NOT_SETTABLE)
