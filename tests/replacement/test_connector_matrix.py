"""Exercise nested provider variants, including a hypothetical installed StarRocks schema."""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from datalens_sdk import EntryLocation
from test_enterprise_installation import spec

from datalens_dev_mcp.api.connections import connector_features, prepare_connection, validate_dataset_source
from datalens_dev_mcp.api.discovery import InstallationCapabilities
from datalens_dev_mcp.api.errors import InputContractError
from datalens_dev_mcp.api.schemas import OperationRegistry, example

REGISTRIES = {name: OperationRegistry.load(name) for name in ("enterprise", "yacloud")}


def _cases(group):
    return [
        (edition, tag)
        for edition, registry in REGISTRIES.items()
        for tag in registry.schemas[group]["discriminator"]["mapping"]
    ]


@pytest.mark.parametrize("edition,kind", _cases("ConnectionCreate"))
def test_each_connector_has_typed_create_and_update(edition, kind):
    registry = REGISTRIES[edition]
    definition = registry.schemas["ConnectionCreate"]["discriminator"]["mapping"][kind]
    sample = example({"$ref": definition}, registry.schemas)
    keys = {"id", "name", "dir_path", "workbook_id", "collection_id", "type"}
    params = {k: v for k, v in sample.items() if k not in keys}
    draft = {"connection": {"type": kind, "parameters": params}}
    location = EntryLocation.path("Example/") if edition == "enterprise" else EntryLocation.workbook("book")
    _, body = prepare_connection(draft, "Synthetic", location, registry, installation=edition)
    registry.validate("createConnection", body)
    assert body["type"] == kind and body["name"] == "Synthetic"
    with pytest.raises(InputContractError):
        registry.validate("createConnection", {**body, "unexpectedConnectorSetting": "x"})
    fields = example(registry.connection_update_schema(kind), registry.schemas)
    registry.validate("updateConnection", {"connectionId": "known", "data": fields}, connector_type=kind)
    with pytest.raises(InputContractError):
        registry.validate(
            "updateConnection",
            {"connectionId": "known", "data": {**fields, "unexpectedConnectorSetting": 1}},
            connector_type=kind,
        )
    assert "type" not in fields and "name" not in fields


@pytest.mark.parametrize("edition,tag", _cases("DataSourceStrict"))
def test_nested_source_contracts(edition, tag):
    registry = REGISTRIES[edition]
    definition = registry.schemas["DataSourceStrict"]["discriminator"]["mapping"][tag]
    source = example({"$ref": definition}, registry.schemas)
    source["source_type"] = tag
    registry.validate("createDataset", {"dataset": {"sources": [source]}})
    with pytest.raises(InputContractError):
        registry.validate("createDataset", {"dataset": {"sources": [{**source, "id": False}]}})


@pytest.mark.parametrize("group,expected", [("ConnectionCreate", 16), ("DataSourceStrict", 18)])
def test_enterprise_ignores_sdk_branches_outside_edition_mapping(group, expected):
    r = REGISTRIES["enterprise"]
    wrapper = r.schemas[group]
    refs = {x["$ref"] for x in wrapper["oneOf"]} - set(wrapper["discriminator"]["mapping"].values())
    assert len(refs) == expected
    for ref in refs:
        row = example({"$ref": ref}, r.schemas)
        kind = ref.rsplit("/", 1)[-1]
        with pytest.raises(InputContractError):
            if group == "ConnectionCreate":
                r.validate("createConnection", {**row, "type": kind})
            else:
                r.validate("createDataset", {"dataset": {"sources": [{**row, "source_type": kind}]}})


@pytest.mark.parametrize(
    "kind,source",
    [("starrocks", "STARROCKS_TABLE"), ("unknown", "CH_TABLE"), ("clickhouse", "PG_TABLE"), ("yq", "YQ_TABLE")],
)
def test_require_confirmed_source_family(kind, source):
    with pytest.raises(InputContractError):
        validate_dataset_source(SimpleNamespace(type=kind, raw={}), source, REGISTRIES["enterprise"])


def _starrocks_spec():
    # Synthetic fixture. Use only contracts actually present in a given Swagger.
    value = spec(
        "enterprise",
        "getConnection",
        "updateConnection",
        "createConnection",
        "getDataset",
        "createDataset",
        "validateDataset",
    )
    defs = value["components"]["schemas"]
    for wrapper, old, new, tag in [
        ("ConnectionCreate", "clickhouse", "starrocks", "starrocks"),
        ("ConnectionRead", "clickhouse1", "starrocks1", "starrocks"),
        ("ConnectionUpdate", "clickhouse2", "starrocks2", "starrocks"),
        ("DataSource", "CH_TABLE1", "STARROCKS_TABLE1", "STARROCKS_TABLE"),
        ("DataSource", "CH_SUBSELECT1", "STARROCKS_SUBSELECT1", "STARROCKS_SUBSELECT"),
        ("DataSourceStrict", "CH_TABLE", "STARROCKS_TABLE", "STARROCKS_TABLE"),
        ("DataSourceStrict", "CH_SUBSELECT", "STARROCKS_SUBSELECT", "STARROCKS_SUBSELECT"),
    ]:
        ref = f"#/components/schemas/{new}"
        defs[new] = deepcopy(defs[old])
        group = defs[wrapper]
        discriminator = group["discriminator"]
        group["oneOf"].insert(1, {"$ref": ref})
        discriminator["mapping"][tag] = ref
        if wrapper != "ConnectionUpdate":
            defs[new]["properties"][discriminator["propertyName"]]["const"] = tag
        else:
            defs[new]["required"].remove("name")
    return value


@pytest.mark.parametrize("source_type", ["STARROCKS_TABLE", "STARROCKS_SUBSELECT"])
def test_installed_starrocks_not_enabled_without_verified_mapping(installation, source_type):
    site = installation("enterprise")
    caps = InstallationCapabilities(site.config, automatic=False)
    assert connector_features("starrocks", caps.registry)["status"] != "schema_available"
    caps.apply(_starrocks_spec())
    assert not caps.incompatible, caps.incompatible
    features = connector_features("starrocks", caps.registry)
    assert features["status"] == "schema_available" and features["dataset"] is True
    assert features["sources"] == ["STARROCKS_SUBSELECT", "STARROCKS_TABLE"]
    site.runtime.api.capabilities = caps
    site.runtime.sdk.capabilities = caps
    site.runtime.capabilities = caps
    registry = caps.registry
    site.registry = registry
    raw = example(registry.schemas["starrocks1"], registry.schemas)
    raw.update(id="star", type="starrocks", host="star.example.invalid", port=9040, name="Star", raw_sql_level="subselect")

    def update(body):
        registry.validate("updateConnection", body, connector_type="starrocks")
        raw.update(body["data"])
        return {}

    def create(body):
        registry.validate("createConnection", body)
        return {"id": "star"}

    site.routes.update(createConnection=create, getConnection=raw, updateConnection=update)
    draft = {
        "object_type": "connection",
        "client_ref": "new",
        "name": "Star",
        "connection": {"type": "starrocks", "parameters": {"host": raw["host"], "port": 9040}},
    }
    saved = site.invoke("object_create", drafts=[draft], operation_id="new", destination={"path": "Example/"})
    assert saved["ok"], saved
    result = site.invoke(
        "object_update",
        changes=[{"object_type": "connection", "object_id": "star", "patch": {"host": "another.invalid"}}],
        operation_id="edit",
    )
    assert result["ok"], result
    assert raw["host"] == "another.invalid"
    assert {"getConnection", "updateConnection"} <= site.validated

    # Exercise the installed source family through the same public creation path.
    from test_public_provider_objects import _dataset
    from test_typed_dashboard_graph import DATASET_SPEC, _dataset_validation

    ds = _dataset()

    def create_dataset(body):
        registry.validate("createDataset", body)
        ds.update(name=body["name"], dataset=body["dataset"])
        return ds

    site.routes.update(validateDataset=_dataset_validation, createDataset=create_dataset, getDataset=ds)
    request = deepcopy(DATASET_SPEC)
    request["connection_id"] = "star"
    request["source"]["source_type"] = source_type
    if source_type == "STARROCKS_SUBSELECT":
        request["source"]["parameters"] = {"subsql": "SELECT region,amount,order_id FROM events"}
    dataset = site.invoke(
        "object_create",
        drafts=[{"object_type": "dataset", "name": "Events", "client_ref": "new", "dataset": request}],
        destination={"workbook_id": "book"},
        operation_id="stars",
    )
    assert dataset["ok"], dataset
    assert ds["dataset"]["sources"][0]["source_type"] == source_type


def test_legacy_name_adapter_remains_scoped_to_known_variants_in_extended_schema(installation):
    site = installation("enterprise")
    caps = InstallationCapabilities(site.config, automatic=False)
    caps.apply(_starrocks_spec())
    registry = caps.registry
    assert "adapter_note" in registry.schema("updateConnection")
    # Keep the raw schema for consumers, but expose a consistent variant to the SDK.
    assert "name" in registry.schemas["clickhouse2"]["required"]
    assert "name" not in registry.connection_update_schema("clickhouse")["required"]
    assert "name" not in registry.connection_update_schema("starrocks")["required"]


def test_union_reorder_add_remove_and_nested_incompatible_changes(installation):
    from datalens_dev_mcp.api.contracts import structural_changes

    refs = [{"$ref": f"#/components/schemas/{x}"} for x in "abc"]
    for keyword in ["oneOf", "anyOf"]:
        union = {keyword: refs}
        order = structural_changes(union, {keyword: list(reversed(refs))})
        assert [x["change"] for x in order] == ["variant_order"]
        assert [x["severity"] for x in structural_changes({keyword: refs[1:]}, union)] == ["compatible"]
        assert [x["severity"] for x in structural_changes(union, {keyword: refs[1:]})] == ["removed"]
    caps = InstallationCapabilities(installation("enterprise").config, automatic=False)
    raw = _starrocks_spec()
    raw["components"]["schemas"]["clickhouse"]["properties"]["host"]["type"] = "integer"
    caps.apply(raw)
    assert caps.state("createConnection") == "schema_mismatch"
    assert caps.state("getConnection") == "available"


@pytest.mark.parametrize(
    "method", sorted(m["method"] for m in REGISTRIES["enterprise"].list() if not m["has_reference_page"])
)
def test_undocumented_sdk_routes_require_installation_evidence(installation, method):
    from datalens_dev_mcp.api.errors import DataLensApiError

    caps = installation("enterprise").runtime.capabilities
    with pytest.raises(DataLensApiError) as error:
        caps.require(method)
    assert error.value.remote_code == "unverified"
    assert error.value.dispatch_state == "not_dispatched"
