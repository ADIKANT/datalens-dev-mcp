"""DataLens Platform uses the SDK's explicit API classes on the shared validated transport."""

from datalens_sdk.api.cloud_environment import CloudEnvironmentAPI
from datalens_sdk.api.cloud_environment_storage import CloudEnvironmentStorageAPI
from datalens_sdk.api.lakehouse_operation import LakehouseOperationAPI
from datalens_sdk.api.rest_catalog import RestCatalogAPI
from datalens_sdk.api.spark_application import SparkApplicationAPI
from datalens_sdk.api.spark_cluster import SparkClusterAPI
from datalens_sdk.api.trino_cluster import TrinoClusterAPI

from datalens_dev_mcp.api.errors import InputContractError
from datalens_dev_mcp.api.policy import PLATFORM_SDK

_READ = {"/rpc/" + m: m for m in PLATFORM_SDK if m.startswith(("get", "list"))}
_WRITE = {"/rpc/" + m: m for m in PLATFORM_SDK if not m.startswith(("get", "list"))}


class _PlatformTransport:
    """The SDK owns its route literals. Admission, retry and schema checks belong to one client."""

    def __init__(self, api):
        self._api = api

    def post_json_object(self, path, payload, *, retry_policy=None):
        if path in _READ:
            return self._api.read(_READ[path], payload)
        if path in _WRITE:
            return self._api.write(_WRITE[path], payload)
        raise InputContractError("Unsupported Platform operation in this SDK version")


def environments(runtime) -> CloudEnvironmentAPI:
    return CloudEnvironmentAPI(_PlatformTransport(runtime.api))


def lakehouse(runtime) -> LakehouseOperationAPI:
    return LakehouseOperationAPI(_PlatformTransport(runtime.api))


def catalogs(runtime) -> RestCatalogAPI:
    return RestCatalogAPI(_PlatformTransport(runtime.api))


def trino_clusters(runtime) -> TrinoClusterAPI:
    return TrinoClusterAPI(_PlatformTransport(runtime.api))


def spark_clusters(runtime) -> SparkClusterAPI:
    return SparkClusterAPI(_PlatformTransport(runtime.api))


def storage(runtime) -> CloudEnvironmentStorageAPI:
    return CloudEnvironmentStorageAPI(_PlatformTransport(runtime.api))


def spark_apps(runtime) -> SparkApplicationAPI:
    return SparkApplicationAPI(_PlatformTransport(runtime.api))
