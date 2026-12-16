"""Presentation is derived from actual headers, visible values and locale."""

from test_visual_family_runtime import _run_renderer
from test_visual_fidelity import render

from datalens_dev_mcp.authoring.recipes import list_recipes


def test_only_observed_headers_and_statuses_are_generated():
    rows = [
        {
            "label": "Длинная строка",
            "cells": [
                {"value": "<R2>", "status": "swChange"},
                {"value": "X", "status": "missing", "manual_status": "config_error"},
            ],
        }
    ]
    columns = [{"key": name, "headers": ["Результат", name]} for name in ("Первый", "Второй")]
    data = {"rows": rows, "columns": columns}
    contract = list_recipes()["comparison_matrix"]["visual_contract"]
    output = _run_renderer("version_matrix_renderer.js", data, contract, target_id="matrix-cell-0-0")
    assert output["html"].count('role="rowheader"') == 2
    assert output["html"].count('role="columnheader"') == 3
    assert "RELEASE" not in output["html"] and "--g-color-text-link" not in output["html"]
    assert "Изменение ПО" in output["html"] and "Изменение ПО" in output["tooltip"]
    assert "Ошибка настройки" in output["html"] and "Нет значения" not in output["html"]
    assert "&lt;R2&gt;" in output["html"]
    assert "Результат<br>Первый" in output["tooltip"]
    columns[0]["headers"] = ["A < B", "R\u00b72"]
    contract["locale"] = "en"
    output = _run_renderer("version_matrix_renderer.js", data, contract, target_id="matrix-cell-0-0")
    assert "A &lt; B<br>R\u00b72" in output["tooltip"]
    assert "Software change" in output["html"] and "Software change" in output["tooltip"]


def test_weekly_uses_locale_and_wraps_the_sticky_key():
    bindings = {
        "metric": {},
        "date": {},
        "group": {},
        "prepared_data": {
            "weeks": [{"label": "01.01–07.01"}],
            "rows": [{"label": "Длинное название направления 1", "values": [0]}],
        },
    }
    size = {"width": 376, "height": 173}
    html = render("weekly_totals_table", bindings, size)
    assert ">Группа<" in html and ">ИТОГО<" in html
    assert "white-space:normal" in html.split('data-id="weekly-row-label-0"', 1)[1].split(">", 1)[0]
    en = render("weekly_totals_table", bindings, size, {"locale": "en"})
    assert ">Group<" in en
    manual = render("weekly_totals_table", bindings, size, {"table": {"first_column_label": "Команда"}})
    assert ">Команда<" in manual


def test_heatmap_protects_sticky_corner_and_row_from_scrolled_values():
    data = {"grain": "hour", "row_labels": ["Пн"], "column_labels": ["00", "01"], "values": [[0, 7]]}
    html = _run_renderer("heatmap_renderer.js", data, list_recipes()["heatmap"]["visual_contract"])["html"]
    assert "position:sticky;top:0;left:0;" in html
    assert "isolation:isolate" in html
