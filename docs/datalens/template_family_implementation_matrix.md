# Recipe implementation matrix

| Recipe | Technology | Native object | Registry bindings |
|---|---|---|---|
| `kpi_sparkline` | `advanced_chart` | `advanced-chart_node` | `metric` |
| `time_comparison` | `wizard` | `wizard_chart` | `date`, `metric`, `comparison` |
| `categorical_bar` | `wizard` | `wizard_chart` | `category`, `metric` |
| `comparison_matrix` | `advanced_chart` | `advanced-chart_node` | `rows`, `metric` |
| `cross_tab_totals` | `wizard` | `wizard_chart` | `rows`, `columns`, `measures` |
| `weekly_totals_table` | `advanced_chart` | `advanced-chart_node` | `group`, `date`, `metric` |
| `native_detail_table` | `wizard` | `wizard_chart` | `columns` |
| `selector` | `selector` | `control_node` | `parameter`, `consumers` |
| `heatmap` | `advanced_chart` | `advanced-chart_node` | `rows`, `columns`, `metric` |
| `period_series` | `advanced_chart` | `advanced-chart_node` | `metric`, `date`, `comparison` |

These are the [registry](../../src/datalens_dev_mcp/assets/recipes/registry.json) roles. A concrete request also needs the correct source configuration, field identifiers, data semantics and object metadata. Use the actual family contract and [property consumers](../authoring-property-consumers.md). Check availability in the active deployment before saving.

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/datalens/template_family_implementation_matrix.md)
