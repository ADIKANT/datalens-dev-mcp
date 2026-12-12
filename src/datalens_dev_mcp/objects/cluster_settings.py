"""Compile explicit cluster settings to the exact provider fields and update masks."""

from __future__ import annotations

import re
from copy import deepcopy
from urllib.parse import urlsplit

from datalens_dev_mcp.api.errors import DataLensSafetyError, InputContractError
from datalens_dev_mcp.api.private import private_json
from datalens_dev_mcp.api.vault import directory

_MASK = {
    "labels": "labels",
    "logging": "logging",
    "catalogs": "catalogs",
    "catalogsConfig": "catalogs_config",
    "resourcePools": "resource_pools",
    "workerConfig": "worker_config",
    "dependencies": "dependencies",
    "retryPolicy": "retry_policy",
    "trinoVersion": "trino_version",
    "gitSync": "git_sync",
    "cloudEnvironmentStorage": "cloud_environment_storage",
}


def _git(runtime, source):
    alias = source["credential_handle"]
    if not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_-]{0,63}", alias):
        raise InputContractError("Use a credential handle from the private Airflow key directory")
    auth = private_json(directory(runtime) / ("airflow-" + alias + ".json"), limit=65536)
    repo = source["repo"]
    if auth.pop("repository", None) != repo or auth.pop("scope", None) != runtime.config.scope_id():
        raise DataLensSafetyError("Git credentials must be bound to this repository and provider scope")
    parsed = urlsplit(repo)
    if parsed.query or parsed.fragment or parsed.password or any(c.isspace() for c in repo):
        raise DataLensSafetyError("Use a clean repository URL without inline credentials")
    if set(auth) == {"usernamePassword"}:
        if parsed.scheme != "https" or parsed.username or not parsed.hostname or not parsed.path:
            raise DataLensSafetyError("Username credentials require the exact reviewed HTTPS repository")
    elif set(auth) == {"sshKey"}:
        if not (
            (parsed.scheme == "ssh" and parsed.hostname and parsed.path)
            or re.fullmatch(r"git@[A-Za-z0-9.-]+:[A-Za-z0-9./_-]+", repo)
        ):
            raise DataLensSafetyError("SSH credentials require the reviewed SSH repository")
    else:
        raise DataLensSafetyError("The protected credential record must define one Git authentication method")
    path = source["sub_path"]
    if path.startswith("/") or "\\" in path or ".." in path.split("/"):
        raise InputContractError("DAG subdirectory must be inside the selected repository")
    return {"repo": repo, "branch": source["branch"], "subPath": path, **auth}


def _pool(spec):
    if "size" in spec:
        scale = {"fixedScale": {"size": str(spec["size"])}}
    else:
        if not spec["min_size"] <= spec["initial_size"] <= spec["max_size"]:
            raise InputContractError("Spark pools require min_size <= initial_size <= max_size")
        scale = {
            "autoScale": {
                "initialSize": str(spec["initial_size"]),
                "minSize": str(spec["min_size"]),
                "maxSize": str(spec["max_size"]),
            }
        }
    return {"resourcePresetId": spec["preset_id"], "scalePolicy": scale}


def _strip_scale(item):
    value = deepcopy(item)
    value["scalePolicy"].pop("scaleType", None)
    return value


def view(row):
    """Only stable, reviewable settings. Drop managed status, URL and wire-only discriminators."""
    values = {
        k: row[k]
        for k in (
            "collectionId",
            "cloudEnvironmentId",
            "name",
            "description",
            "labels",
            "catalogs",
            "gitSync",
            "cloudEnvironmentStorage",
        )
        if k in row
    }
    config = row["config"]
    values.update(
        {
            k: config[k]
            for k in ("trinoVersion", "sparkVersion", "logging", "retryPolicy", "catalogsConfig")
            if k in config
        }
    )
    if "workerConfig" in config:
        values["workerConfig"] = _strip_scale(config["workerConfig"])
    if "resourcePools" in config:
        values["resourcePools"] = {k: _strip_scale(item) for k, item in config["resourcePools"].items()}
    if "dependencies" in config:
        values.update(config["dependencies"])
    return values


def _settings(runtime, change, current):
    fields = {}
    engine = change["engine"]
    if "logging" in change:
        fields["logging"] = {"enabled": change["logging"]}
    if "version" in change:
        fields[engine + "Version"] = change["version"]
    if "catalog_ids" in change:
        fields["catalogsConfig" if engine == "trino" else "catalogs"] = [
            {"catalogId": c} for c in change["catalog_ids"]
        ]
    if "workers" in change:
        spec = change["workers"]
        if spec["min_count"] > spec["max_count"]:
            raise InputContractError("Trino worker minimum exceeds its maximum")
        fields["workerConfig"] = {
            "resources": {"resourcePresetId": spec["preset_id"]},
            "scalePolicy": {"autoScale": {"minCount": str(spec["min_count"]), "maxCount": str(spec["max_count"])}},
        }
    if "retry_policy" in change:
        fields["retryPolicy"] = {"policy": change["retry_policy"]}
    if "driver" in change or "executor" in change:
        pools = deepcopy(current.get("resourcePools", {}))
        for key in ("driver", "executor"):
            if key in change:
                pools[key] = _pool(change[key])
        fields["resourcePools"] = pools
    if "pip_packages" in change or "deb_packages" in change:
        deps = {}
        for key, field in (("pip_packages", "pipPackages"), ("deb_packages", "debPackages")):
            if key in change:
                packages = change[key]
                if any(re.search(r"\s|://|@|^--|[/\\]", k) for k in packages):
                    raise InputContractError(
                        "Use reviewed package names and versions without inline repository credentials"
                    )
                deps[field] = packages
            elif engine == "spark" and field in current:
                deps[field] = current[field]
        fields["dependencies"] = deps
    if "git_sync" in change:
        fields["gitSync"] = _git(runtime, change["git_sync"])
    if change.get("environment_storage"):
        fields["cloudEnvironmentStorage"] = {}
    return fields


def compile_change(runtime, change, row):
    engine = change["engine"]
    action = change["action"]
    identifier = change.get("cluster_id")
    before = view(row) if row else {}
    expected = dict(before)
    if action == "delete":
        return {"id": identifier}, {}
    if action in {"start", "stop"}:
        return {"clusterId": identifier}, expected
    if action in {"attach_catalog", "detach_catalog"}:
        obj = {"catalogId": change["catalog_id"]}
        current = list(before["catalogsConfig"])
        if action == "attach_catalog":
            if obj in current:
                raise InputContractError("Catalog is already attached")
            expected["catalogsConfig"] = [*current, obj]
            return {"clusterId": identifier, "catalog": obj}, expected
        if obj not in current:
            raise InputContractError("Catalog is not attached")
        current.remove(obj)
        expected["catalogsConfig"] = current
        return {"clusterId": identifier, **obj}, expected
    fields = _settings(runtime, change, before)
    if "labels" in change or "remove_label_keys" in change:
        labels = {**before.get("labels", {}), **change.get("labels", {})}
        for label in change.get("remove_label_keys", []):
            if label not in before["labels"] or label in change.get("labels", {}):
                raise InputContractError("Review the exact labels to remove")
            del labels[label]
        fields["labels"] = labels
    for key, value in fields.items():
        if key == "dependencies":
            expected.update(value)
        elif key == "gitSync":
            expected.pop("cloudEnvironmentStorage", None)
            expected[key] = {k: value[k] for k in ("repo", "branch", "subPath")}
        else:
            if key == "cloudEnvironmentStorage":
                expected.pop("gitSync", None)
            expected[key] = value
    if action == "create":
        root = {
            "name": change["name"],
            "cloudEnvironmentId": change["environment_id"],
            "collectionId": change["collection_id"],
        }
        if "description" in change:
            root["description"] = change["description"]
        expected.update(root)
        if engine == "spark":
            for k in ("labels", "catalogs"):
                if k in fields:
                    root[k] = fields.pop(k)
            root["config"] = fields
        else:
            root.update(fields)
        return root, expected
    if not fields or expected == before and "gitSync" not in fields:
        raise InputContractError("The selected cluster settings are unchanged")
    paths = []
    for k in fields:
        if engine == "airflow" and k == "dependencies":
            paths.extend("dependencies." + p for p in ("deb_packages", "pip_packages") if p in change)
        else:
            paths.append(_MASK[k])
    return {"id": identifier, **fields, "updateMask": {"paths": sorted(paths)}}, expected
