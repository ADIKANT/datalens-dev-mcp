"""Keep live operator instructions and distributable skills in step with the actual MCP surface."""
import json
import re
from pathlib import Path

import pytest

from datalens_dev_mcp.api.sdk_adapter import SDK_VERSION
from datalens_dev_mcp.server import list_tools

ROOT = Path(__file__).resolve().parents[2]
TOOLS = {tool["name"] for tool in list_tools()}
BASIC = {"datalens-inspect", "datalens-dashboard", "datalens-editor", "datalens-dataset-wizard", "datalens-maintenance", "datalens-access-admin", "datalens-sql"}
CATALOG = ROOT / "skills"
NAMES = re.compile(r"\bdl_[a-z][a-z0-9_]+\b")
LINK = re.compile(r"\]\((?!https?://|mailto:|#)([^ )#]+)(?:#[^ )]+)?\)")


@pytest.mark.parametrize("name", ["tools.md", "tools_en.md"])
def test_tool_reference_mentions_every_public_tool(name):
    doc = (ROOT / "docs" / name).read_text()
    assert set(NAMES.findall(doc)) == TOOLS


def test_current_documentation_contains_only_real_tool_names():
    for filename in ["README.md", "README_en.md", "docs/installation.md", "docs/configuration.md",
                     "docs/configuration_en.md", "docs/datalens/api_contract_coverage.md",
                     "docs/access.md", "docs/access_en.md", "docs/editor-authoring.md", "docs/contract-updates.md", "docs/administration.md", "docs/sql.md"]:
        doc = (ROOT / filename).read_text()
        assert not set(NAMES.findall(doc)) - TOOLS, filename
    for filename in ["README.md", "README_en.md", "docs/installation.md"]:
        assert SDK_VERSION in (ROOT / filename).read_text()


def test_bundled_skill_references_resolve_without_repository():
    root = ROOT / json.loads((ROOT / ".codex-plugin/plugin.json").read_bytes())["skills"]
    assert BASIC <= {p.parent.name for p in root.glob("*/SKILL.md")}
    for path in root.rglob("*.md"):
        content = path.read_text()
        assert not set(NAMES.findall(content)) - TOOLS, path
        for rel in LINK.findall(content):
            target = (path.parent / rel).resolve()
            assert root in target.parents and target.is_file(), (path, rel)
    checks = {
        "datalens-dashboard/references/decision-quality.md": ["420", "14", "94%", "dl_chart_data",
                                                            "dl_screenshot", "dl_entry_state_get", "chart_group"],
        "datalens-editor/references/javascript.md": ["Editor.getId", "Editor.setRawData", "activities", "params.js"],
        "datalens-dataset-wizard/references/dataset-wizard-contracts.md": ["metricComparison", "legendPosition",
                                                                         "AMONG", "_sys.today", "revId"],
        "datalens-inspect/references/direct-reads.md": ["dl_capabilities", "dl_chart_data", "rawData"],
        "datalens-sql/SKILL.md": ["dl_sql_query_preview", "dl_sql_preview", "dl_sql_run", "allow_production_write"],
        "datalens-sql/references/results.md": ["dl_sql_status", "dl_sql_result", "partial_success", "dl_sql_cancel"],
        "datalens-access-admin/SKILL.md": ["dl_access_preview", "DATALENS_SECRET_DIR", "dl_shared", "dl_admin_license_preview"],
        "datalens-access-admin/references/delivery.md": ["allow_delivery", "RLS", "dl_subscription_preview"],
        "datalens-maintenance/references/boundaries.md": ["DATALENS_ENV_FILE", "DATALENS_OPENAPI_FILE",
                                                         "DATALENS_SERVICE_ACCOUNT_KEY_FILE"],
    }
    for path, expected in checks.items():
        doc = (root / path).read_text()
        assert all(key in doc for key in expected), (path, [key for key in expected if key not in doc])

@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_packaged_dashboard_placement_example_is_an_actual_wire_contract(edition):
    from datalens_dev_mcp.api.schemas import OperationRegistry
    from datalens_dev_mcp.api.sdk_adapter import prepare_dashboard_wire

    example = (CATALOG / "datalens-dashboard/references/composition.md").read_text().split("## Native placement")[1]
    items = json.loads(example.split("```json")[1].split("```")[0])
    draft = {"object_type": "dashboard", "name": "Example", "client_ref": "example",
             "dashboard": {"tabs": [{"title": "Overview", "items": items}]}}
    wire = json.loads(prepare_dashboard_wire(draft, {"workbook_id": "synthetic"}, installation=edition))
    OperationRegistry.load(edition).validate("createDashboard", wire)
    first = wire["entry"]["data"]["tabs"][0]
    assert [row["width"] for row in first["globalItems"][0]["data"]["group"]] == ["37", "30", "27"]
    assert [row["enableHint"] for row in first["items"][0]["data"]["tabs"]] == [True, True]


def test_every_superseded_operator_guide_redirects_to_the_current_tools():
    for page in (ROOT / "docs").rglob("*.md"):
        if "cookbook" in page.parts:
            continue
        text = page.read_text()
        if set(NAMES.findall(text)) - TOOLS:
            assert "Historical reference" in text[:250], page
        elif page.name in {"dashboard_layout_contract.md", "native_titles_hints.md"}:
            assert "title_mode" not in text and "height 3" not in text
