# Available chart recipes

The plugin exposes ten recipes through `dl_compile_recipe`. Choose by the analytical question and use the [technology policy](../route-policy_en.md). Preserve the technology of any existing object.

| Recipe | Review before accepting |
|---|---|
| `kpi_sparkline` | One independent KPI, valid comparison base, direction, gaps and unit |
| `time_comparison` | Aligned intervals and comparable history |
| `categorical_bar` | Label space, orientation, baseline and scale |
| `comparison_matrix` | Versions as identifiers, independent statuses, missing values |
| `cross_tab_totals` | Grain and separately computed non-additive totals |
| `weekly_totals_table` | Chronological weeks, long labels, fixed columns and last row |
| `native_detail_table` | Numeric types, column hints, links, page bounds and export |
| `selector` | Field type, parameter mapping, clearing and scope |
| `heatmap` | Complete scale, observed zero and absent cells |
| `period_series` | Gaps, comparison history, signed stacks, density and legends |

Review the result with [property consumers](../authoring-property-consumers.md) and [visual acceptance](../editor-authoring.md#composition-and-verification). A chart that the provider supports may also be built using its native schema outside the recipe set.

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/datalens/implemented_charts.md)
