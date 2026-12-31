"""The service supplies _sys values. User parameters and quoted text remain independent."""
from copy import deepcopy
from types import SimpleNamespace

import pytest
from test_conditional_join import conditional_dataset
from test_dashboard_controls_v3 import example
from test_period_parameters import period_dataset
from test_public_provider_writes import _stub
from test_typed_dashboard_graph import _dataset_validation

from datalens_dev_mcp.api.errors import InputContractError
from datalens_dev_mcp.dataset.contracts import field_dependencies
from datalens_dev_mcp.dataset.parameters import typed_parameters
from datalens_dev_mcp.wizard.authoring import _local_fields


def test_system_value_does_not_require_a_fabricated_field(installation):
    site = installation()
    draft = conditional_dataset()
    field = next(f for f in draft["dataset"]["fields"] if f["guid"] == "display")
    field["formula"] = 'IF([_sys.user_language] = "ru", [Safe label], [Code])'
    check = site.invoke("editor_validate", drafts=[draft])
    assert check["ok"], check
    fields = {"display": field, "code": {"title": "Code"}, "label": {"title": "Safe label"}}
    assert field_dependencies(fields, {"display"}) == (set(fields), True)
    local = {"guid": "diff", "title": "Days", "formula": "DATEDIFF([Date], [_sys.today])",
             "type": "DIMENSION", "data_type": "integer"}
    dataset = SimpleNamespace(result_schema=[{"guid": "date", "title": "Date"}])
    assert "diff" in _local_fields(dataset, {"local_fields": [local]})
    local["formula"] = "DATEDIFF([Date], [_sys.tomorrow])"
    with pytest.raises(ValueError, match="system parameter"):
        _local_fields(dataset, {"local_fields": [local]})
    local["formula"] = 'LEN("[_sys.tomorrow]")'
    assert "diff" in _local_fields(dataset, {"local_fields": [local]})


def test_server_only_template_has_no_user_defaults_or_late_activation(enterprise_26_10, monkeypatch):
    site = enterprise_26_10
    _stub(site, "Dataset", True, monkeypatch)
    draft = period_dataset()
    ds = draft["dataset"]
    ds.pop("parameters")
    source = ds["source"]["parameters"]
    source["subsql"] = source["subsql"].replace("window", "_sys.user_timezone")
    original = deepcopy(draft)

    def validate(request):
        payload = request["data"]
        assert payload["dataset"]["template_enabled"] is True
        assert payload["dataset"]["result_schema"] == []
        assert not any(a["action"] in ("refresh_source", "update_setting") for a in payload["updates"])
        result = _dataset_validation(request)
        result["dataset"]["template_enabled"] = True
        return result

    site.routes["validateDataset"] = validate
    result = site.invoke("object_create", drafts=[draft], destination={"workbook_id": "book"})
    assert result["ok"] and result["results"][0]["write_verified"], result
    assert original == draft
    sent = dict(site.calls)["createDataset"]["dataset"]
    assert sent["template_enabled"] and all(f["calc_mode"] != "parameter" for f in sent["result_schema"])
    source["subsql"] += " WHERE '{{unsafe}}' = 'x'"
    with pytest.raises(InputContractError):
        typed_parameters(ds)


def test_system_overrides_stop_before_dispatch_without_echoing_values(installation):
    for edition in ("yacloud", "enterprise"):
        site = installation(edition)
        for key in ("_sys.today", "_sys.user_id", "_sys.user_timezone", "_sys.last_cache_invalidation",
                    "_sys.user_language", "_sys.unknown"):
            args = {"chart_id": "chart", "params": {key: "private-input"}, "timing_only": True}
            result = site.invoke("chart_data", **args)
            assert not result["ok"] and result["code"] == "input_error" and "private-input" not in str(result)
        dashboard = example({"param_name": "_sys.today", "element": "date"})
        result = site.invoke("editor_validate", drafts=[dashboard])
        assert not result["ok"] and "system parameter" in str(result).lower(), result
        report = site.invoke("editor_validate", drafts=[example({"param_name": "period", "element": "date"})])
        assert report["ok"], report
        with pytest.raises(InputContractError, match="system parameter"):
            typed_parameters({"parameters": [{"name": "_sys.today", "default": "2025-01-01", "type": "date"}]})
        assert not site.calls


@pytest.mark.parametrize("key", [
    "ERR.DS_API.SOURCE_CONFIG.PARAMETER_VALUE_INVALID.SYSTEM_PARAMETER_NOT_SETTABLE",
    "ERR.DS_API.SOURCE_CONFIG.UNKNOWN_SYSTEM_PARAMETER_TYPE",
])
def test_system_parameter_reason_survives_generic_validation_error(installation, monkeypatch, key):
    from test_chart_fetch_error import _reject

    from datalens_dev_mcp.api.errors import DataLensApiError
    from datalens_dev_mcp.dataset.contracts import validation_failure

    site = installation()
    _reject(site, monkeypatch, 400, {"code": "ERR.DS_API.VALIDATION.ERROR", "details": {"dataset": {"errors": [
        {"code": key, "message": "private-SQL"}, {"code": "private-other", "value": "private-input"},
    ]}}})
    with pytest.raises(DataLensApiError) as exc:
        site.runtime.api.transport.call("validateDataset", {}, {})
    result = validation_failure(exc.value)
    assert result["provider_code"] == "ERR.DS_API.VALIDATION.ERROR"
    assert result["validation"]["error_codes"] == [key] and "system parameter" in result["next_action"].lower()
    assert "private-" not in str(result) and result["provider_writes"] == 0


@pytest.mark.parametrize("status,nested", [(429, False), (422, True), (400, False)])
def test_connection_request_limit_is_not_queued_or_retried(installation, monkeypatch, status, nested):
    from dataclasses import replace

    from test_chart_fetch_error import _reject

    site = installation()
    site.runtime.api.config = replace(site.config, read_retries=2)
    key = "CONNECTION_REQUEST_LIMIT_EXCEEDED"
    event = {"code": key, "message": "private-SQL", "details": {"retry_after": 45}}
    body = {"error": event}
    if nested:
        body = {"code": "BAD_REQUEST", "details": {"sources": [event]}}
    calls = _reject(site, monkeypatch, status, body)
    result = site.invoke("chart_data", chart_id="chart", timing_only=True, params={"example": "private-input"})
    assert result["code"] == "connection_request_limit" and result["provider_code"] == key, result
    assert result["http_status"] == status and result["retry_after_sec"] == 45 and len(calls) == 1
    assert not result["values_verified"] and not result["visual_verified"]
    assert "private-" not in str(result) and "not queued" in result["next_action"]


def test_generic_http_limit_does_not_infer_a_connection_or_copy_details(installation, monkeypatch):
    from test_chart_fetch_error import _reject

    site = installation()
    _reject(site, monkeypatch, 429, {"code": "private-code", "message": "CONNECTION_REQUEST_LIMIT_EXCEEDED",
                                    "details": {"retry_after": 15}})
    result = site.invoke("chart_data", chart_id="chart", timing_only=True)
    assert result["code"] == "rate_limited" and not result.get("provider_code") and "retry_after_sec" not in result
    assert "private-" not in str(result)


def test_cloud_context_names_are_reviewed_on_enterprise_without_exposing_the_formula(installation):
    from test_native_wizard import draft as wizard

    first = period_dataset()
    first["dataset"]["source"]["parameters"]["subsql"] += ", '{{_sys.last_cache_invalidation}}' AS point"
    second = wizard("line", local_fields=[{"guid": "context", "type": "DIMENSION", "title": "Context",
                                          "data_type": "string", "formula": 'CONCAT([_sys.user_id], "private-input")'}])
    first["client_ref"], second["client_ref"] = "period_source", "period_chart"
    original = deepcopy([first, second])
    for edition in ("enterprise", "yacloud"):
        site = installation(edition)
        check = site.invoke("editor_validate", drafts=[first, second])
        assert check["ok"], check
        warnings = [w for w in check["warnings"] if w["code"] == "system_parameter_unverified"]
        assert [w["path"] for w in warnings] == (["drafts/0/dataset/source/parameters/subsql",
                                                "drafts/1/wizard/local_fields/0/formula"] if edition == "enterprise" else [])
        assert "private-input" not in str(warnings) and [first, second] == original
        assert not site.calls
    second["wizard"]["local_fields"][0]["formula"] = 'CONCAT([_sys.user_language], "[_sys.user_id]")'
    result = installation("enterprise").invoke("editor_validate", drafts=[second])
    assert result["ok"] and "system_parameter_unverified" not in str(result["warnings"])


def test_url_target_review_distinguishes_literals_expressions_and_editions(installation):
    from test_native_wizard import draft as wizard

    dataset = conditional_dataset()
    field = next(f for f in dataset["dataset"]["fields"] if f["guid"] == "display")
    field["formula"] = """URL(CONCAT("https://example.org/?q=,", [Code]), [Safe label], /* mode */ 'private-input')"""
    local = {"guid": "link", "type": "DIMENSION", "title": "Link", "data_type": "string"}
    formulas = [
        """URL("a,b", "text", NEW_TAB)""", """url("/", "text", "_self")""",
        """URL("/", "text", IF(1=1, '_auto', '_blank'))""",
        """URL("/", "a,b") /* URL("/", "a", "bad") */""", """'URL(1,2,"bad")'""",
    ]
    chart = wizard("line", local_fields=[dict(local, guid=f"link{i}", title=f"Link {i}", formula=f)
                                         for i, f in enumerate(formulas)])
    drafts = [dataset, chart]
    before = deepcopy(drafts)
    for edition in ("yacloud", "enterprise"):
        site = installation(edition)
        review = site.invoke("editor_validate", drafts=drafts)
        assert review["ok"] and not site.calls and drafts == before, review
        warnings = [w for w in review["warnings"] if w["code"].startswith("url_target")]
        assert warnings[0]["code"] == "url_target_literal" and warnings[0]["path"].endswith("/formula")
        assert "private-input" not in str(warnings)
        assert [w["path"] for w in warnings[1:]] == (
            [f"drafts/1/wizard/local_fields/{i}/formula" for i in range(3)] if edition == "enterprise" else []
        )
