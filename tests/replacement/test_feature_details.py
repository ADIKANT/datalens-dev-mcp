"""Feature discovery must describe one connector, chart type or Editor subtype accurately."""
import pytest

from datalens_dev_mcp.server import call_tool


@pytest.mark.parametrize("edition", ["enterprise", "yacloud"])
def test_targeted_connector_and_visualization(edition):
    result = call_tool("dl_capabilities", {"installation": edition, "connector_type": "postgres",
                                           "visualization": "line", "editor_variant": "table_node"})["structuredContent"]
    assert result["ok"]
    assert set(result["connector"]["sources"]) == {"PG_SUBSELECT", "PG_TABLE"}
    assert result["connector"]["ql_language"] == "sql"
    assert ("readwrite" in result["connector"]["sql_levels"]) == (edition == "yacloud")
    assert "activities" in result["editor"]["tabs"]
    assert result["visualization"]["type"] == "line"
    assert "metricComparison" not in result["visualization"]["settings"]
    assert ("shapes.settings.interpolation" in result["visualization"]["settings"]) == (edition == "yacloud")


@pytest.mark.parametrize("connector", ["promql", "monitoring"])
def test_ql_only_connectors_have_no_dataset(connector):
    result = call_tool("dl_capabilities", {"installation": "yacloud", "connector_type": connector})["structuredContent"]
    assert result["connector"]["dataset"] is False
    assert not result["connector"]["sources"]
    assert result["connector"]["ql_language"] in {"promql", "monitoringql"}


def test_connector_from_release_requires_swagger():
    result = call_tool("dl_capabilities", {"installation": "enterprise", "connector_type": "starrocks"})["structuredContent"]
    assert result["connector"]["status"] == "not_in_schema"
    assert "sources" not in result["connector"]
