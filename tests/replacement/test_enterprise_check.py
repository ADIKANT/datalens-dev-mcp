"""Exercise the installed command through both real transports with a memory-only provider."""

import json
from copy import deepcopy
from io import BytesIO
from urllib.error import HTTPError

import httpx
import pytest
from test_enterprise_26_10 import _secured_dataset
from test_public_provider_objects import _state

from datalens_dev_mcp.cli import main
from datalens_dev_mcp.config import DataLensConfig


def _run(capsys, *args):
    code = main(["check-enterprise", *args])
    streams = capsys.readouterr()
    assert not streams.err and "private-" not in streams.out and "synthetic-" not in streams.out
    data = json.loads(streams.out)
    assert (code == 0) is data["ok"]
    return code, data


def _failure(code, status=422):
    return HTTPError("https://synthetic-server.invalid", status, "private-message", {"x-request-id": "private-request"},
                     BytesIO(json.dumps({"code": code, "message": "private-sql"}).encode()))


@pytest.mark.parametrize("mode", ["normal", "expired", "forbidden", "drift"])
def test_check_bootstrap_and_refresh_use_verified_v3_only(wire, capsys, mode):
    if mode == "drift":
        wire.doc = deepcopy(wire.doc)
        wire.doc["paths"]["/rpc/exchangeServiceAccountToken"]["post"]["security"] = [{"unreviewed": []}]
    if mode in {"expired", "forbidden"}:
        sequence = [_failure("private-error", 401 if mode == "expired" else 403), {"workbooks": []}, {"workbooks": []}]
        wire.routes["getWorkbooksList"] = lambda _: sequence.pop(0)
    code, result = _run(capsys)
    assert all(token not in str(result) for token in wire.tokens)
    assert result["schema_source"] == "installation"
    pair = [("exchangeServiceAccountToken", {"saToken": "private-assertion"}), ("getWorkbooksList", {"pageSize": 1})]
    count = {"normal": 2, "expired": 3, "forbidden": 1, "drift": 0}[mode]
    assert wire.calls == [("swagger", {})] + pair * count
    if mode in {"expired", "normal"}:
        assert code == 0 and result["auth_checked"] and result["refresh_checked"]
    else:
        assert code == 1 and result["stage"] == ("schema" if mode == "drift" else "authentication")


@pytest.mark.parametrize("profile", [
    {"installation": "yacloud"}, {"installation": "enterprise", "iam_token": "private-token"},
    {"installation": "enterprise", "service_account_key_file": "unused", "api_version": "2"},
    {"installation": "enterprise", "service_account_key_file": "unused", "openapi_file": "private-schema"},
])
def test_check_refuses_wrong_profile_before_contact(profile, monkeypatch, capsys):
    monkeypatch.setattr(DataLensConfig, "from_env", lambda: DataLensConfig(base_url="https://synthetic-server.invalid", **profile))
    monkeypatch.setattr(DataLensConfig, "service_credentials", lambda _: pytest.fail("unexpected credential read"))
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda *_: pytest.fail("unexpected contact"))
    code, result = _run(capsys)
    assert code == 2 and result["stage"] == "configuration"


@pytest.mark.parametrize("bad", [
    "{}", '{"workbook_id":"one","workbook_id":"another","objects":[]}',
    '{"workbook_id":"book","objects":[{"object_type":"dashboard","object_id":" " }]}',
    '{"workbook_id":"book","objects":[{"object_type":"dataset","object_id":"id","query":"private-sql"}]}',
    '{"workbook_id":"book","objects":[{"object_type":"dataset","object_id":"x"},{"object_type":"dataset","object_id":"x"}]}',
    '{"workbook_id":"book","objects":[{"object_type":"other","object_id":"x"}]}',
    "private-bad", "x" * 65537,
], ids=["empty","duplicate-key","blank","extra","duplicate-id","family","syntax","large"])
def test_bad_manifest_never_loads_profile(tmp_path, monkeypatch, capsys, bad):
    path = tmp_path / "private-file.json"
    path.write_text(bad, encoding="utf-8")
    monkeypatch.setattr(DataLensConfig, "from_env", lambda: pytest.fail("unexpected profile access"))
    code, result = _run(capsys, "--targets", str(path))
    assert code == 2 and result["stage"] == "targets"


@pytest.mark.parametrize("flag", ["--validate-datasets", "--time-provider-default"])
def test_no_implicit_scope_for_source_checks(flag, monkeypatch, capsys):
    monkeypatch.setattr(DataLensConfig, "from_env", lambda: pytest.fail("unexpected profile access"))
    code, result = _run(capsys, flag)
    assert code == 2 and result["stage"] == "targets"


def _manifest(site, path):
    manifest = {"workbook_id": "private-book", "shared_connection_id": "private-source", "objects": []}
    objects = {}
    index = []
    site.routes["getWorkbook"] = dict(_state(site, "Workbook"), workbookId="private-book", title="private-title")
    site.routes["getWorkbook"]["permissions"].update(view=True, limitedView=True)
    for family, kind, scope, subtype in [
        ("Dataset", "dataset", "dataset", "dataset"),
        ("Dashboard", "dashboard", "dash", "dash"),
        ("EditorChart", "control_node", "widget", "control_node"),
        ("WizardChart", "wizard_chart", "widget", "graph_wizard_node"),
    ]:
        oid = "private-" + kind
        manifest["objects"].append({"object_type": kind, "object_id": oid, "expected_saved_revision": "saved",
                                    "expected_published_revision": "published"})
        state = _secured_dataset() if family == "Dataset" else _state(site, family)
        row = state.get("entry", state)
        if family == "Dataset":
            row.update(id=oid, workbook_id="private-book")
            site.routes["validateDataset"] = state
        else:
            row.update(entryId=oid, workbookId="private-book")
            if family == "EditorChart":
                row["type"] = subtype
        objects[oid] = state
        base = site.sample("getWorkbookEntries")["entries"][0]
        index.append(dict(base, entryId=oid, workbookId="private-book", scope=scope, type=subtype,
                          revId="saved", savedId="saved", publishedId="published"))

        def fetch(body, key=oid):
            reply = deepcopy(objects[key])
            reply.get("entry", reply)["revId"] = body.get("branch", body.get("rev_id", "saved"))
            return reply

        site.routes["get" + family] = fetch
    site.routes["getWorkbookEntries"] = {"entries": index}
    site.routes["getSharedEntryBindings"] = {"items": [
        {"entity": "workbook", "workbookId": "private-book", "title": "private-title",
         "collectionId": None, "collectionTitle": None, "isDelegated": False}
    ]}
    site.routes["getSharedEntryDelegation"] = {"sourceId": "private-source", "targetId": "private-book",
                                                "isDelegated": False}
    site.routes["getChartData"] = {"chartType": "editor", "results": [
        {"schema": [{"name": "private-column"}], "rows": [["private-value"]]}]}
    path.write_text(json.dumps(manifest), encoding="utf-8-sig")
    return objects, index


@pytest.mark.parametrize("mode", ["metadata", "sources", "unsupported", "sql", "source_cause", "fetch"])
def test_scoped_read_has_no_implicit_source_calls_or_serialized_values(wire, capsys, tmp_path, mode):
    path = tmp_path / "private-targets.json"
    _manifest(wire, path)
    flags = [] if mode == "metadata" else ["--validate-datasets", "--time-provider-default"]
    if mode == "fetch":
        wire.routes["getChartData"] = lambda _: _failure("ERR.CHARTS.DATA_FETCHING_ERROR", 427)
    elif mode in {"unsupported", "sql", "source_cause"}:
        codes = {
            "unsupported": ["CHART_RAW_DATA_REQUIRED", "UNSUPPORTED_CHART_DATA_VISUALIZATION"],
            "sql": ["ERR.DS_API.DB.CHYT.INVALID_SQL", "UNRECOGNIZED_PRIVATE_TEXT"],
            "source_cause": ["ERR.DS_API.DB.SOURCE_CONNECT_ERROR", "ERR.DS_API.DB.SOURCE_ERROR.TIMEOUT"],
        }[mode]
        wire.routes["getChartData"] = lambda _: _failure(codes.pop(0))
    code, result = _run(capsys, "--targets", str(path), *flags)
    assert result["stage"] in {"complete", "incomplete"}, (result, [k for k, _ in wire.calls])
    assert result["binding_checked"] and result["delegation"] is False
    assert len(result["objects"]) == 4
    assert all(row["revisions_checked"] and not row["saved_matches_published"] for row in result["objects"])
    assert all(k.startswith("get") or k in {"swagger", "exchangeServiceAccountToken", "validateDataset"}
               for k, _ in wire.calls)
    if not flags:
        assert code == 0 and not {"getChartData", "validateDataset"} & dict(wire.calls).keys()
        return
    assert result["objects"][0]["validation"] == "valid"
    validation = dict(wire.calls)["validateDataset"]
    assert validation["workbookId"] == "private-book" and validation["data"]["dataset"]["rls2"]
    assert [body for k, body in wire.calls if k == "getChartData"] == [
        {"chartId": "private-control_node"}, {"chartId": "private-wizard_chart"}]
    charts = result["objects"][2:]
    assert all(row["has_params"] is False and row["sql_query_count_verified"] is False for row in charts)
    assert all(row["revision_selection"] == "provider_default" and not row["visual_verified"]
               and not row["values_verified"] for row in charts)
    if mode == "sources":
        assert code == 0 and all(row["elapsed_ms"] >= 0 for row in charts)
    else:
        assert code == 1 and all("elapsed_ms" not in row for row in charts)
        if mode == "fetch":
            for row in charts:
                assert row["code"] == "source_error" and row["http_status"] == 427
                assert row["provider_code"] == "ERR.CHARTS.DATA_FETCHING_ERROR"
                assert "error details" in row["next_action"] and "source_issue" not in row
        elif mode == "unsupported":
            assert [row["provider_code"] for row in charts] == [
                "CHART_RAW_DATA_REQUIRED", "UNSUPPORTED_CHART_DATA_VISUALIZATION"]
            assert all("browser" in row["next_action"] and row["code"] == "chart_data_unsupported" for row in charts)
        else:
            assert all(row["code"] == "source_error" and "provider_code" not in row for row in charts)
            assert "UNRECOGNIZED" not in str(result) and "INVALID_SQL" not in str(result)
            if mode == "source_cause":
                assert [row["source_issue"] for row in charts] == ["connection", "query_timeout"]
                assert "DNS" in charts[0]["next_action"] and "execution" in charts[1]["next_action"]
            else:
                assert charts[0]["source_issue"] == "invalid_sql" and "source_issue" not in charts[1]


@pytest.mark.parametrize("change,stage", [
    ("workbook", "workbook"), ("limited", "workbook"), ("missing", "membership"), ("hidden", "membership"),
    ("stale", "membership"), ("delegated", "binding"),
    ("absent", "binding"), ("wrong_parent", "revisions"), ("pointer", "revisions"), ("unknown", "revisions"),
])
def test_wrong_parent_scope_grants_or_revision_stops_queries(wire, capsys, tmp_path, change, stage):
    path = tmp_path / "private-targets.json"
    states, index = _manifest(wire, path)
    if change == "workbook":
        wire.routes["getWorkbook"]["workbookId"] = "private-other"
    elif change == "missing":
        index.pop()
    elif change == "limited":
        wire.routes["getWorkbook"]["permissions"]["view"] = False
    elif change == "hidden":
        index[-1]["hidden"] = True
    elif change == "stale":
        index[-1]["publishedId"] = "another"
    elif change == "delegated":
        wire.routes["getSharedEntryBindings"]["items"][0]["isDelegated"] = True
        wire.routes["getSharedEntryDelegation"]["isDelegated"] = True
    elif change == "absent":
        wire.routes["getSharedEntryBindings"]["items"].clear()
    elif change == "wrong_parent":
        states["private-dataset"]["workbook_id"] = "private-other"
    elif change == "pointer":
        states["private-dataset"]["publishedId"] = "another"
    else:
        wire.routes["getDataset"] = ValueError("private-fragment")
    code, result = _run(capsys, "--targets", str(path), "--validate-datasets", "--time-provider-default")
    assert code == 1 and result["stage"] == stage, result
    assert not {"validateDataset", "getChartData"} & dict(wire.calls).keys()
