"""Bound all object keys to one environment's bucket. No URL or byte transfer during inspection."""

from urllib.parse import unquote

from datalens_dev_mcp.api.errors import DataLensSafetyError, InputContractError
from datalens_dev_mcp.api.platform_sdk import storage
from datalens_dev_mcp.objects import environments
from datalens_dev_mcp.objects.navigation import invalid
from datalens_dev_mcp.objects.platform_access import page, require


def object_path(path, *, prefix=False):
    """An object key is relative UTF-8 data, never an absolute URL or filesystem path."""
    if (
        not path
        or len(path.encode("utf8")) > 1024
        or unquote(path) != path
        or any(ord(c) < 32 or ord(c) == 127 for c in path)
    ):
        raise InputContractError("Expected a literal bucket object key of up to 1024 UTF-8 bytes")
    normalized = path.removesuffix("/") if prefix else path
    if any(c in path for c in "\\?#") or "://" in path or any(k in ("", ".", "..") for k in normalized.split("/")):
        raise InputContractError("Use a relative object key inside the selected bucket")
    return path


def parent(runtime, identifier):
    env = environments.get(runtime, identifier, ready=True)
    if env.get("storage") is None:
        raise DataLensSafetyError("Storage is not configured for the selected environment")
    return env


def metadata(runtime, environment_id, path):
    row = storage(runtime).get_metadata({"cloudEnvironmentId": environment_id, "path": path})
    if not row["size"].isascii() or not row["size"].isdigit():
        raise invalid("Unknown bucket object size")
    return {"size": int(row["size"]), "last_modified": row.get("lastModified")}


def read(runtime, action, environment_id, **data):
    require(runtime, "getBucketObjectMetadata" if action == "metadata" else "listBucketObjects")
    path = (
        object_path(data["path"])
        if action == "metadata"
        else object_path(data["prefix"], prefix=True)
        if data.get("prefix")
        else ""
    )
    parent(runtime, environment_id)
    if action == "metadata":
        return {"ok": True, "environment_id": environment_id, "path": path, **metadata(runtime, environment_id, path)}
    args = {"cloudEnvironmentId": environment_id, "pageSize": data.get("page_size", 100)}
    if path:
        args["prefix"] = path
    if data.get("page_token"):
        args["pageToken"] = data["page_token"]
    result = page(storage(runtime).list(args), "keys", args)
    if any(not k.startswith(path) for k in result["items"]):
        raise invalid("Object outside the requested prefix")
    return result
