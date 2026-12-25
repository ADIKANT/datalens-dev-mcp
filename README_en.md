# datalens-dev-mcp

[Русский](README.md) · **English** · [Documentation](docs/README_en.md)

Use DataLens Dev MCP with Codex to build a dashboard, trace how a measure is calculated or repair an existing report. Share a specification, Excel file or dashboard link and describe what to deliver and where to save it.

The plugin combines a local Python stdio MCP server with skills for DataLens Cloud and Enterprise. It uses the active account's permissions. Install Codex separately. This is an independent project.

## Install in Codex

Open a local project and ask Codex to [install the plugin](docs/installation.md#installation-with-codex) from the [repository](https://github.com/ADIKANT/datalens-dev-mcp). For Cloud, supply an organization ID and identify the authorized `yc` profile. Ask Codex to verify access and preserve other plugin settings. You may need to sign in using the browser. Keep keys and tokens out of chat and Git. For Enterprise, use [your installation settings](docs/access_en.md#enterprise).

## Start here

Install with Python 3.11 or later. Put the executable on the host's PATH and enable the [plugin](.codex-plugin/plugin.json) with its single [stdio registration](.mcp.json).

```bash
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/datalens-dev-mcp --version
```

1. Keep credentials outside the repository. [Cloud](docs/access_en.md#cloud) uses IAM and an organization. [Enterprise](docs/access_en.md#enterprise) uses the installation's API base and either a static token or a service account key.
2. Select one profile with `DATALENS_ENV_FILE`. After switching reconnect only the DataLens MCP. Verify the process with `dl_server_info`, access with `dl_auth_check` and compatibility with `dl_capabilities(refresh=true)`.
3. Start in the exact dashboard subproject. Specify the object and outcome. For example, “Compare the saved and published values of this chart for one week. Keep both revisions unchanged.”

[Installation and rollback](docs/installation.md) · [Configuration](docs/configuration_en.md) · [Tool reference](docs/tools_en.md) · [Example arguments](docs/datalens/api_examples.md)

## Example tasks

| Task | Inputs and checks |
| --- | --- |
| Migrate an Excel report | Supply the file, requirements, workbook and connection. Trace each business question to its tabs, filters, calculations and totals. |
| Review an existing report | Share a link and request a read-only review. Trace one widget through its formula and fields to the source. Prepare a walkthrough of the changes for a demo. |
| Check a share | Define the period and denominator. Compare the result to the ratio of sums with one group selected and again after reset. |
| Create a JavaScript calendar | Specify the workload unit and a visual reference. Check the scale, tooltip and employee filter. |
| Check a chart on resize | Narrow the widget, select a series in the legend, widen it and restore all series. Verify the outer labels and hovers. See `recipe_contract.render_check` in `dl_authoring_defaults(family=...)` for that family. |
| Refine a tab in stages | Add value labels, then a switch for day, week, month, quarter and year. Keep manual sizes. Check linked charts after each change. |
| Repair a report after a source migration | Identify new fields and affected entries. Check filters and manual edits. Publish the verified saved revision if requested. |

Specify what the model may see. Tool results can enter the Codex context. For [request latency](docs/tools_en.md) without returning metric values, use `dl_chart_data(timing_only=true)`. When [moving a report between installations](skills/datalens-maintenance/references/portable-handoff.md), keep the scoped entries, bindings and tested commands in a private directory.

## Dashboard development

Use [one palette across related charts](skills/datalens-dashboard/references/decision-quality.md#shared-color-plan). Resolve `explicit.color_plan` with `dl_authoring_defaults`, pin brand accents and choose a range of tints for each dictionary. Reuse the resolved keys in Wizard and Editor so filtering keeps category colors stable.

[Wizard local fields](skills/datalens-dataset-wizard/references/dataset-wizard-contracts.md#chart-local-fields-and-styling) keep calculations in one chart and preserve the shared dataset. Preview the serialized request with `dl_editor_validate`. For month-to-date and year-to-date comparisons, check the first visible value against the [whole calendar window](skills/datalens-dashboard/references/decision-quality.md#widget-copy-and-calendars).

- Default to Wizard for new standard charts. Choose Editor on request or for a documented native gap. Create QL only on direct request when `createQLChart` is available. Check `updateQLChart` through `dl_capabilities` before editing. Keep the technology and manual edits of existing objects.
- See the [recipe catalog](docs/datalens/template_family_implementation_matrix.md) for families and native objects. Call `dl_authoring_defaults()` for available Editor names in `editor_templates`. Check Wizard support first for new standard charts. `dl_compile_recipe` produces a local draft. Each KPI has its own widget, title and hint. The plugin includes [chart selection guidance](skills/datalens-dashboard/references/decision-quality.md#choosing-the-presentation) and [layout examples](skills/datalens-dashboard/references/report-decisions.md).
- Profile v2 applies shared defaults, user `authoring.json` under the configuration directory, project `.datalens/authoring.json` and explicit options. A reference supplies structure and technology. The [Editor guide](docs/editor-authoring.md) covers JavaScript checks and preserving unmodified tabs.
- Read the relevant revision and inspect the change with `dl_object_diff`. Check the saved readback and real data. For an authorized release publish from that saved revision and verify published data separately, accounting for extract freshness. Inspect interaction in the browser in read-only mode.
- If a write response was lost, reconcile the known operation with `dl_operation_reconcile`. Deletion requires a fresh dependency preview, exact scope and preservation checks.

## Reports and workbook transfer

Use `object_type="report"` and `report_patch` with native group and item IDs. Inspect every structural change with `dl_container_preview`. Recover selected scalar fields from a verified same-profile snapshot using `dl_object_diff` and a revision-guarded save. For native export and import, follow the [transfer guide in Russian](docs/workbook-transfer.md). Switch profiles explicitly between environments and verify the resulting workbook and its dependencies.

## SQL

For [SQL](skills/datalens-sql/SKILL.md), saving a definition and executing statements are separate actions. Review the source, dialect, parameters, permissions and effects before a run. Resume an asynchronous Trino execution by operation ID on the original installation.

## DataLens Platform

The [Platform guide](skills/datalens-platform/SKILL.md) covers environments, storage, REST catalogs, data transfers, Trino, Spark and Airflow. Review dependencies, billing and active workloads before changes. Verify both the background operation and the resource itself.

## Administration

[Review access and effects](skills/datalens-access-admin/SKILL.md) before changing roles, delegation, licensing, embedding or delivery. Check the active installation, affected principals, current state and independently verified result. Billing and sharing require explicit authority.

## API and compatibility

The official `datalens-sdk==3.4.0` and typed Public API adapters share one runtime. The December 24, 2026 catalog covers 220 Cloud v3 and 128 Enterprise v3 contracts. Cloud disables 17 methods for MCP, including 13 Lakehouse Jobs methods. Check the active schema and permissions before dispatch. Use `dl_method_schema(method="getChartData", detail=true)` for the provider schema and `tools/list` for the input schemas of the 94 MCP tools.

Legacy v2 installations use separate contracts. Dashboard and Wizard authoring requires matching read and write generations. Inspect the adapter notes in `dl_method_schema` before editing.

[Coverage](docs/datalens/api_contract_coverage.md) · [Contract updates](docs/contract-updates.md) · [Release checks](docs/testing/stable-releases.md)

For development run `python -m pip install -e '.[test,dev]'` and choose [checks for the affected behavior](docs/testing/behavior-checks.md). Finish with `python -m pytest tests/replacement -q --verify-domain-coverage`.

Code is licensed under [Apache-2.0](LICENSE). See [NOTICE](NOTICE), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [LICENSES](LICENSES) for additional terms.
