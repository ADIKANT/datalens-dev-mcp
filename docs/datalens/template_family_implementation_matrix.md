# Recipe implementation matrix

For new Editor charts select a [named template](../../skills/datalens-editor/references/templates.md). Inspect `dl_authoring_defaults().editor_templates` for the current catalog. The table below lists the underlying family inputs after selecting the layout. For example, `bindings.template="funnel"` supplies the `view` field of `category_chart`. Sample source bindings stay separate from the layout.

| Recipe | Technology | Native object | Registry bindings |
|---|---|---|---|
| `interactive_table` | `advanced_chart` | `advanced-chart_node` | `object_name` |
| `diverging_bars` | `advanced_chart` | `advanced-chart_node` | `object_name` |
| `geo_bubbles` | `advanced_chart` | `advanced-chart_node` | `object_name` |
| `tab_navigation` | `advanced_chart` | `advanced-chart_node` | `object_name`, `origin`, `parameter_name`, `prepared_data` |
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
| `category_chart` | `advanced_chart` | `advanced-chart_node` | `view`, `metric` |
| `part_to_whole` | `advanced_chart` | `advanced-chart_node` | `view`, `metric` |
| `distribution` | `advanced_chart` | `advanced-chart_node` | `view`, `metric` |
| `sankey` | `advanced_chart` | `advanced-chart_node` | `metric` |
| `source_status` | `advanced_chart` | `advanced-chart_node` | `object_name` |
| `editor_table` | `table` | `table_node` | `object_name`, `columns` |
| `selector_group` | `selector` | `control_node` | `object_name`, `controls`, `consumers` |

These are the [registry](../../src/datalens_dev_mcp/assets/recipes/registry.json) roles. A concrete request also needs the correct source configuration, field identifiers, data semantics and object metadata. Use the actual family contract and [property consumers](../authoring-property-consumers.md). Check availability in the active deployment before saving.

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/datalens/template_family_implementation_matrix.md)
