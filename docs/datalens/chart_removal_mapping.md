# Replacing an older chart template

Old example filenames and template codes do not identify an active generator. Before editing, read the actual chart, dataset bindings, parameters, methods, layout and dependencies. A request to fix a label or calculation does not authorize replacing the chart.

| Existing appearance | Starting point for a separately requested redesign |
|---|---|
| Several KPI cards in one chart | Separate KPI objects with one comparable measure each |
| Several views of the same analysis | A native `chart_group` with independent titles, hints and parameters |
| A custom category chart | Wizard when it supports the requested orientation and labels |
| A specialized matrix or interval view | Verify native capabilities. Document the gap before designing a custom solution |

Check the [active recipes](implemented_charts.md) and [chart selection](chart_selection_decision_matrix.md). Preserve the old object until a replacement is explicitly authorized, verified and safe to remove. A new chart cannot prove that all old dependencies were migrated.

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/datalens/chart_removal_mapping.md)
