# Editor, Wizard and dashboard authoring

Start in the exact dashboard project. Keep any existing technology and style outside the requested change. Review the [visual standard](../skills/datalens-dashboard/references/decision-quality.md), [JavaScript and SQL guide](../skills/datalens-editor/references/javascript.md) and [analytical checks](../skills/datalens-dataset-wizard/references/dataset-wizard-contracts.md). These ship with the plugin. No external archive or personal profile is required.

## Reuse the installed JavaScript catalog

For new Editor charts, start with the [named templates and data shapes](../skills/datalens-editor/references/templates.md). Call `dl_authoring_defaults()` to discover `editor_templates` and then select the family. Read `recipe_contract.templates` for executable synthetic examples and `template_layouts` for structural choices. Use the template name and real data bindings in `dl_compile_recipe`. The compiler selects the layout without injecting sample data. The same package provides chart rendering, tooltip and raw export. Reuse the private draft reference. Keep narrow edits to an existing chart on their current technology.

## Select the authoring contract

1. Read the target's type, revision, parent, links, filters and affected fields. Inspect `dl_capabilities` by connector, visualization or Editor variant when necessary. A reference can supply structure, never another object's identifiers.
2. For new standard charts prefer Wizard. See [native settings](../skills/datalens-dataset-wizard/references/dataset-wizard-contracts.md#native-visualization-settings) for comparisons, totals, overlap, shapes and legends. Keep an explicit unsupported-feature diagnostic. Use QL on request with source rights and verified SQL, PromQL or MonitoringQL.
3. For Editor read [tab contracts](../skills/datalens-editor/references/editor-authoring.md). Set `presentation.locale` to the project's language. Use Russian when none is specified. New code has two-space indentation, a 100-character target and Russian comments about connections, filters, calculations and rendering. The formatter checks the parse tree. It preserves original text in unchanged tabs, including when other tabs are sent alongside them. Inspect SQL, regex and template literals at runtime.
4. Call `dl_authoring_defaults` for the recipe's current schema. Use `dl_compile_recipe` for a local private artifact and verify its SHA256 and current scope at reuse. Carry the returned `visual_contract` to the corresponding widget. Keep each KPI independent. A family-specific feature needs an actual renderer or SDK consumer. See the [property matrix](authoring-property-consumers.md).

| Recipe | Principal checks |
|---|---|
| `kpi_sparkline` | Use the same measure and cutoff for the aggregate and trend. Check close values, small changes, missing observations, a zero baseline and a single point |
| `time_comparison` | Comparable intervals, progress through the current period and available history |
| `categorical_bar` | Long names, label space, zero baseline, one meaningful legend at most |
| `comparison_matrix` | Actual header levels, versions as strings, stable classifications, distinct missing and error states |
| `cross_tab_totals` | Source-computed non-additive subtotals at the right grain |
| `weekly_totals_table` | Calendar order, boundaries across years, sticky edges and missing weeks |
| `native_detail_table` | GUIDs, useful columns, labels, pagination and export |
| `selector` | Left title, clearing and independent parameter consumers |
| `heatmap` | Full hour domain, real zero, absent observations, units and intensity scale |
| `category_chart` | Ordered steps, measure direction, plan differences, additive waterfall and share denominators |
| `part_to_whole` | Full denominator, distinct keys, external labels and inset legend |
| `distribution` | Equal bins, ordered quantiles, coordinates and size units |
| `sankey` | Directed acyclic flow, visible amounts and no double counting |
| `source_status` | Distinct cutoff, verified load or revision, timestamp and zone per source |
| `editor_table` | Adjacent dimension groups, numeric order, status labels and complete raw rows |
| `selector_group` | Paired range endpoints, dynamic labels and matching consumer parameters |
| `period_series` | First and last dates, nearby lines, gaps, signed stacks, previous-only series, close comparisons and interval tooltips |

These rules apply to both editions. Local compilation does not grant access. When Enterprise has different tab or visualization contracts, verify the installed shape first. Do not drop an option or replace a chart type just to pass validation.

## Composition and verification

Review [widget copy and calendars](../skills/datalens-dashboard/references/decision-quality.md#widget-copy-and-calendars) for titles, hints, date controls and comparisons. Keep a data status panel independent of report filters when it describes an entire load. Check the published link with active parameters. Validate links in Editor-generated HTML against the allowed attributes and test navigation in the rendered view. Use [Wizard local fields](../skills/datalens-dataset-wizard/references/dataset-wizard-contracts.md#chart-local-fields-and-styling) when the calculation belongs only to one native chart.

For offline template work, run the [synthetic Chromium gallery](testing/golden_runtime_gallery.md). It checks the assembled JavaScript, scrolling and hover callbacks.

Use [typed placement and updates](../skills/datalens-dashboard/references/composition.md#native-placement-in-api-v3). Use automatic selector widths to reserve room for Apply and Reset. Use two grid units per row. Assign a width to individual members with `width_percent` and a logical `row` starting at 1. Use a single `chart_group` for alternate views of one question. Preserve manual geometry and update native item and inner tab IDs in place.

Use [insights](../skills/datalens-dashboard/references/composition.md#insight-sources-and-targeted-checks) only for explicitly requested analysis of permitted data. Review `insight_data_use` before saving. Changing a linked chart or its parameters can affect the model inputs. Keep existing access and model policies.

Run `dl_editor_validate` and `dl_object_diff` on the exact proposed change. Nonblocking `warnings` identify a code, path and message. Review missing hints, comments, density and semantics. Syntax, permissions, object identity, version and revision constraints are mandatory. Never change a formula to address style advice.

Save with `dl_object_create` or `dl_object_update`. Read back and compare saved values and dependencies. For an authorized release use `dl_object_publish` with that verified saved revision, then read back published state and query data separately. Use `dl_chart_data` for supported charts and compare actual values and filter behavior. A `dl_screenshot` result helps compare static views. Complete [interactive acceptance](../skills/datalens-dashboard/references/decision-quality.md#evidence-and-interactive-acceptance) independently, scrolling every affected page to the bottom.
