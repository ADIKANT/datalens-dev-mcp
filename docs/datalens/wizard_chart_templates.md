# Configuring a Wizard draft

Use the actual dataset fields, visual type and sections. Check the active edition through `dl_capabilities`. Inspect the exact required types, layer structure and property paths with `dl_method_schema`. Typed options belong on the draft's `wizard` definition.

| Intent | Authoring option | What to check |
|---|---|---|
| Compare an indicator | `metricComparison` | Actual date GUID and dataset, comparison window, measure, direction, label, arrow, colors and behavior without a prior period |
| Style a line or area | `line_settings` | `shapes.settings` with width, cap, join and linear, step or monotone interpolation |
| Position column and bar values | `labels_position` | The SDK omits the key for `auto`. For a v3 patch use the allowed `labels.settings.labelsPosition` values from `dl_capabilities` |
| Mark selected points | `labels.settings` | Choose `labelsDisplayMode` and use `labelsSelectionRules` on supported series |
| Show stack totals | `stack_totals` | `labels.settings.totals` only where the measure is additive and the absolute total matters |
| Overlay plan and actual | `bar_overlap` | `chartSettings.barSettings.overlap`, width and opacity. Make the comparison base visible |
| Place a legend | `legend_position` | `legendPosition` and actual space. Hide redundant entries |
| Apply a gradient | `gradient` | Measure Values in colors, real range and consistent scale across comparisons |

Use the [typed comparison example](../../skills/datalens-dataset-wizard/references/dataset-wizard-contracts.md#native-visualization-settings). Preserve legacy settings outside the edit. Read back the saved chart and check rendered behavior before accepting the effect.

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/datalens/wizard_chart_templates.md)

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
