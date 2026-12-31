# System parameters and manual category values

## Use the viewer context

DataLens computes [system parameters](https://yandex.cloud/ru/docs/datalens/dataset/system-parameters) when the query runs. Use a formula reference such as `[_sys.today]` or a source placeholder such as `{{_sys.user_language}}` with Dataset source templating enabled. These names need no user parameter definitions. Keep separately declared controls and their constraints intact.

| Built-in value | What to verify |
| --- | --- |
| `_sys.user_language` | Interface language and fallback text |
| `_sys.user_timezone` | The viewer's browser time zone, including date boundaries |
| `_sys.today` | Local calendar date for that viewer |
| `_sys.user_id` | Authenticated identity in Cloud. Keep identity values out of diagnostics |
| `_sys.last_cache_invalidation` | Invalidation timestamp used for this Cloud request, expressed in UTC |

The first three are documented for Enterprise 26.10. For the last two, `system_parameter_unverified` calls for a provider check on the exact deployment. Do not infer support from the API version. Test an authorized data slice and the affected viewer role without overriding system values. A server user identity is distinct from a dashboard selection. Preserve existing access policies.

Never pass a `_sys.` override through chart parameters, selectors, URL state, dashboard defaults, preview or screenshots. For a validation error ending in `SYSTEM_PARAMETER_NOT_SETTABLE` remove the attempted override. For `UNKNOWN_SYSTEM_PARAMETER_TYPE` check spelling and edition support. Do not substitute an ordinary parameter or hardcode a date.

## Keep categories stable across filters

For a dimension with values currently hidden by filters, define [additional colors and shapes](https://yandex.cloud/ru/docs/datalens/concepts/chart/settings#additional-colors) only on supported roles. For example, with the same year dimension bound to Colors and Shapes, use this fragment inside a Wizard line specification.

```json
{
  "dimension_colors": {"2025": "#A06ADA", "2026": "#2385E7"},
  "dimension_shapes": {"2025": {"dash": "Solid"}, "2026": {"dash": "Dash", "line_width": 3}},
  "additional_values": {"colors": ["2026"], "shapes": ["2026"]}
}
```

Keep actual category values in order. Each additional value needs a defined style and may appear once per list. This setting introduces no new rows. Keep measure palettes separate. Check `colors.settings.paletteManualValues` and `shapes.settings.manualValues` independently. Enterprise 26.10 can support manual colors without the latter shapes field. Do not silently drop a requested style. Read the saved settings, filter the value out, bring it back and reset. Verify legend, color identity, line width and shape on both themes.

## Highlight one line

Check `dl_capabilities(visualization="line")` for `shapes.settings.lineSettings.*.markers`. With two or more measures on Y or Y2, key `measure_markers` by the GUIDs that need their own style. In this example the target has diamonds and the observed line inherits the common setting.

```json
{
  "roles": {"x": ["date-guid"], "y": ["revenue-guid"], "y2": ["orders-guid"]},
  "series_titles": {"revenue-guid": "Observed", "orders-guid": "Target"},
  "line_settings": {"markers": {"shape": "none"}, "interpolation": "step"},
  "measure_markers": {"orders-guid": {"shape": "diamond", "radius": 5, "borderWidth": 1, "fillColor": "line"}}
}
```

Replace synthetic fields with verified measures and give each a distinct displayed name. Use a shared axis for comparable units. Choose Y2 only when a separate scale is appropriate. The saved keys follow the displayed names. Check each marker against the axis, legend and tooltip after a rename. For a split by dimension use `dimension_shapes` instead, for example `{"2026":{"line_width":3,"markers":{"shape":"circle"}}}`. Check the shape after selecting and resetting a category.

## Choose how a link opens

In Cloud, [URL](https://yandex.cloud/ru/docs/datalens/function-ref/URL) accepts an optional third argument. Use `URL([Address], [Label], NEW_TAB)` for a new tab or `THIS_TAB` for the current tab. The string forms are `'_blank'` and `'_self'`. With no target, `AUTO_TAB` or `'_auto'`, same-host and relative links stay in the current tab, external links open a new one, and an embedded dashboard or chart opens a new one in either case.

An invalid literal fails formula validation. When the third argument is a field or expression, an invalid result hides the link on that row. Check a valid and a missing value in the real viewing context. On Enterprise verify the installed version before adding the argument. Keep an existing two-argument formula when the destination behavior already meets the request.

## Preserve the calculation

For Enterprise horizontal bars check gradient thresholds on a single X measure where supported. Compare a real zero, a row with null and an absent row before changing null rendering. For a trend line choose an appropriate regression or smoothing method for the question. Record any smoothing window and compare the raw series at the same grain. Smoothing can hide a recent change and cannot establish causality or a forecast.
