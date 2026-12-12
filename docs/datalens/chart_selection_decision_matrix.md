# Choosing a chart for the question

Use the [family matrix](chart_taxonomy.md) to identify the data shape. Preserve existing technology. For new work apply the [technology policy](../route-policy_en.md), then check actual native support.

- If users need a single number, choose an indicator with a stated period. Add a sparkline only when a trend is useful.
- If users compare categories, keep one shared scale and long names readable. Use grouped bars for comparisons and additive stacks for components of a whole.
- If the denominator changes with filters, define the scope before choosing a share chart. Avoid a repeated 100% total above normalized stacks.
- For precise comparisons use a table. For multiple hierarchy levels compute non-additive totals on the source data. Verify the desired drill or expansion behavior.
- Keep both numeric axes on scatter charts. Explain the point's identity, units, area and color. Do not present correlation as proof of causation.
- Only combine scales with a clear analytical rationale and visible correspondence between series and axes.

Check units, small values, negative values, missing observations, dense labels and theme contrast. See [implementation options](template_family_implementation_matrix.md).

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/datalens/chart_selection_decision_matrix.md)
