# Chart families and supported implementations

Choose a visual by the analytical task and grain of the data. A chart family, a specific Wizard visualization ID, an Editor variant and a plugin recipe identify different things.

| Family | Examples | Key validation |
|---|---|---|
| Summary | Indicator, KPI with a comparison | One business measure, period, unit and direction |
| Trend | Line, area, grouped time columns | Comparable intervals, time zone, gaps and label density |
| Categories | Horizontal bars, ranked tables | Stable keys, zero baseline and complete names |
| Composition | Stack, normalized bars, pie, treemap | Additivity and denominator across filters |
| Detail | Native table, pivot, matrix | Row identity, distinct totals, pinned cells and last page |
| Distribution | Histogram, quantiles, heatmap | Buckets, observed zeroes, missing intervals and scale |
| Relationship | Scatter, bubble, Sankey | Units, area and direction of flows |
| Location | Native map | Actual geometry, geographic type and filter behavior |
| Intervals | Calendar, Gantt | Inclusive boundaries, conflicts and dependency direction |

Check available native options through `dl_capabilities` and `dl_method_schema`. Some presentations require custom design. Use the [technology policy](../route-policy_en.md), [recipe list](implemented_charts.md) and [decision criteria](../../skills/datalens-dashboard/references/decision-quality.md).

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/datalens/chart_taxonomy.md)
