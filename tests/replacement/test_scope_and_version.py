"""Prepared drafts and live capability evidence stay in the selected installation."""
import json
from copy import deepcopy
from pathlib import Path

import pytest
from private_files import assert_private

from datalens_dev_mcp.api.discovery import InstallationCapabilities
from datalens_dev_mcp.authoring.artifacts import resolve_artifact
from datalens_dev_mcp.config import DataLensConfig
from datalens_dev_mcp.server import dl_compile_recipe
from tests.replacement.test_enterprise_installation import spec


def test_compiled_draft_cannot_be_reused_across_selected_installations(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    cloud = tmp_path / "cloud.env"
    cloud.write_text("DATALENS_INSTALLATION=yacloud\nDATALENS_ORG_ID=sample\nDATALENS_IAM_TOKEN=opaque-token\n")
    other = tmp_path / "enterprise.env"
    other.write_text("DATALENS_INSTALLATION=enterprise\nDATALENS_API_BASE_URL=https://example.invalid/bi\nDATALENS_TOKEN=other\n")
    monkeypatch.setenv("DATALENS_ENV_FILE", str(cloud))
    result = dl_compile_recipe("native_detail_table", {"dataset_id": "synthetic", "object_name": "Synthetic",
                               "columns": [{"field_guid": "synthetic-field"}]})
    ref = result["draft_reference"]
    path = Path(ref["artifact_path"])
    assert resolve_artifact(ref)["wizard"]
    assert "opaque-token" not in path.read_text()
    monkeypatch.setenv("DATALENS_ENV_FILE", str(other))
    with pytest.raises(ValueError, match="scope_mismatch"):
        resolve_artifact(ref)
    with pytest.raises(ValueError, match="scope_mismatch"):
        resolve_artifact(json.loads(path.read_text()))
    monkeypatch.setenv("DATALENS_ENV_FILE", str(cloud))
    assert resolve_artifact(ref)["wizard"]
    assert_private(path)


def test_late_stable_header_checks_new_contract_once_without_switch(monkeypatch):
    caps = InstallationCapabilities(DataLensConfig())
    initial = spec("yacloud", "getDashboard")
    future = deepcopy(initial)
    future["info"]["version"] = "4"
    requests = []
    monkeypatch.setattr(caps, "_load", lambda version=None: requests.append(version) or (future if version else initial))
    caps.refresh()
    caps.observe({"x-dl-api-stable-version": "4", "deprecation": "@1999999999"})
    caps.require("getDashboard")
    caps.require("getDashboard")
    assert caps.config.api_version == "3" and caps.info()["newer_version_summary"]["changed"] == 1
    assert caps.info()["deprecated"] and requests == [None, "4"]
    assert caps.registry.get("getDashboard")["api_version"] == "3"


def test_marketing_release_is_not_permission_to_use_a_method():
    caps = InstallationCapabilities(DataLensConfig(installation="enterprise", base_url="https://example.invalid",
                                                  product_version="26.10.0"), automatic=False)
    caps.apply(spec("enterprise", "getDashboard"))
    assert caps.state("getDashScreenshot") == "not_available_in_installation"
    assert caps.info()["product_version"] == "26.10.0"
