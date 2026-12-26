import io
import json
import subprocess
from urllib import error, request

import pytest

from datalens_dev_mcp.api.client import HttpJsonTransport
from datalens_dev_mcp.api.errors import DataLensApiError, error_response
from datalens_dev_mcp.authoring.recipes import compile_recipe


def test_advanced_exports_only_displayed_measures():
    bindings = {"metric": {"label": "Counts"}, "date": {}, "comparison": {"method": "previous_window"},
                "prepared_data": {"categories": ["2026-01-01", "2026-01-02"],
                                  "comparisonCategories": ["2025-12-30", "2025-12-31"],
                                  "series": [{"name": "Visits", "type": "line", "values": [0, None],
                                              "comparisonValues": [4, 7], "internal": "private"}]}}
    code = compile_recipe("period_series", bindings)["draft"]["tabs"]["prepare.js"]
    program = ("const outputs=[];const Editor={setRawData:data=>outputs.push(data),wrapFn:fn=>fn};\n"
               + code + "\nconsole.log(JSON.stringify(outputs))")
    result = json.loads(subprocess.check_output(["node", "-"], input=program, encoding="utf-8"))
    assert len(result) == 1 and "private" not in str(result)
    assert result[0][1:] == [["2026-01-01", "Visits", 0, "2025-12-30", 4],
                            ["2026-01-02", "Visits", None, "2025-12-31", 7]]


def test_wizard_recipe_format_scale_and_native_options():
    bindings = {"category": {"field_guid": "category"}, "dataset_id": "ds",
                "metric": {"field_guid": "amount", "value_scale": "fraction", "label": "Share"},
                "native": {"legend_position": "right"}}
    draft = compile_recipe("categorical_bar", bindings)["draft"]["wizard"]
    assert draft["formats"]["amount"]["format"] == "percent" and draft["legend_position"] == "right"
    bindings["metric"]["value_scale"] = "percent"
    draft = compile_recipe("categorical_bar", bindings)["draft"]["wizard"]
    assert draft["formats"]["amount"]["postfix"] == "%" and "format" not in draft["formats"]["amount"]
    bindings["native"] = {"chartId": "cannot-replace-identity"}
    with pytest.raises(ValueError):
        compile_recipe("categorical_bar", bindings)


def test_tiny_native_table_and_nonadditive_measures():
    bindings = {"columns": [{"field_guid": "name"}, {"field_guid": "ratio", "aggregation": "ratio"}],
                "dataset_id": "ds", "object_name": "Share", "row_count": 7}
    draft = compile_recipe("native_detail_table", bindings)["draft"]["wizard"]
    assert not draft["table"]["pagination"] and not draft["table"]["totals"]


@pytest.mark.parametrize("status", [200, 422])
def test_chart_source_diagnostics_do_not_expose_error_text(monkeypatch, status):
    body = {"code": "CHART_DATA_LIMIT_EXCEEDED", "details": {"sources": [
        {"code": "ERR.DB.PERMISSION", "status": 403, "message": "private SQL"},
        {"status": 500, "code": "invalid description with private details"}]}}
    def invoke(req, **kwargs):
        data = io.BytesIO(json.dumps(body).encode())
        if status == 422:
            raise error.HTTPError(req.full_url, status, "provider", {}, data)
        return data
    monkeypatch.setattr(request, "urlopen", invoke)
    with pytest.raises(DataLensApiError) as exc:
        HttpJsonTransport("https://example.invalid").call("getChartData", {}, {})
    output = error_response(exc.value)
    assert output["status"] == "data_limit_exceeded" and "private" not in str(output)
    assert output["provider_diagnostics"]["sources"][0]["code"] == "ERR.DB.PERMISSION"
    assert output["provider_diagnostics"]["sources"][0]["status"] == 403
