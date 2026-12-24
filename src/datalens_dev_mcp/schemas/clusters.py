"""Finite compute actions. Each engine owns an independent configuration model."""

from datalens_dev_mcp.schemas.domain import BOOL, STR, action_tool
from datalens_dev_mcp.schemas.platform import LABELS
from datalens_dev_mcp.schemas.preview import reviewed_tool


def _record(fields, *required):
    return {"type": "object", "properties": fields, "required": list(required or fields), "additionalProperties": False}


SERIES = {"type": "array", "items": STR, "uniqueItems": True}
CATALOG_IDS = {**SERIES, "maxItems": 100}
PRESET = {"preset_id": STR}
SIZE = {"type": "integer", "minimum": 1, "maximum": 100}
AUTOSIZE = {**SIZE, "minimum": 0}
POOL = {
    "oneOf": [
        _record({**PRESET, "size": SIZE}),
        _record({**PRESET, "min_size": AUTOSIZE, "max_size": SIZE, "initial_size": AUTOSIZE}),
    ]
}
PACKAGES = {"deb_packages": SERIES, "pip_packages": SERIES}
TRINO = {
    "workers": _record(
        {
            **PRESET,
            "min_count": {"type": "integer", "minimum": 0, "maximum": 64},
            "max_count": {"type": "integer", "minimum": 1, "maximum": 64},
        }
    ),
    "retry_policy": {"enum": ["QUERY", "TASK"]},
    "version": STR,
    "logging": BOOL,
    "catalog_ids": CATALOG_IDS,
}
SPARK = {
    "driver": POOL,
    "executor": POOL,
    **PACKAGES,
    "logging": BOOL,
    "catalog_ids": CATALOG_IDS,
}
AIRFLOW = {
    **PACKAGES,
    "environment_storage": {"const": True},
    "git_sync": _record(
        {
            "repo": STR,
            "branch": STR,
            "sub_path": {"type": "string"},
            "credential_handle": {"type": "string", "pattern": "^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"},
        }
    ),
}
ENGINE = {"engine": {"enum": ["trino", "spark", "airflow"]}}
BASE = {**ENGINE, "collection_id": STR, "environment_id": STR, "name": STR}
NEW = {**BASE, "description": {"type": "string"}, "labels": LABELS}
EXISTING = {**ENGINE, "cluster_id": STR}
EXTRA_LABELS = {"labels": LABELS, "remove_label_keys": {**SERIES, "minItems": 1}}
POWER = {"engine": {"enum": ["trino", "spark"]}, "cluster_id": STR}
BIND = {"engine": {"const": "trino"}, "cluster_id": STR, "catalog_id": STR}
BOTH = {**TRINO, **SPARK, **AIRFLOW}


def _branch(action, engine, allowed, required=()):
    base = NEW if action == "create" else EXISTING
    fields = {
        "engine": {"const": engine},
        "action": {"const": action},
        **{k: {} for k in set(base).union(allowed) - {"engine"}},
    }
    return {"properties": dict(sorted(fields.items())), "required": list(required), "additionalProperties": False}


PLAN = action_tool(
    "dl_cluster_preview",
    "Review a single cluster action, applicable presets, attached catalogs, running tasks, access and billing impact. Cluster IDs are DataLens entry IDs.",
    {
        "create": ({**NEW, **BOTH}, tuple(BASE)),
        "update": ({**EXISTING, **BOTH, **EXTRA_LABELS}, tuple(EXISTING)),
        "start": (POWER, tuple(POWER)),
        "stop": (POWER, tuple(POWER)),
        "delete": (EXISTING, tuple(EXISTING)),
        "attach_catalog": (BIND, tuple(BIND)),
        "detach_catalog": (BIND, tuple(BIND)),
    },
    rules={
        "if": {"properties": {"action": {"enum": ["create", "update"]}}},
        "then": {
            "oneOf": [
                _branch("create", "trino", TRINO, ("workers",)),
                _branch("update", "trino", TRINO),
                _branch("create", "spark", {**SPARK, "version": STR}, ("driver", "executor")),
                _branch("update", "spark", {**SPARK, **EXTRA_LABELS}),
                {
                    **_branch("create", "airflow", AIRFLOW),
                    "oneOf": [{"required": ["git_sync"]}, {"required": ["environment_storage"]}],
                },
                {**_branch("update", "airflow", AIRFLOW), "not": {"required": ["git_sync", "environment_storage"]}},
            ]
        },
    },
)
CLUSTERS_TOOLS = [
    PLAN,
    reviewed_tool(
        "dl_cluster_apply",
        "Submit only the reviewed infrastructure change. Verify the Lakehouse operation and resource separately.",
        PLAN,
        extra={
            **{
                flag: BOOL
                for flag in (
                    "allow_cost",
                    "allow_disruption",
                    "allow_data_loss",
                    "allow_catalog_access",
                    "allow_code_execution",
                    "allow_credential_use",
                    "allow_software_install",
                    "resources_verified",
                    "active_workloads_checked",
                )
            },
            "confirmed_delete": STR,
        },
    ),
]
