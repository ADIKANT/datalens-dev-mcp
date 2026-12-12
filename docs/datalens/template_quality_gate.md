# Acceptance checks for generated charts

### Before saving

Check the draft's ownership, installation, source bindings, field types and supported settings. Confirm filter scope, aggregation and units. For Editor validate syntax and dependencies with `dl_editor_validate`. Keep unchanged tabs byte-identical. For Wizard inspect the generated native sections. Review `dl_object_diff` and distinguish advisory messages from schema, revision, scope or access errors.

### After saving

Verify the exact saved revision and actual data. Compare the same filters on KPI, chart and table. Check missing history, a real zero, negative values and an empty range. For a requested publication verify the exact published revision and extract freshness. A receipt alone cannot establish a correct metric.

### Visual acceptance

Review a provider screenshot when supported and view the target in read mode. Scroll each affected page to the end, including internal widget tabs, sticky table areas and the final column. Test hover, links, selector changes, reset and cross-filtering. Check a wide display, a 14-inch laptop viewport and 420 px in both themes. Record what was actually observed. See [decision quality](../../skills/datalens-dashboard/references/decision-quality.md).

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/datalens/template_quality_gate.md)
