"""Synthetic Enterprise variants and opt-in replay of an unmodified local Swagger document."""

import json
import time
from copy import deepcopy
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError

import httpx
import jwt
import pytest
from test_enterprise_26_10 import _data_doc, _metadata_doc, _permissions_doc, _security_doc
from test_enterprise_swagger import enterprise_spec

from datalens_dev_mcp.api.discovery import MAX_SPEC_SIZE
from datalens_dev_mcp.api.schemas import OperationRegistry
from datalens_dev_mcp.config import DataLensConfig

WORKBOOK_METHODS = (
    "getWorkbook", "getWorkbooksList", "getWorkbookEntries", "getEntriesRelations", "getPermissionsBulk",
    "getEntriesPermissions",
    "getSharedEntryBindings", "getSharedEntryDelegation", "createSharedEntryBinding", "updateSharedEntryBinding",
    "deleteSharedEntryBinding", "getCollection", "getCollectionContent", "getCollectionBreadcrumbs",
    "getRootCollectionPermissions", "getCollectionsByIds", "getWorkbooksByIds", "getEntryState",
    "createWorkbook", "deleteWorkbook",
    "deleteWorkbooks", "getEntries", "getDatasetData", "exchangeServiceAccountToken", "getDashboard", "createDashboard", "updateDashboard",
    "getWizardChart", "createWizardChart", "updateWizardChart", "getEditorChart", "createEditorChart", "updateEditorChart",
)


def _connection_read(doc):
    """Match the full v3 read union without changing the synthetic connector write variants."""
    doc["components"]["securitySchemes"]["Access token"]["bearerFormat"] = "JWT"
    get = doc["paths"]["/rpc/getConnection"]["post"]
    get["parameters"] = [p for p in get["parameters"] if p["name"] != "x-dl-audit-mode"]
    schemas = doc["components"]["schemas"]
    union = schemas["ConnectionRead"]
    mapping = union["discriminator"]["mapping"]
    public = OperationRegistry.load("yacloud").schemas
    for kind in ("appmetrica_api", "chyt", "greenplum", "json_api", "metrika_api", "mssql", "oracle", "promql"):
        key = kind + "1"
        schemas[key] = deepcopy(public[key])
        mapping[kind] = "#/components/schemas/" + key
    for key in ("mdb_cluster_id", "mdb_folder_id"):
        del schemas["greenplum1"]["properties"][key]
    union["oneOf"] = [{"$ref": mapping[kind]} for kind in sorted(mapping)]


def _dataset_validation_contract(doc):
    """Match the Enterprise 26.10 validation union, including connector and source catalogs."""
    schemas = doc["components"]["schemas"]
    public = OperationRegistry.load("yacloud").schemas
    for key in ("Avatars", "AvatarsSourceListItem", "CHYTTableListParameters", "CHYTTableRangeParameters",
                "CacheInvalidationField", "FormulaCalculationSpec", "SQLParameters", "SchematizedParameters",
                "SimpleParameters", "SourceListing", "Sources", "SourcesSourceListItem", "SubselectParameters"):
        schemas[key] = deepcopy(public[key])
    kinds = (
        "APPMETRICA_API", "CHYT_YTSAURUS_TABLE", "CHYT_YTSAURUS_TABLE_LIST", "CHYT_YTSAURUS_TABLE_RANGE",
        "CHYT_YTSAURUS_SUBSELECT", "CH_TABLE", "CH_SUBSELECT", "GP_TABLE", "GP_SUBSELECT", "JSON_API",
        "METRIKA_API", "MSSQL_TABLE", "MSSQL_SUBSELECT", "MYSQL_TABLE", "MYSQL_SUBSELECT", "ORACLE_TABLE",
        "ORACLE_SUBSELECT", "PG_TABLE", "PG_SUBSELECT", "PROMQL", "STARROCKS_TABLE", "STARROCKS_SUBSELECT",
        "TRINO_TABLE", "TRINO_SUBSELECT", "YDB_TABLE", "YDB_SUBSELECT",
    )
    for name, suffix in (("DataSource", "1"), ("DataSourceStrict", "")):
        mapping = {k: "#/components/schemas/" + k + suffix for k in kinds}
        schemas[name]["discriminator"]["mapping"] = mapping
        schemas[name]["oneOf"] = [{"$ref": ref} for ref in mapping.values()]
        for kind in kinds:
            key = kind + suffix
            if kind == "STARROCKS_SUBSELECT":
                schemas[key] = deepcopy(schemas["CH_SUBSELECT" + suffix])
                schemas[key]["properties"]["source_type"]["const"] = kind
            elif kind != "STARROCKS_TABLE":
                schemas[key] = deepcopy(public[key])
    connectors = schemas["ConnectionRead"]["discriminator"]["mapping"]
    schemas["CompatConnectionTypeListItem"]["properties"]["conn_type"]["enum"] = sorted([*connectors, "unknown"])
    schemas["CompatSourceTypeListItem"]["properties"]["source_type"]["enum"] = sorted(kinds)


@lru_cache
def modern_doc(path):
    if path:
        try:
            with Path(path).open("rb") as stream:
                raw = stream.read(MAX_SPEC_SIZE + 1)
            if len(raw) > MAX_SPEC_SIZE:
                raise ValueError
            return json.loads(raw)
        except (OSError, ValueError, RecursionError):
            pytest.fail("Expected a readable local Enterprise v3 JSON export", pytrace=False)
    doc = enterprise_spec(*WORKBOOK_METHODS)
    default = OperationRegistry.load("enterprise").schemas
    for part in (_security_doc(), _permissions_doc(), _metadata_doc(), _data_doc()):
        doc["paths"].update(part["paths"])
        for key, schema in part["components"]["schemas"].items():
            if default.get(key) != schema:
                doc["components"]["schemas"][key] = schema
    _connection_read(doc)
    _dataset_validation_contract(doc)
    location = doc["components"]["schemas"]["EntryLocationIdentifiers"]
    del location["properties"]["key"]
    location["required"] = ["workbookId", "name"]
    args = doc["components"]["schemas"]["GetChartDataArgs"]["properties"]
    for key in ("branch", "revId"):
        args.pop(key, None)
    return doc


def installed_doc(config):
    return modern_doc(config.getoption("--enterprise-26-10-openapi"))


def prepare_service_account(monkeypatch, pytestconfig, site):
    site.routes["getWorkbooksList"] = {"workbooks": []}
    site.tokens = []
    site.doc = installed_doc(pytestconfig)
    cfg = DataLensConfig(installation="enterprise", base_url="https://synthetic-server.invalid",
                         service_account_key_file="private-path", read_retries=0)
    monkeypatch.setattr(DataLensConfig, "from_env", lambda: cfg)
    monkeypatch.setattr(DataLensConfig, "service_credentials", lambda _: {
        "service_account_id": "private-account", "id": "private-id", "private_key": "private-test",
    })
    encode = jwt.encode

    def assertion(claims, key, *, algorithm, headers):
        assert algorithm == "PS256" and headers["kid"] == "private-id" and key == "private-test"
        assert claims["iss"] == "private-account" and claims["exp"] - claims["iat"] == 300
        return "private-assertion"

    def respond(path, headers, body):
        assert path.startswith("/rpc/") and headers["x-dl-api-version"] == "3" and "x-dl-org-id" not in headers
        method = path.split("/")[-1]
        site.calls.append((method, body))
        if method == "exchangeServiceAccountToken":
            assert "authorization" not in headers and body == {"saToken": "private-assertion"}
            # The SDK consumes the expiry from the synthetic response. No service key is opened or generated.
            site.tokens.append(encode({"exp": time.time() + 900, "sequence": len(site.tokens)},
                                      b"disposable-test-data-for-expiry-only", algorithm="HS256"))
            return {"accessToken": site.tokens[-1]}
        assert headers["authorization"] == "Bearer " + site.tokens[-1]
        return site.answer(method, body)

    def http(transport, request):
        path = request.url.path
        if request.method == "GET":
            assert path == "/api/docs/swagger/3/json/" and "authorization" not in request.headers
            site.calls.append(("swagger", {}))
            return httpx.Response(200, json=site.doc)
        try:
            return httpx.Response(200, json=respond(path, request.headers, json.loads(request.content)))
        except HTTPError as exc:
            with exc:
                return httpx.Response(exc.code, content=exc.read())

    def urlopen(request, **_):
        headers = {key.lower(): value for key, value in request.header_items()}
        result = respond(request.full_url.removeprefix(cfg.base_url), headers, json.loads(request.data))
        return BytesIO(json.dumps(result).encode())

    monkeypatch.setattr(jwt, "encode", assertion)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", http)
    monkeypatch.setattr("datalens_dev_mcp.api.client.request.urlopen", urlopen)
    return cfg
