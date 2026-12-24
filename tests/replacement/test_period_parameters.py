"""A period is local to the native widget tab, even when every view reuses a chart."""

import json
from copy import deepcopy
from pathlib import Path

import pytest
from test_public_provider_objects import _state
from test_public_provider_writes import _draft, _stub
from test_typed_dashboard_graph import _dataset_validation

from datalens_dev_mcp.api.errors import InputContractError
from datalens_dev_mcp.authoring.validation import validate_drafts

WINDOWS = ("day", "week", "month", "quarter", "ytd", "year")
WINDOW = {"name": "window", "type": "string", "default": "full", "guid": "period",
          "template_enabled": True, "value_constraint": {"type": "regex", "pattern": "^(full|day|week|month|quarter|ytd|year)$"}}


@pytest.fixture(params=["yacloud", "enterprise"])
def profile(request, installation):
    if request.param == "enterprise":
        return request.getfixturevalue("enterprise_26_10")
    return installation("yacloud")


def period_dataset():
    draft = _draft("Dataset")
    draft["dataset"].update(
        template_enabled=True, parameters=[deepcopy(WINDOW)],
        source={"alias": "Totals", "source_type": "CH_SUBSELECT", "parameters": {
            "manual": True, "subsql": "SELECT '{{window}}' AS region, 1 AS amount, 1 AS order_id"}},
    )
    return draft


def _split_parameters(body):
    data = deepcopy(body["data"])
    params = data["dataset"]["result_schema"]
    data["dataset"]["result_schema"] = []
    actions = data["updates"]
    data["updates"] = [a for a in actions if a.get("field", {}).get("calc_mode") != "parameter"]
    tagged = [a["field"] for a in actions if a.get("field", {}).get("calc_mode") == "parameter"]
    assert bool(params) != bool(tagged)
    return data, params or tagged, bool(params)


def parameter_validation(body):
    data, params, native = _split_parameters(body)
    result = _dataset_validation({"data": data})
    field, = params
    assert field["cast"] == "string"
    assert field["default_value"] == ("full" if native else {"type": "string", "value": "full"})
    assert field["template_enabled"] is True and field["value_constraint"] == WINDOW["value_constraint"]
    setting = {"action": "update_setting", "setting": {"name": "template_enabled", "value": True}}
    if native:
        assert data["dataset"]["template_enabled"] is True and setting not in data["updates"]
    else:
        assert setting in data["updates"] and not data["dataset"].get("template_enabled")
    result["dataset"]["template_enabled"] = True
    result["dataset"]["result_schema"].append(dict(
        field, default_value="full", data_type="string", type="DIMENSION", valid=True,
    ))
    return result


def dated_dataset():
    draft = period_dataset()
    draft["dataset"]["parameters"].insert(0, {
        "name": "as_of", "guid": "report_date", "type": "date", "default": "2024-02-29", "template_enabled": True,
    })
    draft["dataset"]["source"]["parameters"]["subsql"] = (
        "SELECT '{{window}}' AS region, 1 AS amount, 1 AS order_id, toDate('{{as_of}}') AS report_date"
    )
    return draft


def dated_validation(body):
    data = deepcopy(body["data"])
    params = data["dataset"]["result_schema"]
    if params:
        value = params.pop(0)
        assert value["default_value"] == "2024-02-29"
    else:
        date_op, = [a for a in data["updates"] if a.get("field", {}).get("guid") == "report_date"]
        value = date_op["field"]
        assert value["default_value"] == {"type": "date", "value": "2024-02-29"}
        data["updates"].remove(date_op)
    assert value["guid"] == "report_date" and value["cast"] == "date"
    assert value["template_enabled"] is True and "value_constraint" not in value
    result = parameter_validation({"data": data})
    result["dataset"]["result_schema"].append(dict(
        value, default_value="2024-02-29", data_type="date", type="DIMENSION", valid=True,
    ))
    return result


def test_typed_date_and_constrained_window_share_one_source(profile, monkeypatch):
    _stub(profile, "Dataset", True, monkeypatch)
    profile.routes["validateDataset"] = dated_validation
    draft = dated_dataset()
    preflight = profile.invoke("editor_validate", drafts=[draft])
    assert preflight["ok"] and not preflight["provider_writes"]
    created = profile.invoke("object_create", drafts=[draft], destination={"workbook_id": "book"}, operation_id="dates")
    assert created["ok"] and created["results"][0]["write_verified"], created
    assert draft == dated_dataset()
    dataset = dict(profile.calls)["createDataset"]["dataset"]
    assert dataset["sources"][0]["parameters"]["subsql"] == draft["dataset"]["source"]["parameters"]["subsql"]
    fields = {f["guid"]: f for f in dataset["result_schema"] if f.get("calc_mode") == "parameter"}
    assert set(fields) == {"report_date", "period"} and dataset["template_enabled"] is True
    assert fields["report_date"]["default_value"] == "2024-02-29" and fields["report_date"]["cast"] == "date"
    assert "value_constraint" not in fields["report_date"] and fields["report_date"]["template_enabled"] is True
    assert fields["period"]["value_constraint"] == WINDOW["value_constraint"] and fields["period"]["template_enabled"]
    # This provider fixture now exposes the same saved revision as published.
    profile.routes["getDataset"]["publishedId"] = "next"
    for branch in ("saved", "published"):
        read = profile.invoke("object_get", object_type="dataset", object_id="dataset", branch=branch)
        assert read["ok"] and read["identity"]["revision_id"] == "next"
        assert read["object"]["dataset"]["result_schema"] == dataset["result_schema"]
    profile.routes["validateDataset"] = profile.routes["getDataset"]
    check = profile.invoke("dataset_validate", dataset_id="dataset", provider=True)
    assert check["ok"] and not check["provider_writes"] and check["validation"]["status"] == "valid"
    repeated = dict(profile.calls)["validateDataset"]
    assert repeated["workbookId"] == "book" and repeated["data"]["dataset"]["result_schema"] == dataset["result_schema"]
    assert "2024-02-29" not in str(check)


def test_invalid_or_unbounded_templates_never_reach_the_provider(profile):
    for patch in ({"default": "2023-02-29"}, {"default": "2024-04-31"}, {"default": "20240229"},
                  {"default": "2024-W09-4"}, {"default": "2024-02-29T00:00:00"}, {"default": "2024-02-29 "},
                  {"default": "2024-02-29' private"}, {"default": 20240229}, {"default": None},
                  {"value_constraint": WINDOW["value_constraint"]}, {"value_constraint": None},
                  {"type": "datetime", "default": "2024-02-29T00:00:00"}, {"type": "integer", "default": 1},
                  {"type": "string"}, {"type": "string", "default": "Весь период",
                   "value_constraint": {"type": "regex", "pattern": "^(Весь период|День)$"}}):
        draft = dated_dataset()
        draft["dataset"]["parameters"][0].update(patch)
        result = profile.invoke("editor_validate", drafts=[draft])
        assert not result["ok"] and "private" not in str(result) and not result["provider_writes"]
        issue, = result["items"][0]["errors"]
        assert issue["code"] == "dataset_parameters_invalid"
        if set(patch) == {"default"}:
            assert "YYYY-MM-DD" in issue["message"]
        if patch.get("type") == "string":
            assert "native snapshot" in issue["message"]
    draft = dated_dataset()
    del draft["dataset"]["template_enabled"]
    assert not profile.invoke("editor_validate", drafts=[draft])["ok"]
    draft = dated_dataset()
    del draft["dataset"]["parameters"][1]["value_constraint"]
    assert not profile.invoke("editor_validate", drafts=[draft])["ok"]
    assert not profile.calls


@pytest.mark.parametrize("changed", [{"cast": "string"}, {"data_type": "datetime"}, {"default_value": "2024-03-01"},
                                     {"template_enabled": False}, {"value_constraint": WINDOW["value_constraint"]}])
def test_provider_date_drift_blocks_creation(enterprise_26_10, monkeypatch, changed):
    site = enterprise_26_10
    _stub(site, "Dataset", True, monkeypatch)

    def drift(body):
        result = dated_validation(body)
        result["dataset"]["result_schema"][-1].update(changed)
        return result

    site.routes["validateDataset"] = drift
    result = site.invoke("object_create", drafts=[dated_dataset()], destination={"workbook_id": "book"},
                         operation_id="changed-date")
    assert not result["ok"] and "validateDataset" in dict(site.calls) and "createDataset" not in dict(site.calls)


def test_existing_native_parameter_snapshot_needs_no_conversion(profile, monkeypatch):
    from test_enterprise_26_10 import _secured_dataset

    _stub(profile, "Dataset", True, monkeypatch)
    draft = _draft("Dataset")
    del draft["dataset"]
    draft["snapshot"] = snapshot = _secured_dataset()
    dataset = snapshot["dataset"]
    dataset["template_enabled"] = True
    field = dataset["result_schema"][1]
    field.update(title="window", cast="string", template_enabled=True, default_value="full",
                 value_constraint=deepcopy(WINDOW["value_constraint"]))
    dataset["result_schema"].extend([
        dict(field, guid="scope", title="scope", default_value="Весь период",
             value_constraint={"type": "regex", "pattern": "^(Весь период|День)$"}),
        {"guid": "as_of", "title": "as_of", "type": "DIMENSION", "calc_mode": "parameter", "data_type": "date",
         "cast": "date", "template_enabled": True, "default_value": "2024-02-29", "valid": True},
    ])
    original = deepcopy(snapshot)
    result = profile.invoke("object_create", drafts=[draft], destination={"workbook_id": "book"},
                            operation_id="copy")
    assert result["ok"] and result["results"][0]["write_verified"], result
    assert snapshot == original and "validateDataset" not in dict(profile.calls)
    observed = profile.invoke("object_get", object_type="dataset", object_id="dataset")["object"]["dataset"]
    assert observed["template_enabled"] is True and observed["result_schema"] == original["dataset"]["result_schema"]
    assert observed["rls2"] == original["dataset"]["rls2"]


def test_typed_source_keeps_both_opt_ins_default_and_closed_constraint(profile, monkeypatch):
    _stub(profile, "Dataset", True, monkeypatch)
    profile.routes["validateDataset"] = parameter_validation
    draft = period_dataset()
    checked = validate_drafts([draft], installation=profile.config.installation)
    assert checked["ok"], checked["items"][0]["errors"]
    created = profile.invoke("object_create", drafts=[draft], destination={"workbook_id": "book"}, operation_id="period")
    assert created["ok"] and created["results"][0]["write_verified"], created
    assert draft == period_dataset()
    payload = deepcopy(dict(profile.calls)["validateDataset"])
    data = payload["data"]
    if profile.config.installation == "enterprise":
        field, = data["dataset"]["result_schema"]
        assert field["default_value"] == "full" and field["guid"] == "period"
        assert all(a.get("field", {}).get("calc_mode") != "parameter" for a in data["updates"])
        data["dataset"]["result_schema"] = []
        op = {"action": "add_field", "field": field}
        data["updates"].append(op)
    else:
        assert data["dataset"]["result_schema"] == []
        op, = [a for a in data["updates"] if a.get("field", {}).get("calc_mode") == "parameter"]
        assert op["field"]["default_value"] == {"type": "string", "value": "full"}
    for bad in ("full", {"value": "full"}, {"type": "integer", "value": "full"},
                {"type": "string"}, {"type": "other", "value": "full"}):
        op["field"]["default_value"] = bad
        with pytest.raises(InputContractError):
            profile.registry.validate("validateDataset", payload)
    saved = dict(profile.calls)["createDataset"]["dataset"]
    assert saved["template_enabled"] is True
    param = saved["result_schema"][-1]
    assert param["guid"] == "period" and param["calc_mode"] == "parameter" and param["template_enabled"] is True
    assert param["value_constraint"] == WINDOW["value_constraint"] and param["default_value"] == "full"
    reopened = profile.invoke("object_get", object_type="dataset", object_id="dataset", branch="saved")
    assert reopened["object"]["dataset"]["result_schema"][-1] == param


@pytest.mark.parametrize("lost", ["template_enabled", "value_constraint", "default_value", "dataset", "extra", "type"])
def test_provider_cannot_silently_change_the_parameter_contract(enterprise_26_10, monkeypatch, lost):
    site = enterprise_26_10
    _stub(site, "Dataset", True, monkeypatch)

    def changed(body):
        reply = parameter_validation(body)
        state = reply["dataset"]
        if lost == "dataset":
            state["template_enabled"] = False
        elif lost == "type":
            state["result_schema"][-1]["data_type"] = "integer"
        elif lost == "extra":
            state["result_schema"].append(dict(state["result_schema"][-1], guid="extra", title="Other"))
        elif lost == "default_value":
            state["result_schema"][-1][lost] = "day"
        else:
            del state["result_schema"][-1][lost]
        return reply

    site.routes["validateDataset"] = changed
    result = site.invoke("object_create", drafts=[period_dataset()], destination={"workbook_id": "book"},
                         operation_id="changed")
    assert not result["ok"] and "validateDataset" in dict(site.calls) and "createDataset" not in dict(site.calls)


def test_invalid_typed_parameters_fail_locally_without_echoing_private_values():
    for patch in ({"default": "private-outside-list"}, {"value_constraint": {"type": "regex", "pattern": ".*"}},
                  {"value_constraint": None}, {"type": "boolean", "default": 1},
                  {"template_enabled": "true"}, {"guid": "order_count"}, {"name": "Region"}, {"unknown": "private-key"}):
        draft = period_dataset()
        draft["dataset"]["parameters"][0].update(patch)
        for edition in ("yacloud", "enterprise"):
            result = validate_drafts([draft], installation=edition)
            assert not result["ok"] and "private-" not in str(result) and not result["provider_writes"]


def test_parameter_defaults_stay_typed_and_source_access_stays_off(profile, monkeypatch):
    _stub(profile, "Dataset", True, monkeypatch)
    draft = _draft("Dataset")
    defaults = [("integer", 0, "0"), ("boolean", False, "false"), ("float", 0.5, "0.5"),
                ("string", "", ""), ("date", "2026-01-04", "2026-01-04"),
                ("datetime", "2026-01-04T13:00:00Z", "2026-01-04T13:00:00Z")]
    draft["dataset"]["parameters"] = [
        {"name": "key_" + kind, "type": kind, "default": value} for kind, value, _ in defaults
    ]

    def validate(body):
        data, fields, native = _split_parameters(body)
        assert native == (profile.config.installation == "enterprise")
        assert not data["dataset"].get("template_enabled")
        assert any(op["action"] == "refresh_source" for op in data["updates"])
        reply = _dataset_validation({"data": data})
        for f, (kind, value, observed) in zip(fields, defaults, strict=True):
            if native:
                assert f["default_value"] == observed
            else:
                assert f["default_value"] == {"type": kind, "value": value}
                assert type(f["default_value"]["value"]) is type(value)
            assert "value_constraint" not in f and not f.get("template_enabled")
            reply["dataset"]["result_schema"].append(dict(f, type="DIMENSION", valid=True,
                                                          default_value=observed, data_type=kind))
        return reply

    profile.routes["validateDataset"] = validate
    result = profile.invoke("object_create", drafts=[draft], destination={"workbook_id": "book"}, operation_id="values")
    assert result["ok"] and result["results"][0]["write_verified"], result
    assert not dict(profile.calls)["createDataset"]["dataset"].get("template_enabled")


def test_expanded_diff_keeps_reordered_or_ambiguous_ids_atomic():
    from datalens_dev_mcp.objects.write import semantic_diff

    before = [{"id": "a"}, {"id": "b"}]
    for after in (before[::-1], [before[0], before[0]], [before[0]], [{"x": 1}, {"x": 2}]):
        assert semantic_diff(before, after, address_items=True) == [{"path": "/", "before": before, "after": after}]


def test_guide_default_and_each_explicit_view_share_the_declared_parameter(profile, tmp_path):
    skills = Path(__file__).parents[2] / "skills"

    def example(route, section):
        text = (skills / route).read_text(encoding="utf-8").split("## " + section)[1]
        return json.loads(text.split("```json")[1].split("```")[0])

    dataset = example("datalens-dataset-wizard/references/dataset-wizard-contracts.md", "Constrained source parameters")
    group = example("datalens-dashboard/references/composition.md", "Parameters in a group of charts")
    draft = _draft("Dashboard")
    draft["dashboard"]["tabs"][0]["items"] = [group]
    check = profile.invoke("editor_validate", drafts=[dataset])
    assert check["ok"] and not check["provider_writes"], check
    preview = profile.invoke("editor_validate", drafts=[draft], destination={"workbook_id": "book"},
                             output_dir=str(tmp_path / "local"))
    assert preview["ok"] and not preview["provider_writes"], preview
    artifact = preview["items"][0]["prepared_request"]
    body = json.loads(Path(artifact["artifact_path"]).read_text(encoding="utf-8"))
    profile.registry.validate("createDashboard", body)
    param, as_of = dataset["dataset"]["parameters"]
    assert as_of["type"] == "date" and as_of["default"] == "2024-02-29" and as_of["template_enabled"]
    assert "{{" + as_of["name"] + "}}" in dataset["dataset"]["source"]["parameters"]["subsql"]
    assert param["default"] == "full" and param["value_constraint"] == WINDOW["value_constraint"]
    assert "{{" + param["name"] + "}}" in dataset["dataset"]["source"]["parameters"]["subsql"]
    assert [v["params"] for v in views(body)] == [{param["guid"]: [code]} for code in WINDOWS]
    assert all(v["enableHint"] and v["hint"] for v in views(body))


def period_dashboard():
    draft = _draft("Dashboard")
    charts = [{"chart_id": "volume", "title": k, "main": i == 2, "order": i, "hint": "Window " + k,
               "params": {"period": [k], "group": ["all"]}} for i, k in reversed(list(enumerate(WINDOWS)))]
    draft["dashboard"]["tabs"][0]["items"] = [
        {"kind": "chart_group", "item_id": "periods", "charts": charts, "at": [0, 0, 24, 10]},
        {"kind": "chart", "item_id": "all", "chart_id": "volume", "title": "Overall",
         "hint": "Default window", "at": [24, 0, 12, 10]},
    ]
    return draft


def views(snapshot):
    items = snapshot.get("entry", snapshot)["data"]["tabs"][0]["items"]
    return [tab for item in items for tab in item["data"]["tabs"]]


def test_one_chart_six_periods_diff_one_view_and_reopen_published(profile):
    first = _state(profile, "Dashboard")["entry"]
    target = {"object_type": "dashboard", "object_id": "dashboard"}
    revisions = {}
    pointers = {"saved": "original", "published": "original"}

    def read(body):
        selected = body.get("revId") or pointers[body.get("branch", "saved")]
        return {"entry": dict(deepcopy(revisions[selected]), savedId=pointers["saved"],
                              publishedId=pointers["published"], revId=selected)}

    def create(body):
        revisions["original"] = dict(first, **deepcopy(body["entry"]))
        return read({})

    def update(body):
        if body["mode"] == "save":
            revisions["new"] = dict(deepcopy(revisions["original"]), data=deepcopy(body["entry"]["data"]))
            pointers["saved"] = "new"
        else:
            assert body["mode"] == "publish" and body["entry"]["revId"] == "new"
            pointers["published"] = "new"
        return read({})

    profile.routes.update(createDashboard=create, getDashboard=read, updateDashboard=update)
    draft = period_dashboard()
    result = profile.invoke("object_create", drafts=[draft], destination={"workbook_id": "book"}, operation_id="views")
    assert result["ok"] and result["results"][0]["write_verified"], result
    before = views(revisions["original"])
    assert draft == period_dashboard()
    assert [t["chartId"] for t in before] == ["volume"] * 7
    assert [t["params"] for t in before] == [{"period": [k], "group": ["all"]} for k in WINDOWS] + [{}]
    assert [t["title"] for t in before[:6] if t["isDefault"]] == ["month"]
    assert len({t["id"] for t in before}) == 7

    edit = {"id": before[1]["id"], "patch": {"params": {"period": ["full"]}}}
    change = {"dashboard_patch": {"tabs": [{"id": "tab", "items": {"update": [
        {"id": "periods", "charts": {"update": [edit]}}]}}]}}
    desired = deepcopy(before)
    desired[1]["params"]["period"] = ["full"]
    compact = profile.invoke("object_diff", **target, **change)
    assert "proposed" not in compact and compact["changes"][0]["path"].endswith("/data/tabs")
    preview = profile.invoke("object_diff", **target, **change, include_proposed=True)
    assert preview["ok"] and views(preview["proposed"]) == desired, preview
    difference, = preview["changes"]
    assert difference["path"].endswith("/data/tabs/0/items/0/data/tabs/1/params/period")
    assert difference["before"] == ["week"] and difference["after"] == ["full"]
    saved = profile.invoke("object_update", changes=[dict(target, **change, expected_revision="original")],
                           operation_id="change")
    assert saved["ok"] and saved["results"][0]["write_verified"], saved

    def reopen(branch, revision, expected):
        readback = profile.invoke("object_get", **target, branch=branch)
        assert readback["ok"] and readback["identity"]["revision_id"] == revision
        assert views(readback["object"]) == expected

    reopen("saved", "new", desired)
    reopen("published", "original", before)
    publish = profile.invoke("object_publish", targets=[dict(target, expected_saved_revision="new")],
                             operation_id="ship")
    assert publish["ok"] and publish["results"][0]["write_verified"], publish
    reopen("published", "new", desired)
    assert views(revisions["original"]) == before


def test_chart_parameters_omission_explicit_value_empty_result_and_zero(profile):
    def chart(request):
        # Simulate only the provider response. Independently inspect every exact outgoing parameter below.
        supplied = request.get("params", {})
        period = supplied.get("period", ["full"])[0]
        day = supplied.get("report_date", ["2024-02-29"])[0]
        rows = {"2024-02-29": {"full": [[45]], "day": [[0]], "month": []},
                "2024-03-01": {"full": [[48]], "day": [[3]]}}[day][period]
        return {"chartType": "wizard", "results": [{"schema": [{"name": "Amount", "type": "integer"}], "rows": rows}]}

    profile.routes["getChartData"] = chart
    payloads = [{}, {"params": {"report_date": ["2024-03-01"]}},
                {"params": {"report_date": ["2024-03-01"], "period": ["day"]}},
                {"params": {"period": ["day"]}}, {"params": {"period": ["month"]}}, {}]
    for params, expected in zip(payloads, [[[45]], [[48]], [[3]], [[0]], [], [[45]]], strict=True):
        result = profile.invoke("chart_data", chart_id="volume", **params)
        assert result["ok"] and result["complete"] and result["statistics"]["rows"] == len(expected), result
        assert result["results"][0]["rows"] == expected
    assert [body for method, body in profile.calls if method == "getChartData"] == [
        dict(chartId="volume", **args) for args in payloads]
