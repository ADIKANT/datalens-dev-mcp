"""A scope digest is public for pre-binding a credential. Signed keys are exact."""

import json

import pytest

from datalens_dev_mcp.api.errors import DataLensSafetyError
from datalens_dev_mcp.api.signed_storage import validate


def test_public_scope_marker_for_binding_airflow_credential(installation):
    site = installation()
    info = site.invoke("server_info")
    assert info["provider_scope"] == site.config.scope_id()
    assert "synthetic-credential" not in json.dumps(info)
    other = installation("enterprise")
    assert other.invoke("server_info")["provider_scope"] != info["provider_scope"]


@pytest.mark.parametrize(
    "url",
    [
        "https://objects.storage.yandexcloud.net/source/item.csv",
        "https://storage.yandexcloud.net/objects/source/item.csv",
    ],
)
def test_signed_object_key_matches_exactly_in_both_addressing_modes(url):
    signed = url + "?X-Amz-Signature=test"
    assert validate(signed, "source/item.csv")[1].endswith("/source/item.csv?X-Amz-Signature=test")
    with pytest.raises(DataLensSafetyError):
        validate(signed, "item.csv")
    with pytest.raises(DataLensSafetyError):
        validate(signed.replace("source", "hidden/source"), "source/item.csv")
