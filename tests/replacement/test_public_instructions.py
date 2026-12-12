"""Keep live operator instructions and distributable skills in step with the actual MCP surface."""

import json
import re
from pathlib import Path

import pytest

from datalens_dev_mcp.api.sdk_adapter import SDK_VERSION
from datalens_dev_mcp.server import list_tools

ROOT = Path(__file__).resolve().parents[2]
TOOLS = {tool["name"] for tool in list_tools()}
BASIC = {
    "datalens-inspect",
    "datalens-dashboard",
    "datalens-editor",
    "datalens-dataset-wizard",
    "datalens-maintenance",
    "datalens-access-admin",
    "datalens-sql",
    "datalens-platform",
}
CATALOG = ROOT / "skills"
NAMES = re.compile(r"\bdl_[a-z][a-z0-9_]+\b")
LINK = re.compile(r"\]\((?!https?://|mailto:|#)([^ )#]+)(?:#[^ )]+)?\)")


@pytest.mark.parametrize("name", ["tools.md", "tools_en.md"])
def test_tool_reference_mentions_every_public_tool(name):
    doc = (ROOT / "docs" / name).read_text()
    assert set(NAMES.findall(doc)) == TOOLS


def test_current_documentation_contains_only_real_tool_names():
    for filename in [
        "README.md",
        "README_en.md",
        "docs/installation.md",
        "docs/configuration.md",
        "docs/configuration_en.md",
        "docs/datalens/api_contract_coverage.md",
        "docs/access.md",
        "docs/access_en.md",
        "docs/editor-authoring.md",
        "docs/contract-updates.md",
        "docs/administration.md",
        "docs/sql.md",
    ]:
        doc = (ROOT / filename).read_text()
        assert not set(NAMES.findall(doc)) - TOOLS, filename
    for filename in ["README.md", "README_en.md", "docs/installation.md"]:
        assert SDK_VERSION in (ROOT / filename).read_text()


def test_bundled_skill_references_resolve_without_repository():
    root = ROOT / json.loads((ROOT / ".codex-plugin/plugin.json").read_bytes())["skills"]
    assert BASIC == {p.parent.name for p in root.glob("*/SKILL.md")}
    for path in root.rglob("*.md"):
        content = path.read_text()
        assert not set(NAMES.findall(content)) - TOOLS, path
        for rel in LINK.findall(content):
            target = (path.parent / rel).resolve()
            assert root in target.parents and target.is_file(), (path, rel)
    checks = {
        "datalens-dashboard/references/decision-quality.md": [
            "420",
            "14",
            "94%",
            "dl_chart_data",
            "dl_screenshot",
            "dl_entry_state_get",
            "chart_group",
        ],
        "datalens-editor/references/javascript.md": ["Editor.getId", "Editor.setRawData", "activities", "params.js"],
        "datalens-dataset-wizard/references/dataset-wizard-contracts.md": [
            "metricComparison",
            "legendPosition",
            "AMONG",
            "_sys.today",
            "revId",
        ],
        "datalens-inspect/references/direct-reads.md": ["dl_capabilities", "dl_chart_data", "rawData"],
        "datalens-sql/SKILL.md": ["dl_sql_query_preview", "dl_sql_preview", "dl_sql_run", "allow_production_write"],
        "datalens-sql/references/results.md": ["dl_sql_status", "dl_sql_result", "partial_success", "dl_sql_cancel"],
        "datalens-access-admin/SKILL.md": [
            "dl_access_preview",
            "DATALENS_SECRET_DIR",
            "dl_shared",
            "dl_admin_license_preview",
        ],
        "datalens-access-admin/references/delivery.md": ["allow_delivery", "RLS", "dl_subscription_preview"],
        "datalens-platform/SKILL.md": [
            "dl_cluster_preview",
            "dl_storage_link",
            "dl_platform_operation",
            "dl_data_transfer_apply",
        ],
        "datalens-maintenance/references/boundaries.md": [
            "DATALENS_ENV_FILE",
            "DATALENS_OPENAPI_FILE",
            "DATALENS_SERVICE_ACCOUNT_KEY_FILE",
        ],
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
    draft = {
        "object_type": "dashboard",
        "name": "Example",
        "client_ref": "example",
        "dashboard": {"tabs": [{"title": "Overview", "items": items}]},
    }
    wire = json.loads(prepare_dashboard_wire(draft, {"workbook_id": "synthetic"}, installation=edition))
    OperationRegistry.load(edition).validate("createDashboard", wire)
    first = wire["entry"]["data"]["tabs"][0]
    assert [row["width"] for row in first["globalItems"][0]["data"]["group"]] == ["37", "30", "27"]
    assert [row["enableHint"] for row in first["items"][0]["data"]["tabs"]] == [True, True]


def _operator_pages():
    return [
        ROOT / "THIRD_PARTY_NOTICES.md",
        ROOT / "README.md",
        ROOT / "README_en.md",
        *sorted((ROOT / "docs").rglob("*.md")),
        *sorted((ROOT / "skills").rglob("*.md")),
    ]


def _anchors(source):
    titles = re.findall(r"^#+[ \t]+(.+)", source, re.MULTILINE)
    return {
        re.sub(r"[^\w -]", "", re.sub(r"\[(.*?)\]\(.*?\)", r"\1", title)).lower().replace(" ", "-") for title in titles
    }


def test_documentation_links_and_mcp_tools_are_current():
    links = re.compile(r"\]\((?!https?://|mailto:)([^ )#]*)(?:#([^ )]+))?\)")
    properties = {tool["name"]: set(tool["inputSchema"].get("properties", {})) for tool in list_tools()}
    stale, broken, arguments = {}, [], []
    pages = {p.resolve(): p.read_text(encoding="utf-8") for p in _operator_pages()}
    for path, source in pages.items():
        file = str(path.relative_to(ROOT))
        if retired := sorted(set(NAMES.findall(source)) - TOOLS):
            stale[file] = retired
        for target, anchor in links.findall(source):
            destination = (path.parent / target).resolve() if target else path
            if not destination.exists() or ROOT not in destination.parents:
                broken.append((file, target))
            elif anchor and destination in pages and anchor not in _anchors(pages[destination]):
                broken.append((file, target, anchor))
        for tool, options in re.findall(r"\b(dl_\w+)\(([^()\n]*)\)", source):
            for key in re.findall(r"\b([a-z_]+)\s*=(?!=)", options):
                if key not in properties.get(tool, set()):
                    arguments.append((file, tool, key))
    assert not arguments, arguments
    assert not broken, broken
    assert not stale, stale


def test_guides_do_not_point_at_retired_artifacts_or_command_lines():
    missing = []
    references = re.compile(
        r"\x60((?:config|templates|examples|assets|registry|schemas|fixtures|artifacts)/[\w\-/.]+\.(?:json|md|js|ya?ml))\x60"
    )
    for page in _operator_pages():
        source = page.read_text()
        for name in references.findall(source):
            if not (ROOT / name).is_file():
                missing.append((page.name, name))
    assert not missing, missing
    for page in ("codex_setup.md", "codex_setup_en.md", "mcp/local_stdio_contract.md"):
        doc = (ROOT / "docs" / page).read_text()
        assert "--project-root" not in doc and "tools/list" in doc
    for page in ("dashboard_layout_contract.md", "native_titles_hints.md"):
        doc = (ROOT / "docs" / "datalens" / page).read_text()
        assert "title_mode" not in doc and "height 3" not in doc


def test_published_read_examples_validate_against_the_tool_list():
    from jsonschema import Draft202012Validator

    public = {tool["name"]: tool for tool in list_tools()}
    guide = (ROOT / "docs" / "datalens" / "api_examples.md").read_text()
    examples = re.findall(r"^### \x60(dl_\w+)\x60\n+\x60{3}json\n(.+?)\n\x60{3}", guide, re.MULTILINE | re.DOTALL)
    assert {name for name, _ in examples} == {
        "dl_capabilities",
        "dl_method_schema",
        "dl_object_get",
        "dl_dataset_preview",
        "dl_chart_data",
    }
    for name, snippet in examples:
        assert public[name]["annotations"]["readOnlyHint"]
        Draft202012Validator(public[name]["inputSchema"]).validate(json.loads(snippet))


def test_recipe_matrix_matches_the_installed_registry():
    from datalens_dev_mcp.authoring.recipes import list_recipes

    guide = (ROOT / "docs" / "datalens" / "template_family_implementation_matrix.md").read_text()
    rows = [re.findall(r"\x60([^\x60]+)\x60", line) for line in guide.splitlines() if line.startswith("| \x60")]
    actual = {
        k: [value["technology"], value["object_type"], *value["required_bindings"]]
        for k, value in list_recipes().items()
    }
    assert len(rows) == len(actual)
    assert {key: values for key, *values in rows} == actual


def test_installation_guidance_is_available_to_affected_skills():
    reference = CATALOG / "datalens-maintenance/references/edition-checks.md"
    for name, path in [
        ("datalens-maintenance", "SKILL.md"),
        ("datalens-inspect", "references/direct-reads.md"),
        ("datalens-dataset-wizard", "references/dataset-wizard-contracts.md"),
        ("datalens-platform", "references/resources.md"),
        ("datalens-access-admin", "references/delivery.md"),
    ]:
        guide = CATALOG / name / path
        assert reference in {(guide.parent / rel).resolve() for rel in LINK.findall(guide.read_text())}, guide
    notes = reference.read_text()
    for item in (
        "FreeTDS 1.5",
        "_sys.today",
        "AMONG",
        "Gravity UI Charts",
        "XLSX",
        "1C",
        "AppMetrica",
        "Usage Analytics",
        "internal models",
        "ephemeral",
        "workbook trash",
    ):
        assert item in notes
    assert "datalens.ru/on-premises/docs/ru/changelog.html" in notes
    assert not set(NAMES.findall(notes)) - TOOLS


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_bundled_insight_uses_the_example_view_and_native_id(edition):
    from datalens_dev_mcp.api.schemas import OperationRegistry
    from datalens_dev_mcp.api.sdk_adapter import prepare_dashboard_wire

    guide = (CATALOG / "datalens-dashboard/references/composition.md").read_text()
    example = guide.split("## Native placement")[1].split("## Reports")[0]
    items, insight = [json.loads(part.split("```")[0]) for part in example.split("```json")[1:]]
    draft = {
        "object_type": "dashboard",
        "name": "Example",
        "client_ref": "example",
        "dashboard": {"tabs": [{"title": "Overview", "items": [*items, insight]}]},
    }
    body = json.loads(prepare_dashboard_wire(draft, {"workbook_id": "synthetic"}, installation=edition))
    OperationRegistry.load(edition).validate("createDashboard", body)
    widgets = {item["id"]: item for item in body["entry"]["data"]["tabs"][0]["items"]}
    trend = widgets["views"]["data"]["tabs"][0]
    assert trend["chartId"] == "trend"
    assert widgets["trend-summary"]["data"]["widgetTabIds"] == [trend["id"]]
