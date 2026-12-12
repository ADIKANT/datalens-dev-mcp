# Choosing a chart technology

[Русский](route-policy.md) · [Authoring and acceptance](editor-authoring.md)

Preserve the existing technology, formulas and manual presentation outside the requested edit. Start new standard charts in Wizard. Report any missing native setting for the selected version. Use Editor on explicit request or for a documented native gap. Create QL only by explicit request.

| Question | Suitable presentation |
|---|---|
| Value and comparison | Independent indicator, optional trend |
| Change over time | Line with observed gaps and aligned periods |
| Long category labels | Horizontal bars |
| Additive composition | Signed stacks with separate positive and negative baselines |
| Shares of a whole | Normalized bars or a few parts of one total in a pie |
| Exact values or hierarchy | Table, pivot or linked views |
| Plan and actual | Comparable bars, justified overlap or scatter with an equality line |
| Intervals and load | Calendar, Gantt or heatmap according to the data |

Use `dl_capabilities` and `dl_method_schema` for the selected contract. Confirm field types, sections, units and aggregation. Do not sum independent ratios. See [available recipes](datalens/implemented_charts.md) for common cases.

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/route-policy_en.md)
