"""Implement the official SDK's object POST protocol on the plugin's validated transport.

The SDK selects the route in SqlQueryAPI. The reviewed table below admits only its
five object responses. Keep all retries, byte limits, token refresh, scope and
validation inside the same DataLens API client as the newer SQL contracts.
"""

from __future__ import annotations

from datalens_sdk.api.sql_query import SqlQueryAPI

from datalens_dev_mcp.api.errors import InputContractError

_QUERY_READ = {"/rpc/getSqlQuery": "getSqlQuery"}
_QUERY_WRITE = {"/rpc/" + m: m for m in ("createSqlQuery", "updateSqlQuery", "deleteSqlQuery", "runSqlQuery")}


class _QueryTransport:
    def __init__(self, api):
        self.api = api

    def post_json_object(self, path, payload, *, retry_policy=None):
        if path in _QUERY_READ:
            return self.api.read(_QUERY_READ[path], payload)
        if path in _QUERY_WRITE:
            return self.api.write(_QUERY_WRITE[path], payload)
        raise InputContractError("Unsupported SQL Editor operation for this SDK version")


def saved_queries(runtime) -> SqlQueryAPI:
    # The higher-level DTO drops unknown fields and can trigger an unrequested name lookup.
    return SqlQueryAPI(_QueryTransport(runtime.api))
