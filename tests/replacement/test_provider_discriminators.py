"""Resolve overlapping generated variants using the published discriminator only."""

import pytest

from datalens_dev_mcp.api.errors import DataLensApiError
from datalens_dev_mcp.api.schemas import OperationRegistry, ProviderValidator


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize(
    "field,valid",
    [
        ({"calc_mode": "direct", "source": "id"}, True),
        ({"calc_mode": "formula", "formula": "[X] + 1"}, True),
        ({"calc_mode": "parameter", "default_value": "all"}, True),
        ({"calc_mode": "formula", "formula": 123}, False),
        ({"calc_mode": "unknown", "formula": "1"}, False),
        ({"calc_mode": ["direct"], "source": "id"}, False),
        ({"calc_mode": "direct", "source": 123}, False),
    ],
)
def test_field_must_satisfy_the_selected_variant(edition, field, valid):
    registry = OperationRegistry.load(edition)
    obj = {"dataset": {"result_schema": [{"title": "Value", "guid": "x", **field}]}}
    if valid:
        registry.validate("getDataset", obj, response=True)
    else:
        with pytest.raises(DataLensApiError):
            registry.validate("getDataset", obj, response=True)


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_discriminator_resolution_does_not_relax_ordinary_unions(edition):
    registry = OperationRegistry.load(edition)
    spec = {"components": {"schemas": registry.schemas}, "allOf": [{"$ref": "#/components/schemas/OneOfNativeType"}]}
    validate = ProviderValidator(spec)
    assert validate.is_valid({"native_type_class_name": "generic_native_type", "name": "example"})
    assert not validate.is_valid({"native_type_class_name": "generic_native_type", "name": 1})
    assert not ProviderValidator({"oneOf": [{}, {"type": "string"}]}).is_valid("example")
