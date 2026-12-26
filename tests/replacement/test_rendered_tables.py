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


def test_hover_describes_the_column_after_grouping_and_calendar_sort():
    matrix = {"columns": [{"headers": ["Status", "A"], "hint": "A < B."},
                          {"headers": ["Status", "B"], "hint": "Other"}],
              "rows": [{"label": "X", "cells": [{"value": 0}, {"value": 1}]}]}
    config = list_recipes()["comparison_matrix"]["visual_contract"]
    result = _run_renderer("version_matrix_renderer.js", matrix, config, target_id="matrix-head-1-0")
    assert 'data-id="matrix-head-1-0"' in result["html"]
    assert "A &lt; B</div>" in result["tooltip"] and "Other" not in result["tooltip"]
    assert "Status<br>A" in result["tooltip"] and "\u00b7" not in result["tooltip"]
    assert 'data-id="matrix-head-0-0"' not in result["html"]  # The parent spans two different hints.

    numeric = {"rows": [{"label": "X", "previous": -5, "current": 0}]}
    delta = _run_renderer("version_matrix_renderer.js", numeric, config, target_id="matrix-head-0-3")
    assert "модуля предыдущего" in delta["tooltip"] and "нулевой базе" in delta["tooltip"]
    assert "значения. При" in delta["tooltip"] and "не определен</div>" in delta["tooltip"]

    weekly = {"weeks": [{"date_from": "2026-01-05", "date_to": "2026-01-11"},
                        {"date_from": "2025-12-29", "date_to": "2026-01-04", "observed_from": "2026-01-01"}],
              "rows": [{"label": "X", "values": [20, 0]}]}
    weekly["weeks"][1]["hint"] = "A < B."
    config = list_recipes()["weekly_totals_table"]["visual_contract"]
    config["labels"]["unit"] = "kW\u00b7h"
    result = _run_renderer("weekly_totals_renderer.js", weekly, config, target_id="weekly-head-0")
    assert "A &lt; B<br>" in result["tooltip"] and "<br>kW\u00b7h" in result["tooltip"]
    assert " \u00b7 " not in result["tooltip"]
    assert 'data-id="weekly-head-0"' in result["html"]
    assert "2026-01-01" in result["tooltip"] and "2026-01-04" in result["tooltip"]
    assert "2026-01-05" not in result["tooltip"]
    total = _run_renderer("weekly_totals_renderer.js", weekly, config, target_id="weekly-head-total")
    assert "недели. Если" in total["tooltip"] or "Сумма значений" in total["tooltip"]
    assert ".<br>" not in total["tooltip"]


def test_authored_paragraphs_match_in_native_and_dynamic_hints_without_rewriting_data():
    from datalens_dev_mcp.assets.hints import hint_text

    note = "Считаем за месяц.\r\nДелим на 2,5.  \r\n\r\nСумма в тыс. руб.\n\nДальше...\n\nГотово."
    expected = note.replace("2,5.", "2,5").removesuffix(".")
    assert hint_text(note) == expected
    assert hint_text("В п. п.\n\nДоля, ед.") == "В п. п.\n\nДоля, ед."
    assert hint_text("Сеть.\n\nhttps://example.org/data.") == "Сеть\n\nhttps://example.org/data."
    assert hint_text("Пояснение.\n\n```\nData.\n```") == "Пояснение\n\n```\nData.\n```"
    value = {"value": "v1.", "tooltip": note, "provenance": "Source."}
    data = {"columns": [{"headers": ["Release."]}], "rows": [{"label": "X", "cells": [value]}]}
    config = list_recipes()["comparison_matrix"]["visual_contract"]

    def tip():
        return _run_renderer("version_matrix_renderer.js", data, config,
                             target_id="matrix-cell-0-0")["tooltip"]

    rendered = tip()
    assert expected in rendered and "v1.</div>" in rendered and "Release.</div>" in rendered
    value.pop("tooltip")
    assert "Source.</div>" in tip()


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
