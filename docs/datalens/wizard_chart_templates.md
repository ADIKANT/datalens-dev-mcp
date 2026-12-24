# Configuring a Wizard draft

Use the actual dataset fields, visual type and sections. Check the active edition through `dl_capabilities`. Inspect the exact required types, layer structure and property paths with `dl_method_schema`. Typed options belong on the draft's `wizard` definition.

| Intent | Authoring option | What to check |
|---|---|---|
| Compare an indicator | `metricComparison` | Actual date GUID and dataset, comparison window, measure, direction, label, arrow, colors and behavior without a prior period |
| Style a line or area | `line_settings` | `shapes.settings` with width, cap, join and linear, step or monotone interpolation |
| Distinguish line series | `measure_dashes` | Map the measure GUIDs to line styles, then check the displayed names and the symbols in the legend |
| Fit dates to the axis | `axis_settings` | Compare `continuous` and `discrete` with the shortest and longest filters. Confirm the gaps retain their meaning |
| Position column and bar values | `labels_position` | The SDK omits the key for `auto`. For a v3 patch use the allowed `labels.settings.labelsPosition` values from `dl_capabilities` |
| Mark selected points | `labels.settings` | Choose `labelsDisplayMode` and use `labelsSelectionRules` on supported series |
| Show stack totals | `stack_totals` | `labels.settings.totals` only where the measure is additive and the absolute total matters |
| Overlay plan and actual | `bar_overlap` | `chartSettings.barSettings.overlap`, width and opacity. Make the comparison base visible |
| Place a legend | `legend_position` | `legendPosition` and actual space. Hide redundant entries |
| Apply a gradient | `gradient` | Measure Values in colors, real range and consistent scale across comparisons |

Use the [typed comparison example](../../skills/datalens-dataset-wizard/references/dataset-wizard-contracts.md#native-visualization-settings). Preserve legacy settings outside the edit. Read back the saved chart and check rendered behavior before accepting the effect.

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/datalens/wizard_chart_templates.md)

## Separate overlapping lines

When the target and observed values are close, combine color with stroke patterns. This example uses three measures in a line chart. Replace the example IDs with the verified field GUIDs.

```json
{
  "roles": {"x": ["day"], "y": ["observed", "target", "reference"]},
  "measure_dashes": {"observed": "Solid", "target": "Dash", "reference": "Dot"},
  "series_titles": {"observed": "Actual", "target": "Target", "reference": "Last year"},
  "axis_settings": {"x": {"mode": "discrete", "date_format": "DD.MM", "labels_view": "auto"}}
}
```

Check the calendar before choosing a scale. On a continuous axis the distance between points represents elapsed time. A discrete axis gives each available observation equal space. Use it for a sequence of observations and explain how missing dates affect the view. Use continuous spacing for changes over time when the intervals differ. Check the first and last labels in a narrow view and inspect a full year. Rotating the text can still clip a label.

A discrete date uses the field's `format`. A continuous scale uses `axisLabelDateFormat`. In both cases keep the original date field in the selector, filters and sort. If point labels cut through another line, leave the affected values in the tooltip and give readers a table to inspect the exact amounts.

## Check point labels

Choose a period where two measures have different values. Compare both labels with the corresponding points in `dl_chart_data` and a screenshot. A list of field IDs can display the first value on every line. New charts with multiple measures use `Measure Values` for their shared point labels. A single series keeps its field binding. Different formats stay on their own axes.

To show the latest point and the peak on supported charts, use this fragment in the Wizard definition.

```json
{
  "labels": {
    "settings": {
      "labelsDisplayMode": "selective",
      "labelsSelectionRules": ["last", "max"],
      "overlap": "off"
    }
  }
}
```

Choose one or more distinct rules from `first`, `last`, `min` and `max`. For all points use `labelsDisplayMode` set to `all` and omit the rules. A label that would overlap another may be hidden. Check a short range and a narrow viewport. Keep the precise value in the tooltip.
