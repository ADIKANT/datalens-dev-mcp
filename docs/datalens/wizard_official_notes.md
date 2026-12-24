# Interpreting the native visualization contract

The active OpenAPI and the actual object determine the native structure. Compare the selected installation's `getWizardChart`, `createWizardChart` and `updateWizardChart` contracts. Detail can differ between API versions, editions, SDK models and installations. Check the actual `deprecated` and `experimental` flags for the method or setting.

For a native map verify geometry and geographic field types, color encoding and valid bounds. Confirm that the installation supports the requested layer. Use its native map options and preserve dashboard filtering.

For a dashboard widget, keep the title and methodology hint on the chart tab. Avoid duplicated titles, units and control labels inside the chart. Verify chart filtering against the target dataset and report any unsupported setting explicitly.

[Native settings](wizard_chart_templates.md) · [Official sources](../sources_en.md) · [Technical coverage](api_contract_coverage.md)

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/datalens/wizard_official_notes.md)
