"""The audit header is opt-in, never inherited by other calls or discovered dynamically."""

from datalens_dev_mcp.api.discovery import unavailable
from datalens_dev_mcp.api.errors import InputContractError

# A metadata request chooses a domain identity, never an arbitrary RPC or caller-supplied header.
AUDITED_OBJECTS = {
    "collection": ("getCollection", "collectionId"),
    "workbook": ("getWorkbook", "workbookId"),
    "connection": ("getConnection", "connectionId"),
    "dataset": ("getDataset", "datasetId"),
    "dashboard": ("getDashboard", "dashboardId"),
    "editor_chart": ("getEditorChart", "chartId"),
    "wizard_chart": ("getWizardChart", "chartId"),
    "ql_chart": ("getQLChart", "chartId"),
    "report": ("getReport", "entryId"),
    "html_page": ("getHtmlPage", "entryId"),
    "datalens_skill": ("getSkill", "entryId"),
}
AUDITED_PAGES = {
    "entries": "getEntries",
    "relations": "getEntriesRelations",
    "revisions": "getRevisions",
    "workbook_entries": "getWorkbookEntries",
    "collection_content": "getCollectionContent",
}
AUDIT_METHODS = frozenset([m for m, _ in AUDITED_OBJECTS.values()] + list(AUDITED_PAGES.values()))


def audit_header(registry, method, body):
    if method not in AUDIT_METHODS:
        raise InputContractError("This read cannot use audit mode")
    operation = registry.catalog()["operations"].get(method)
    if (
        not operation
        or not operation["readonly"]
        or not any(
            p.get("in") == "header"
            and p.get("name") == "x-dl-audit-mode"
            and p.get("schema", {}).get("enum") == ["true"]
            for p in operation["parameters"]
        )
    ):
        raise unavailable("not_available_in_installation", "Audit mode is absent from this method's contract", method)
    registry.validate(method, body)
    return {"x-dl-audit-mode": "true"}
