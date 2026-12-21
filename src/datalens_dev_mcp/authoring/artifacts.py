"""Local JSON artifacts are data, never executable scripts or instructions."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from copy import deepcopy
from pathlib import Path
from typing import Any

from datalens_dev_mcp.api.private import create_private, private_temp

_SAFE_ARTIFACT_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def write_private_json(path: Path, value: Any) -> None:
    """Publish a complete JSON artifact with private permissions, including replacements."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, temporary = private_temp(prefix=".artifact-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, sort_keys=True, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def default_recipe_artifact_root() -> Path:
    """Locate the private parent of automatically issued recipe bundles."""
    state_home = os.environ.get("XDG_STATE_HOME")
    state_root = Path(state_home).expanduser() if state_home else Path.home() / ".local" / "state"
    root = state_root / "datalens-dev-mcp" / "recipe-artifacts"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    return root


def write_recipe_bundle(root: Path, recipe_id: str, draft: dict, renderer: str | None) -> dict[str, str]:
    """Reserve a fresh directory per compilation, even for concurrent calls sharing a parent."""
    root = root.expanduser().resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    safe_name = _SAFE_ARTIFACT_NAME.sub("-", recipe_id).strip("-._")[:48] or "recipe"
    directory = Path(tempfile.mkdtemp(prefix=f"{safe_name}-", dir=root))
    try:
        destination = directory / "draft.json"
        write_private_json(destination, draft)
        paths = {"draft.json": str(destination)}
        if renderer:
            asset = directory / "renderer.js"
            with os.fdopen(create_private(asset), "w", encoding="utf-8", newline="\n") as stream:
                stream.write(renderer)
            paths["renderer.js"] = str(asset)
        return paths
    except Exception:
        shutil.rmtree(directory, ignore_errors=True)
        raise


def artifact_reference(path: str) -> dict[str, str]:
    """Bind the reference to the exact bytes read by all later operations."""
    with Path(path).open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"artifact_path": path, "artifact_sha256": digest}


def _check_scope(document: dict[str, Any]) -> dict[str, Any]:
    from datalens_dev_mcp.config import DataLensConfig

    if "provider_scope" in document and document["provider_scope"] != DataLensConfig.from_env().scope_id():
        raise ValueError("scope_mismatch: reopen the original installation and account for this draft")
    return document


def resolve_artifact(value: dict[str, Any]) -> dict[str, Any]:
    if "artifact_path" not in value:
        if "artifact_sha256" in value:
            raise ValueError("artifact_sha256 requires artifact_path")
        return _check_scope(deepcopy(value))
    if set(value) - {"artifact_path", "artifact_sha256", "client_ref", "depends_on"}:
        raise ValueError("artifact references allow only artifact_path, artifact_sha256, client_ref and depends_on")
    raw = value["artifact_path"]
    if not isinstance(raw, str) or not raw:
        raise ValueError("artifact_path must be a nonempty absolute local path")
    path = Path(raw).expanduser()
    if not path.is_absolute():
        raise ValueError("artifact_path must be absolute")
    content = path.read_bytes()
    if "artifact_sha256" in value and hashlib.sha256(content).hexdigest() != value["artifact_sha256"]:
        raise ValueError("artifact_sha256 mismatch; review the changed local bytes before applying")
    document = json.loads(content.decode("utf-8"))
    if not isinstance(document, dict) or "artifact_path" in document:
        raise ValueError("artifact must contain one concrete JSON object, not another reference")
    _check_scope(document)
    for key in ("client_ref", "depends_on"):
        if key in value:
            document[key] = deepcopy(value[key])
    return document
