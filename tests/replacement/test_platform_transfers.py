"""Transfer definition changes, activation and progress never stand in for each other."""

from copy import deepcopy

import pytest
from test_access_bindings import rights, submit
from test_platform_catalogs import catalog
from test_platform_environments import process, ready

from datalens_dev_mcp.api.schemas import example

DESTINATION = {"environment_id": "env", "catalog_id": "catalog", "namespace_id": "target"}
CREATE = {
    "action": "create",
    "name": "sample",
    "collection_id": "collection",
    "connection_id": "db",
    "database": "source",
    **DESTINATION,
    "tables": ["public.metrics"],
    "mode": "one_time",
    "labels": {"team": "first"},
}
EXISTING = {"transfer_id": "copy"}
CURSOR = {"table_namespace": "public", "table_name": "metrics", "cursor_column": "id", "initial_state": "20"}
REGULAR = {**CREATE, "mode": "regular", "schedule_utc": "0 7 * * 1-5", "incremental_tables": [CURSOR]}
CDC = {**CREATE, "mode": "cdc", "slot_byte_lag_limit": 512, "collapse_inherit_table": True}


def transfers(site, kind="postgres"):
    ready(site)
    site.routes["listCatalogs"]["restCatalogs"].append(catalog(site))
    rights(
        site,
        collections={"collection": {"createSharedEntry": True, "view": True, "limitedView": False}},
        entries={"copy": {"update": True, "delete": True, "view": True, "limitedView": False}},
    )
    source = example(site.registry.schemas[kind + "1"], site.registry.schemas)
    source.update(id="db", type=kind, db_name="source")
    items = []
    site.routes.update(
        getConnection=source,
        getEntriesPermissions={"db": {"permissions": {"execute": True, "read": True, "edit": False, "admin": False}}},
        listDataTransfers={"transfers": items, "nextPageToken": ""},
    )

    def create(body):
        assert "type" not in body["config"]["type"]
        obj = site.sample("getDataTransfer")
        cfg = deepcopy(body["config"])
        for k in ("source", "destination", "type"):
            field = "type" if k == "type" else "endpoint"
            cfg[k][field] = next(iter(cfg[k]))
        cfg.setdefault("tables", [])
        if "regular" in cfg["type"]:
            cfg["type"]["regular"].setdefault("tables", [])
            cfg["type"]["regular"].setdefault("cronExpression", "")
            for opt in cfg["type"]["regular"]["tables"]:
                opt.setdefault("initialState", "")
        obj.update(
            id="copy",
            name="sample",
            labels=body["labels"],
            collectionId="collection",
            cloudEnvironmentId="env",
            status="CREATED",
            config=cfg,
            warningMd=None,
        )
        items.append(obj)
        site.routes["getDataTransfer"] = obj
        return process(done=True, metadata={"transferId": "copy"})

    def update(body):
        assert set(body["updateMask"]["paths"]) == set(body) - {"id", "updateMask"}
        if "labels" in body:
            items[0]["labels"] = body["labels"]
        if "tables" in body:
            items[0]["config"]["tables"] = body["tables"]
        if "type" in body:
            spec = body["type"]
            items[0]["config"]["type"] = {**spec, "type": next(iter(spec))}
        return process(done=True)

    def stop(body):
        assert body == {"id": "copy"}
        items[0]["status"] = "STOPPED"
        return process(done=True)

    def go(body):
        assert body == {"id": "copy"}
        items[0]["status"] = "RUNNING"
        return process(done=True)

    def delete(body):
        assert body == {"id": "copy"}
        items.clear()
        return process(done=True)

    site.routes.update(
        createDataTransfer=create,
        updateDataTransfer=update,
        activateDataTransfer=go,
        deactivateDataTransfer=stop,
        deleteDataTransfer=delete,
    )
    return items


def allowed(site, review, op):
    assert review["ok"], review
    flags = {flag: True for flag in review["required_authority"]}
    if review.get("confirmed_delete"):
        flags["confirmed_delete"] = review["confirmed_delete"]
    return submit(site, review, "data_transfer_apply", operation_id=op, **flags)


@pytest.mark.parametrize("kind", ["postgres", "mysql", "greenplum", "clickhouse"])
def test_one_time_copy_controlled_lifecycle(installation, kind):
    site = installation()
    entries = transfers(site, kind)
    plan = site.invoke("data_transfer_preview", **CREATE)
    assert plan["source_type"] == kind and plan["mode"] == "one_time" and not plan["starts_copy"]
    assert not entries
    result = allowed(site, plan, "create")
    assert result["resource_id"] == "copy" and result["readback_verified"], result
    assert entries[0]["config"]["source"]["endpoint"] == kind + "Connection"
    update = site.invoke("data_transfer_preview", action="update", **EXISTING, labels={"region": "west"})
    assert allowed(site, update, "update")["readback_verified"]
    assert entries[0]["labels"] == {"team": "first", "region": "west"}
    plan = site.invoke("data_transfer_preview", action="activate", **EXISTING, **DESTINATION)
    assert plan["starts_copy"] and "allow_destination_change" in plan["required_authority"]
    assert not submit(site, plan, "data_transfer_apply", allow_cost=True)["ok"]
    assert entries[0]["status"] == "CREATED"
    result = allowed(site, plan, "activate")
    assert result["readback_verified"] and result["resource_status"] == "RUNNING" and not result["copy_complete"]
    assert not site.invoke("data_transfer_preview", action="delete", **EXISTING)["ok"]
    assert not site.invoke("data_transfer_preview", action="activate", **EXISTING, **DESTINATION)["ok"]
    stop = site.invoke("data_transfer_preview", action="deactivate", **EXISTING)
    assert allowed(site, stop, "stop")["readback_verified"]
    delete = site.invoke("data_transfer_preview", action="delete", **EXISTING)
    assert not submit(site, delete, "data_transfer_apply", confirmed_delete="wrong")["ok"]
    assert allowed(site, delete, "delete")["readback_verified"] and not entries


@pytest.mark.parametrize("request_data", [REGULAR, CDC])
def test_regular_and_cdc_review_exact_requirements(installation, request_data):
    site = installation()
    rows = transfers(site)
    plan = site.invoke("data_transfer_preview", **request_data)
    assert plan["ok"] and not plan["starts_copy"] and not rows
    if request_data["mode"] == "regular":
        assert "cursor_verified" in plan["required_authority"] and plan["time_zone"] == "UTC"
    else:
        assert "replication_verified" in plan["required_authority"] and not plan["initial_snapshot"]
    assert not submit(site, plan, "data_transfer_apply", allow_cost=True, namespace_verified=True)["ok"]
    result = allowed(site, plan, "create")
    assert result["readback_verified"], result
    body = next(payload for method, payload in site.calls if method == "createDataTransfer")
    if request_data["mode"] == "regular":
        assert body["config"]["type"] == {
            "regular": {
                "cronExpression": "0 7 * * 1-5",
                "tables": [
                    {"tableName": "metrics", "tableNamespace": "public", "cursorColumn": "id", "initialState": "20"}
                ],
            }
        }
        update = site.invoke(
            "data_transfer_preview", action="update", **EXISTING, **DESTINATION, schedule_utc="15 9 * * 3"
        )
        assert allowed(site, update, "update")["readback_verified"]
        assert rows[0]["config"]["type"]["regular"]["tables"][0]["initialState"] == "20"
        rows[0]["status"] = "RUNNING"
        pause = site.invoke("data_transfer_preview", action="deactivate", **EXISTING)
        assert pause["schedule_retained"] and allowed(site, pause, "pause")["readback_verified"]
    else:
        assert body["config"]["type"] == {"increment": {}}
        assert body["config"]["source"]["postgresConnection"]["slotByteLagLimit"] == "512"


@pytest.mark.parametrize(
    "source,params",
    [
        ("mysql", CDC),
        ("postgres", {**CDC, "tables": ["public.*"]}),
        ("postgres", {**CDC, "tables": ["x", "y"]}),
        ("postgres", {**REGULAR, "schedule_utc": "74 * * * *"}),
        ("postgres", {**REGULAR, "schedule_utc": "*/0 7 * * *"}),
        ("postgres", {**REGULAR, "time_zone": "Europe/Moscow"}),
        ("postgres", {**REGULAR, "schedule_utc": "5 * *"}),
        ("postgres", {**REGULAR, "incremental_tables": [{**CURSOR, "table_name": "unknown"}]}),
        ("clickhouse", {**CREATE, "slot_byte_lag_limit": 1}),
        ("postgres", {**CREATE, "tables": []}),
        ("postgres", {**CREATE, "all_tables": True}),
        ("postgres", {**CREATE, "schedule_utc": "0 0 * * *"}),
        ("postgres", {**CREATE, "catalog_id": "elsewhere"}),
        ("trino", CREATE),
    ],
)
def test_invalid_mode_or_source_cannot_start(installation, source, params):
    site = installation()
    entries = transfers(site, kind=source)
    assert not site.invoke("data_transfer_preview", **params)["ok"]
    assert not entries and not any(k.startswith(("create", "activate")) for k, _ in site.calls)


def test_drift_access_and_fresh_activation(installation):
    site = installation()
    rows = transfers(site)
    plan = site.invoke("data_transfer_preview", **CDC)
    perms = site.routes["getEntriesPermissions"]["db"]["permissions"]
    perms["execute"] = False
    assert not allowed(site, plan, "drift")["ok"] and not rows
    perms["execute"] = True
    assert allowed(site, plan, "created")["ok"]
    activation = site.invoke("data_transfer_preview", action="activate", **EXISTING, **DESTINATION)
    assert "replication_verified" in activation["required_authority"]
    rows[0]["config"]["tables"] = ["elsewhere"]
    assert not allowed(site, activation, "second")["ok"]
    assert "activateDataTransfer" not in [k for k, _ in site.calls]
