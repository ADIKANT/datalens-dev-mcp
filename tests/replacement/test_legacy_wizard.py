"""Compare entire synthesized requests to offline SDK 0.9.0 fingerprints."""

import json
from importlib.resources import files

import pytest
from datalens_sdk import DataLensClientEnterprise, DataLensClientYC

from datalens_dev_mcp.api.schemas import OperationRegistry
from datalens_dev_mcp.wizard.authoring import prepare_wizard_create
from scripts.build_legacy_contracts import TYPES, digest, sample_dataset, sample_location, sample_request


@pytest.mark.parametrize("kind", TYPES)
@pytest.mark.parametrize(
    "edition,client_type", [("enterprise", DataLensClientEnterprise), ("yacloud", DataLensClientYC)]
)
def test_sdk09_projection(monkeypatch, kind, edition, client_type):
    monkeypatch.setattr("datalens_dev_mcp.authoring.profiles._read_config", lambda path: {})
    contracts = json.loads(files("datalens_dev_mcp.schemas").joinpath("wizard-v2-templates.json").read_text())
    registry = OperationRegistry.load(edition, "2")
    fields = sample_dataset()
    with client_type(http_client=object()) as client:
        _, wire = prepare_wizard_create(
            client, fields, sample_request(kind, fields), name="Example", location=sample_location(), registry=registry
        )
    assert digest(wire) == contracts["fingerprints"][kind]
    registry.validate("createWizardChart", wire)


@pytest.mark.parametrize("kind", TYPES)
@pytest.mark.parametrize(
    "edition,client_type", [("enterprise", DataLensClientEnterprise), ("yacloud", DataLensClientYC)]
)
def test_current_sdk_projection(monkeypatch, kind, edition, client_type):
    monkeypatch.setattr("datalens_dev_mcp.authoring.profiles._read_config", lambda path: {})
    registry = OperationRegistry.load(edition)
    fields = sample_dataset()
    with client_type(http_client=object()) as client:
        _, wire = prepare_wizard_create(
            client, fields, sample_request(kind, fields), name="Example", location=sample_location(), registry=registry
        )
    assert "sources" in wire["data"] and "template" not in wire
    registry.validate("createWizardChart", wire)
