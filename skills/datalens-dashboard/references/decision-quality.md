# Visualization decisions

Read the relevant section for a new visual or semantic change. A rename or spacing fix does not require a new data inventory, external Canvas, or approval. Infer audience, question/action, metric, slice and comparison from available context. Preserve an explicit accepted reference and manual composition.

## Question, metric and comparison

For a multi-tab change use the [report decision examples](report-decisions.md). Show [actual periods](report-decisions.md#check-a-clipped-week) on marks and beside comparison values. Check [short lists, long labels, four simultaneous lines and a common target](report-decisions.md#check-labels-at-the-available-width) for both directions of improvement. Test a local selector in every offered metric, including reset.

Use a table for exact lookup; a time series for trends; ranked bar/dot for category magnitude; part-to-whole only for a valid whole; bins/quantiles for distributions; scatter for association without a causal claim. Use the [project-first technology and source order](../../datalens-inspect/SKILL.md#technology-and-source-selection). Bullet/target bars, small multiples and distribution views are options when needed, not a mandate to implement new families.

Distinguish measures, identifiers and categories: versions and vehicle identifiers are not numeric measures. Establish definition, unit, grain, aggregation, comparison base and missingness from requirements, metadata and actual data. Do not sum percentages/distinct counts or average averages. Source-computed non-additive totals remain authoritative. Never invent a target, threshold, owner or benchmark.

Scope data to the active visual consumers: a value-only period KPI needs its aggregate, a sparkline adds its series, and comparison adds the compared window. A hidden freshness timestamp must not run a broad query in every chart. Reuse renderer code without making every metric consume one broad query. Inspect both the outer Dataset request and inner SQL cost; preserve source revisions, filters and rights when comparing timings. Custom sources stay explicit; unclear SQL dependencies do not block a title/hint edit.

Use family profiles for accepted presentation choices. `period_series` supports independent `axes_gridlines.x_labels/y_labels`, `labels.percent_precision`, `labels.small_percent` and `labels.stack_totals`; see [Editor presentation](../../datalens-editor/references/editor-authoring.md#portable-period-series-presentation). Preserve scatter coordinate axes/units and explicit reference lines. Integer percentages or `<1%` do not round Apdex/RPS/latency, change numeric sorting or renormalize selected team shares. Keep category aliases/order in project overrides. Single-series zero remains visible; multi-tooltip suppression is an explicit policy. Test normal/narrow geometry and keep manual sizes, neighboring tabs, title/hint ownership and existing Reset choices intact.

When a measure appears in both KPI and table, reconcile a source-level total for the same date field, period, filters, grain, units, aggregation and NULL policy before presenting it. Formatting cannot reconcile different totals. For budget/cost analysis, align spent, limit, remaining and elapsed-period share to one as-of date; take the limit from the task. Entity breakdowns may overlap, and a current membership lookup does not prove historical membership. Compute unit cost and error rate as ratios of compatible aggregate numerators/denominators. Supply appropriate `metric.precision` for small unit costs so a nonzero cost does not display as zero. Keep unknown/no-data distinct from zero and use only the requested analytical scope.

When the requested metric depends on upstream changes, use the [current source readiness](../../datalens-dataset-wizard/references/dataset-wizard-contracts.md#current-source-readiness) checks for the actual connection. Separate independent presentation work from dependent metrics. A release status is not data evidence, and a partial result is not completion of the entire request.

KPI arithmetic sign and favorable direction differ: lower latency can be better. Preserve declared `higher_is_better`, `lower_is_better`, or `neutral`; unknown direction is neutral. Recipe presentation uses `kpi.direction`, `kpi.delta_kind` (`relative`, `absolute`, `percentage_points`), and `kpi.value_scale` (`null`, `fraction`, `percent`). The same keys on `metric` seed values; selected profiles/references and explicit presentation overrides take precedence. Select the delta kind and scale: 80% to 84% (or 0.8 to 0.84) is +4 percentage points or +5% relative. The supported relative calculation uses `(current - previous) / abs(previous)`; a zero base is undefined, never Infinity. Missing values remain missing, and formatting preserves raw point precision. Body and tooltip agree on units, dates and precision. Compare incomplete periods on a comparable basis or explain the difference. Intentional cumulative-lag windows may overlap.

## Affected metric check

Before changing a formula, source or grouping, keep a few working notes for the affected metric: source and connection; what one row represents; key; period and filters; numerator and denominator; NULL versus real zero; units. Reconcile KPI and detail on that same slice. These are scoped notes, not a required manifest or MCP schema. A label or hint edit does not require a fresh source analysis.

Use these generic counterexamples when choosing and checking the implementation:

- Three claims can have five issues: count the requested entity at its own grain.
- One contract can have two billing order IDs: a contract number cannot deduplicate orders. Read existing `payments_json` and the project's agreed status rule before proposing ETL. A completed payment and full settlement are different facts; amount-versus-price alone does not establish the agreed status.
- A current applied-state snapshot cannot reconstruct history. A command source covers commanded assets, not necessarily the entire fleet; state the coverage before changing a population denominator.
- An entity in two groups contributes once to their union. Unequal group weights require compatible aggregate numerators/denominators, not an average of averages; group distinct counts are not additive. A selected group does not redefine an agreed global denominator.

Exercise synthetic edge rows through the actual changed compiler, Sources/Prepare or renderer, with independently stated expected results. Business status rules remain in the project, not universal plugin logic.

## Time and scales

Calendar distances represent elapsed time or explicitly aligned periods. In recipe bindings, `date.mode` is `auto`, `calendar`, `temporal`, or `ordinal`, with optional `granularity` of `day`, `week`, or `month`. Known grids use UTC boundaries and month starts; grid filling does not recompute KPI totals. Irregular ISO dates are spaced proportionally; explicit ordinal comparisons remain aligned. When granularity is known, prepare a complete calendar with null for missing periods. Missing is not zero; do not connect missing observations or interpolate without a specified method. Arbitrary categories remain ordinal.

Bars and filled areas encode magnitude from a visible baseline; preserve signed values. Positive and negative stacks need separate accumulation. Lines may have a nonzero minimum when the range is clear. Compare panels on comparable scales; label units and series-to-axis mapping for dual axes and never tune scales to imply correlation. Simple panels can help, but accepted dual-axis compositions need no unsolicited redesign. Verify supported signed geometry in the consumed renderer before publication.

## Text, color and page role

Object name, visible title, hint, annotation and tooltip have separate owners. Show the title once. Use stable descriptive/question titles for filterable dashboards; a static explanatory conclusion must be supported by data. Shared period/filter context belongs in the page header; expose local exceptions. Hints explain calculation and limits, tooltips explain the hovered element, units, dates, comparison and missing status. Essential meaning and values must remain available without hover.

Use categorical color for versions/status, sequential/diverging color for scales, and goal-dependent evaluation for KPI. Preserve current/previous/target meanings, legends, text labels and accepted palettes. An overview answers a few key questions; a management/detail page can be long or tabbed with shared filters. Do not squeeze a wide management table into one screen or add unrelated blocks.

## Applicable project examples and accepted families

The existing 62 use-case IDs remain the capability catalogue; this reference neither replaces nor reduces them. These 12 generic project examples retain applicability without shipping private project names, IDs, data or layouts:

1. Order intake: responsive KPI badge, widget-owned hint by default, previous-value block and filled sparkline; weekly grouped table with ISO weeks, numeric alignment, fixed widths, pinned groups/totals, bottom total and manual height.
2. Vehicle utilization: comparable fleet/time slices and explicit utilization definitions.
3. Fleet service: management detail, stable vehicle identifiers and source freshness.
4. Pipeline checks: execution status, missing/error distinction and drilldown.
5. Platform change reporting: change/version context and comparable reporting periods.
6. ETL orchestration: dependency-aware execution overview and detail.
7. Notifications: delivery/failure measures with explicit denominators.
8. Launch readiness: milestone/status context without invented targets.
9. Telematics: time coverage, irregular observations and gaps.
10. Vehicle inventory: identifiers, exact counts and relevant inventory grain.
11. Version compatibility: parent-aware multilevel headers; hardware/software/bootloader distinctions; pinned header/key column; manual, not-applicable and missing states; scrolling. Never collapse version strings into current/previous/delta or good/bad.
12. Service period comparison: preserve accepted current/comparison series, hover, markers, labels, gridlines and legend while retaining honest signed scales.

Select the corresponding real project reference when available; these examples are not runtime dependencies or replacement compositions. Verify query/results, dates/units, renderer/widget property consumption and filter behavior separately from API saved/published identity. Configuration presence and test counts do not prove the visual result.


## Event metrics and partial evidence

Distinguish current state, activity at a historical date, first-event accumulation,
and events within the selected period. Current-state projections cannot reconstruct
missing event history. For period users, count distinct user keys across the whole
period; daily distinct counts are not additive. Record repeated-event handling,
business timezone and current versus historical cohort. The latest accepted metric
definition supersedes an earlier period-independent total.

Before a source switch, retain a short upstream handoff: environment/engine/table/ref,
actual consumer, grain/keys/joins, business date/timezone, cohort, covered window,
control counts/checksums and readiness. A merged change alone does not prove delivery.
Distinguish valid empty slices, missing/stale data, query failure and denied access.
A source emptied during a failed load is not a business zero. Empty UI rendering and
offline fixture checks do not prove the metric on live rows. Prepare independent SQL,
formulas and scoped diffs while source readiness remains unresolved.

Preserve current KPI style when changing a formula, and all agreed detail columns,
controls and retained sections when moving a table. Keep car price, order amount,
prepayment, paid amount and credit financing distinct; missing full price stays
unknown. Use the latest accepted paid-preorder status, not superseded logic.

## Choosing the presentation

Preserve existing technology and manual geometry. For new work, use Wizard by default. Move to Editor for an explicit request or a named native gap. Use QL only on direct request. Apply the same policy across editions. In order of increasing precedence use the chart's supported features, the structure and technology of a reference, common defaults, the user's settings, established project settings and the current request. Never create a project override merely to apply shared defaults.

| Question | Usual first choice | Check |
|---|---|---|
| What is the current value? | One independent KPI per object | Add a previous period or sparkline only when relevant |
| When did values change? | Line with discrete observations | Preserve calendar distances and gaps |
| How do categories compare? | Horizontal bars for long names, clustered columns for several measures | Same zero baseline and comparable units |
| How is a total composed? | Absolute stack or normalized 100% stack | Only add disjoint additive contributions. Hide redundant 100% totals |
| How large are a few parts? | Pie or donut for a genuine whole | Use bars or a pivot to compare proportions across groups |
| Are we near a target? | Plan and actual columns or a target band | Use overlap only for comparable quantities, distinguish the foreground |
| What is the exact breakdown? | Table, pivot or linked views | Use a `chart_group` for alternative presentations under the same filters |
| How often do values fall in a range? | Histogram for numeric intervals, bars for named categories | State the population and boundary rule. Count a value on an edge once. Compare groups with the same bins and units. |
| Do typical values or tails differ? | Aligned distributions or box plots | Explain median, spread, whiskers and sample size. A mean alone can conceal a long tail. |
| Do two variables move together? | Scatter. Add bubble area only for a meaningful third quantity. | One point per comparable entity. Label both units and identify outliers. Association alone cannot establish cause. |
| Where do two dimensions interact? | Heatmap for repeated rows and columns | Label the scale and separate zero from missing data. Keep comparable scales across panels. |
| Does location change the decision? | Native map for spatial patterns, ordered bars for a regional ranking | Use verified geometry. Compare rates with the correct population when region size matters. |
| How do cases move between stages? | Funnel for an ordered cohort, Sankey for measured links, waterfall for signed contributions | Reconcile the base, entrants and exits. Stage totals alone cannot identify individual routes. |

For the [first screen](report-decisions.md#choose-the-first-screen), compare alternatives on the same question and slice. If precise differences or near ties drive the decision, prefer positions on a common scale or aligned values over area or angle. For small multiples, synchronize scales and category order unless independent scales are necessary and clearly marked. For a hierarchy, use a treemap only when area is meaningful and small members remain accessible.

Write down the question and expected first view for every widget. A title that names a dimension must show its members on first load. Keep local modes for the same question, such as daily values and a running total. Give a time series, a regional ranking and a customer ranking separate titles and space. Avoid a switch inside a tab that changes the dimension again. Repeat a chart on a new page only when it serves a distinct decision or keeps necessary context. Retain existing placements during a narrow edit. A launch cohort needs a visible definition, selected dates and a clear comparison base.

Distinguish the calendar quarter containing the selected day from a rolling three-month window. State the cutoff, scope of the plan and calculation of any projection. Test the first day of a quarter, a mid-quarter cutoff and the year boundary. Later months can have a plan. Leave future actuals and absent plans empty. Use labels and tooltips to distinguish missing evidence from a real zero.

Use one detailed table for related periods of the same breakdown. Keep the primary comparison visible at first glance. Place secondary columns within reach by horizontal scrolling. Check fully readable headers and values between pinned labels and totals, especially at intermediate positions. Put major outcomes on their own charts. Explain the dates, units, formula and zero-base rule on header hover. Check that sorting still works. Introduce column presets only for named, distinct tasks.

Arrange a tab in reading order. Give common selectors, the data horizon, independent KPIs, trends and diagnostic detail their own space. Place a local filter next to its consumers. Remove redundant wrappers, legends and captions. Put detail or a large table on a separate view when it competes with the main question. Keep a single vocabulary across tabs and slide groups. Match chart object names to the established workbook pattern, for example `[События] – Динамика запросов`. A concise visible title omits internal aliases, technical prefixes and navigation instructions.

### Shared color plan

Before choosing colors for a new dashboard, inspect the approved brand and existing bindings. Make one map for the whole requested view, including alternate widget tabs. Reserve the corporate accents for a few important quantities and navigation. Keep good, bad and neutral outcomes separate from identities. Decide which direction is favorable from the metric and its target. A positive expense variance may be adverse. Show the signed value or a label as well as the status color.

Call `dl_authoring_defaults` with `explicit.color_plan` or use version 2 project `defaults.color_plan`. Use real field GUIDs for native measures and dimensions. Resolve the complete, authorized category domain before filtering. Supply a hex value to pin an assignment or JSON null to allocate one. Reuse the returned `values.color_plan` for every related chart. When new keys arrive, keep the resolved map and request colors only for the additions. Preserve manually selected swatches.

```json
{
  "color_plan": {
    "brand": ["#164982", "#8A6931"],
    "style": "pastel",
    "measures": {"actual": null, "target": "#C560A3"},
    "dimensions": {
      "region": {"East": null, "West": null},
      "category": {"Basic": null, "Plus": null}
    },
    "seeds": {"region": "#16888C", "category": "#6368B1"},
    "signals": {"positive": "#19956E", "negative": "#D15F6F", "neutral": "#778599"}
  }
}
```

- Choose a tint family for each dictionary. Reuse a value's color across sorts, slices, dates and technologies. A shared label in two dictionaries does not imply a shared identity. Check neighboring widgets together. A reason code, a sales channel and a product should not each start with the same sequence of colors. A measure such as returns has one independent color.
- Pick `pastel` for broad filled areas, `muted` for dense backgrounds, `balanced` for ordinary comparisons or `vivid` for a small focal set. For automatic assignments, `brand` and `seeds` guide the hue. The plugin adjusts lightness for both reference surfaces. Pin a hex code to keep an exact color. For pale fills add a visible boundary or direct labels. For many series, emphasize the selected few, mute context, offer a legend toggle or split the view. A single ranked metric seldom needs a color per bar. Use a monotone scale for magnitude and a diverging scale only around a meaningful center.
- In Wizard, bind `roles.colors` to one category field for `dimension_colors`. For series by measure leave this role empty and supply all measure GUIDs in the shared map. Check the resulting `mountedColors`, title aliases and actual rendered marks. Native gradients, chart-specific colors and explicit legend placement take precedence.
- In `period_series` set `presentation.color_plan.series_dimension` to the key for a category series. Names must match the source values. For measure series pass the measure GUID as `item.guid` or use a matching name. Explicit `item.color` wins. In custom JavaScript project just the chart's required assignments into the draft. Look up by stable key before sorting, never by row position. Resolve favorable direction and use the signals map for custom deviations. Preserve exact metric and threshold logic.
- Inspect light and dark themes, unfiltered and single-value selections, small displays and adjacent widgets. Act on `color_role_collision`, `color_domain_dense` and `color_contrast_review` as advice. Verify distinction without color alone using text, line style, shape or ordering. Keep explicit assignments. Offer a tested alternative if the color is hard to read.

#### Check the color against what touches it

- For a new indicator prefer the theme's text color or allocate a color for its **large** value. The plugin checks opaque marks against white and `#343535`. At the actual size compare strokes, points, bars, labels and legend keys against their own backgrounds. Recheck a custom dashboard background, selection, dimmed series, overlays and tooltips separately.
- Use [3:1 for essential graphical distinctions](https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html) and [4.5:1 for normal text or 3:1 for large text](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html) before rounding. Large means at least 24 CSS px regular or 18⅔ px bold. A single solid swatch cannot reach 4.5:1 on both reference surfaces. Use theme text for small labels. Recalculate after blending opacity or placing text over a fill.
- Check actual versus target at a crossing. Use a dash or direct name as well as hue. For pies, stacked areas and maps inspect adjacent regions, small slices, outlines and the legend. For heatmaps distinguish zero, missing and the midpoint. For tables inspect signs, totals, status, the shortest and longest bars and selected rows. [Keep meaning available without color](https://www.w3.org/WAI/WCAG22/Understanding/use-of-color.html).

A color plan supplies separate KPI signals for favorable, adverse and neutral changes. Set the metric direction first. Review both identical colors and near-duplicates across roles. Keep pinned values until an edit is explicitly in scope.

### Reading order and compact figures

Keep the dashboard purpose and one working description link beside the load panel. Use the dashboard's own annotation. Where supported, open the exact entry with `?_opened_info=1` and verify the result. The native-ID `dashboard_patch` can include `description` alongside `tabs`. Put detail about sources and exceptions in that description or a relevant hint. Keep technology badges, repeated navigation links and generic instruction strips out of the chart body.

Place mode controls, individual legend keys and the unit in a single wrapping row, in that order. At normal width the first key sits immediately to the right of the controls. At narrow widths wrap only the keys that no longer fit. Check each mode and the longest names. Keep the heat scale, its unit and direction together. Fit the share in its segment if the text is legible, with an outside fallback for narrow segments. In a profit bridge place the percentage and its denominator immediately above the profit figure. State the cause and the denominator in a share title. Use the same precision for values that need to be compared. Apply the rounding rules below. Use compact Russian axis units such as "тыс" and "млн". Preserve small nonzero values, raw precision and exact values on hover.

### Widget copy and calendars

Use these defaults for new dashboards in Cloud and Enterprise. Respect a specific user instruction, an approved reporting calendar and existing manual edits.

- On a period overview with sufficient daily history, include the relevant MTD and YTD cards and the last complete week and month. Give each its own baseline, both observed ranges, unit and signed change. Use day, WTD and QTD when those are the reporting windows. Keep the previous closed month distinct from the same days of the previous month. A year-over-year baseline needs its own history. For a missing baseline show that comparison is unavailable. For a zero denominator show the amounts and leave the relative change undefined.
- Use [named Editor templates](../../datalens-editor/references/templates.md) with data bindings whenever the chosen technology is Editor. Share one palette and parameter names across tabs. Keep 12 px legend text and horizontal insets around marks and keys. Mark funnel steps with their order and denominator. Explain the metric, unit, range and direction of a heat scale. Group repeated parent labels in detail tables and preserve raw rows for export.

- Match precision to the unit and decision. Use whole counts, two decimals for unit prices when relevant and usually one decimal for rates and changes. Preserve the sign and a meaningful difference near zero or a target. For monetary series already expressed in millions, use whole millions from 100 in absolute value on cards and marks. Use one decimal for smaller figures and more when required to distinguish close values. Keep the source precision in the tooltip and export. For these units `labels.compact_millions` defaults to true in the supported templates. Bind the real currency unit and required tooltip precision. The setting changes no scale. An explicit precision request takes priority.
- Use a stable title for freshness. Show the reporting cutoff separately from the last verified load time, time zone and source name. Use actual load metadata per contributing table when available. Mark a file version or model revision as such. Avoid manually maintained dates in headings. State when load time is unavailable.
- Share a granularity selector across compatible time series on a page. Retain fixed windows for business calculations. Use the approved calendar for week names, otherwise use ISO week number and ISO week-year with the dates actually covered. Test the December/January boundary, a partial week and a date filter restricted to one day.
- A shortfall must read as a negative actual-minus-target difference. Include the unit, sign and favorable direction in the tooltip, using the same colors as the card. Describe the reference for percentages. For repeated parent categories use native grouping of adjacent equal cells where supported and preserve separate export rows.

- Review `widget_copy_separator` on changed widget text and composed Editor labels. Check the rendered result in the original language and preserve exact names, units and source values.
- Use the same reading rules in Cloud and Enterprise, in Wizard and Editor. For the same metric and slice, match the unit, precision, comparison dates, favorable direction and missing-value text across views. Check the raw totals before rounding. Keep a period average distinct from an end-of-period value. Respect an explicit choice of technology and only use features available in the active installation.
- Distinguish the reporting cutoff, latest date in the source and last successful load. If the source includes dates beyond the cutoff, identify them in the status hint. A maximum business date alone cannot establish that sales through that day are final.
- Check generated text in the saved view as well as the draft. Switch the period or selector and hover a mark. Titles and hints must still identify the metric, unit and comparison period without repeating the axes. Omit the middle dot (U+00B7) in authored labels, navigation, status and tooltips, including text produced by templates or HTML entities. Use separate lines or natural phrasing. Keep source values, exact names and identifiers intact.
- Show counts of individual objects as integers. For scaled amounts and percentages use only the precision needed to distinguish meaningful differences. Verify a typical value, a small nonzero value and a missing observation across the KPI, chart, table and tooltip where present. Do not round inputs to the calculation.
- Read the final text in place, including titles, number formats, filter names, tooltips, legends, empty states and method notes. In Russian use е without dots, plain double quotes and sentence case. Remove filler, rhetorical questions, canned openings, vague praise, semicolons and long dashes. Preserve exact source identifiers, code, named entities, quoted material and approved wording. Spell out the reporting period where it changes the meaning. "Штат на конец месяца" identifies a snapshot. "Принято за месяц" counts events.
- State what a mark represents, how to compare positions and which point needs attention. For example, "Каждая точка обозначает филиал. Справа выручка выше. Точки внизу справа стоит проверить первыми. У этих филиалов высокая выручка при низкой марже." Skip details already visible on axes. A hint that repeats the title needs a calculation or a decision rule. Read the text against a sample with an ordinary value and one with an outlier. Verify that it tells the reader what to compare in both cases. Explain weights and denominators separately. For shares of outlets and shares of sales, show the total sales volume, both components in the same units and the uncovered share of sales. Reconcile each pair to its own total.
- Use a native date-range selector on the verified calendar field when the task calls for a continuous period. Test both endpoints, a single day, a month boundary and clearing. Monthly snapshots need an explicit inclusion rule. Keep date GUIDs and interval tokens consistent across Wizard and Editor. Links can send global parameters even when selector connections are disabled. Test the linked view as well as local selection.
- MTD and YTD start on the first day of the month and the year respectively. Calculate through the last eligible date, including earlier rows hidden by the left edge of the visible range. Keep category filters in the calculation. Test a mid-month start, Jan 1, a partial last period, an absent or zero baseline and a prior-year match. Require history back to the start of the window or a verified comparable series. Label missing coverage and avoid claims of full-period growth. Never sum snapshots or cumulative values across days.
- Align the refresh panel with the source it describes. Show the last verified load with time zone, the observed range and a confirmed schedule or the manual refresh process. A calendar of daily observations counts distinct dates. Do not infer a schedule from event frequency or invent an orchestration service. An independent calendar requires evidence that it matches the same load, date coverage and grain. Check filtered and unfiltered links.
- Where the task asks for parallel Wizard and JavaScript views, keep the chart technologies separate, including status panels. Native dashboard controls can drive both. Reconcile the two views to the same source slice. Test legend isolation, reset, tooltip edges and table navigation at the actual widget width. Report API screenshot review separately from browser interactions.

### Titles, filter controls and time

- Hide the dashboard title by default. Each analytical widget owns one title and a methodology hint. Carry `bindings.hint` through `visual_contract.hint` to the native widget tab. Point tooltips carry data for a selected interval. Describe the population, denominator, exclusions, start and end events or freshness only as applicable. For example, "Доля запросов с ошибкой среди всех запросов за выбранный период". Use the existing UI language, default Russian. In short Russian hints use the unaccented Cyrillic letter е, omit a terminal period and use real line breaks for independent conditions. Missing methodology warrants a warning, never an invented formula.
- Place the common period first as a single interval. Group native controls with left labels, immediate apply, no Apply or Reset buttons by default. If requested, keep Reset on the right. Use [automatic selector widths](composition.md#effective-presentation-and-native-selectors) with room for the actual buttons and two grid units per occupied row. Weight long names and selected values. Reserve independent width for the freshness indicator. Use a dropdown for reference values. Empty multiselect normally means all permitted values. Clear only the affected filter. Treat initial, cleared and reset states separately. Avoid forcing a synthetic “All” row. Show a switch for two genuine states. Preserve the boolean/string wire convention and verify both outcomes.
- For a filter, trace the exact parameter, source and target aliases, impact and ignore edges, Sources query and displayed values. Verify dependent options can be changed after the initial selection. Apply to the intended tabs only. Use related fields of matching types. Test selection, more than one value, clearing, switching tabs and reopening. For chart-to-chart filtering, enable actions on the source only. Check every intended receiver and an unrelated widget. Reject cycles. Supply `filter_targets` on a chart or individual group view to limit receivers by widget ID in a new tab.
- Align the first and last day to the business time zone, including months, leap days and year boundaries. The opt-in automatic grain uses days through 14 days, weeks from 15 to 60 and months from 61. Use quarter or year explicitly. Choose a real source aggregation at each grain. A short initial view never limits history. Keep actuals within observed bounds. Align previous intervals by comparable progress. Explain previous, to-date or rolling semantics once for the group, for example D-1, W-1 or MTD-1, with both date ranges on hover. Remove inactive comparison labels and columns. An absent prior observation or zero base cannot justify a percentage change.
- Use a verified load timestamp in a compact independent element to the right of filters, with hours and minutes for frequent loads. For manual sources explain the confirmed date. Separate last event, extract and load time. With independent sources show individual freshness or a defensible common horizon. Do not add a query when this element is disabled.

### Labels, scales, numbers and themes

- On migration preserve the original question, grouping, order and relationships. Unless exact styling is requested, apply the target dashboard's style to the same layout. Start with clear value labels and no redundant grid. Use the established detail table, group repeated labels and preserve the factual rows. Verify filters, links and export independently.
- Align the outer edges of a selector block with its neighboring KPI row. Keep comparable values on one baseline at the same visible type size. Check the widest amount, missing value, date range, comparison and alternative views together. Adjust space, units or line breaks before shrinking one number. Inspect a clean link as well as a saved filter state. A dense saved interval can survive a change to the opening interval.
- Choose precision separately for axes, marks and hover. Start with integer counts and at most one decimal for scaled thousands and rates. Preserve required price precision. Compare after formatting. If a difference matters, use full counts where possible or the fewest extra digits needed. Preserve exact source values. Test both signs, a long period and a narrow widget. For paired bars try separate aligned rows of values before dropping any labels.
- Use a dashed line with one value in its key or at its end for a complete constant target. Check again after filtering. A gap or variation stays visible. When a goal and a plan round to the same mark, retain each name, full value and interaction. Share the short number only when its meaning is clear. Verify direction against the unrounded threshold.

- When a line crosses a label, move the text above or below the mark. Check neighboring lines, text width, bar fill and both themes. Fit the entire ordinary plot at the intended size. Move lower-priority labels into hover when necessary. If all values must remain visible, allocate more room or split the view. Reserve deliberate scrolling for detail. Name both ends of a color scale, specify the unit and explain what is aggregated.

- For a comparison card, reserve room to the right of the main number for the signed change. Put the comparison period and its value below in smaller type. Use a percentage only for a relative change. Label an absolute difference in its own units and a change in share in percentage points when requested. At the actual card size check that a long number leaves room for the trend. If the badge wraps, keep the chart legible.
- On a combined chart, check a line close to both edges of a bar and crossing a bar. Test label contrast against the bar fill and the page in both themes. Avoid the series strokes and other labels. Keep exact values on hover even when a crowded label has to go.
- Match KPI baseline, padding, number weight and sparkline stroke across a row. In short cards verify that the first and last available points align with the value area's edges. Respect real missing observations. Check the stroke at both edges. A fixed limit can omit a sparkline. Keep the comparison close, show the prior series muted and give a single observation a visible point. Remove duplicate callouts, frames and shadows. Long numbers must fit without internal scrolling.
- Prefer labels when legible. Preserve ends, extremes and meaningful points. Recompute bounding boxes on resize. Higher values sit above lower ones at a shared timestamp. Check crossings, equal points, multiple series and both signs of a stack. Move crowded values to hover. Use linear interpolation for ordinary trends and steps for state changes. Only smooth when analytically justified. Keep zero for bars. A line can use a narrower honest range. Preserve meaningful quantitative axes, especially scatter, percent and explicitly justified dual scales. Avoid duplicate rounded ticks, unnecessary gridlines and redundant axis titles. Use the same scale for comparable panels.
- Test a narrow selection on both sides of each target. Read the number and its color together. If two different results look equal, increase precision near the boundary. For small weights and amounts, check the value in the source unit as well. An 8 kg return must remain visible when a page reports tonnes.
- Sort and aggregate raw numbers. Present counts with spaces, large money amounts as `125 430 ₽`, durations as `4,6 ч`, percentages as `28%`, small positive shares as `<1%`, relative growth as `+12%` and share changes as `+4 п. п.`. Treat a fraction and an already-scaled percent separately. Carry signs and significant digits for tiny values, costs, ratings and latency. Keep leading zeros and version punctuation in identifiers. Preserve the agreed blank or dash for a missing observation.
- Bind a stable color to each category key and metric across filters. Use green, gray and red only for established favorable, neutral and adverse meanings. A background track stays lighter than every value. Scale ratings against the verified domain. A gradient encodes measured intensity with an explained range. Recheck theme variables and contrast in both themes. Suppress a legend when it merely repeats a single series or category axis. Preserve meaningful order and unknown states, include previous-only series and compute any legend total across the whole period.
- Use a theme-aware tooltip with the true day or interval and units. Retain a single series' zeros. For multiple series suppress missing and zero-only rows, retaining meaningful prior values. Never drop a small value because of rounding. Keep prior, current and delta in a predictable order. Check the edges and omit internal keys.

### Evidence and interactive acceptance

Start with a specific outcome. For each requested change, identify the affected view, a known input and what its reader should see. Derive the expected result from the source or the agreed design before looking at the chart. Reuse a check across comments only when it covers all of them. Keep checks proportional to the change. A description edit needs a readback. A changed metric also needs data. A visible change needs a rendered view.

1. **Read the saved result.** Match the revision and changed fields. Check `dl_chart_data` when available against an independent aggregate at the same grain, period, units, filters and access level. Compare raw values before rounding, column order, repeated names, nulls, totals and the extract horizon. Distinguish zero, an empty interval, failure, access restrictions, truncation and stale data.
2. **Check the requested branch.** Publish only a verified saved revision when authorized. Repeat the checks on the published version. For a supplied state hash verify its entry through `dl_entry_state_get`. Call `dl_entry_state_create` only when saving a state is requested. Obtain `dl_screenshot` where available. Keep images private.
3. **Exercise the view.** After the API and data checks, open the exact view in read-only Browser. Use the same state, dimensions and units. Visit every affected tab and inner view, scroll each page to the bottom and check both edges of each table. Check sticky headers, last row and column, links, hints and export when required. Compare the viewport with the document, the widget with the dashboard grid, and the plot with the usable widget body. On a narrow screen the desktop grid can extend beyond the window while the SVG still fits its parent. Scroll the page and check the last mark again. If an overlay intercepts it, identify the topmost element. A full-page image can conceal the difference. Review wide, 14-inch laptop and 420 px widths in light and dark themes. Restore the initial selection.
4. **Report what happened.** Give the observed result for each requested behavior and call out blocked checks. Distinguish local examples, saved and published readbacks, Dataset queries, chart responses, screenshots and actual interaction. Never infer a working hover from a static image or a successful chart request from a Dataset preview. Include any untested viewport or theme. A test count alone cannot establish acceptance.

### Checks by change

Use the relevant rows. For a change across a dashboard include every analogous view in the requested scope. Leave unrelated widgets and manual edits intact.

| Change | What to verify |
| --- | --- |
| Shared selectors | Use a slice with different totals. [Check group readiness, Apply, Reset and links](#apply-reset-and-shared-links). Change the time step, switch tabs and compare every affected view. Restore the original selection. |
| Independent units | Change the chart unit alone, then the table unit alone and both together. Check that each receiver changes exactly once. Verify its axis, scale, tooltip and export, then reset each control separately. |
| Dimensions and choices | Compare keys and two named groups, even when totals agree. Derive choices from the intended facts and comparison window. Separate an invalid option, a valid empty slice and a genuine zero. Recheck whether the denominator follows this filter. |
| Periods and source dates | Distinguish a completed calendar week from a rolling seven days. Recalculate the current and prior windows, including a partial period and the ISO year boundary when relevant. Compare cutoff and verified update time for each source. A missing time must stay unknown. |
| Amounts, deltas and colors | Try a shortfall with positive growth, then the reverse. The sign is arithmetic. Color follows the metric direction. Check a zero denominator and a missing baseline. Verify the visible unit, tooltip precision and raw export separately. |
| Layout | At laptop width (including 1280 px), open the longest selector and date range. Check controls, card alignment, corner surfaces, one visible heading per chart and table, and the first row of consumers. Count complete rows below pinned headers. If a comparison cannot be read together, allow more height and recheck the next row. |
| Labels and legends | Narrow the same widget through a wrapping point. Inspect the closest bar and line. Hover the first and last mark. Select a series where supported, widen, then restore from its label. Check both keys and values, long names, funnel counts, denominator and heatmap scale. [Check custom Editor events](../../datalens-editor/references/javascript.md#layout-checks-for-custom-editor-charts) separately from shared selectors. |
| Detail table | Check a group boundary, the actual last page and last key against the row count. Verify that Next and Last reach different pages on a long table. Switch the data block, filter and reset. Check that the offset is valid and all rows render after the title and query finish. Verify exported keys and multiplicities after grouping. |
| Speed | Keep data, filters and concurrency comparable. Separate a first load from warm repeats and local work from network, source, server-side JavaScript and visible completion. Identify a missing request as unmeasured. Follow [timeout and data checks](../../datalens-inspect/references/direct-reads.md#chart-query-evidence) before a bounded retry. |

### Apply, Reset and shared links

Record the dashboard, revision, tab, initial filters and current link privately. Pick an input with independently known results for every affected widget. Include a control or widget outside the group. The [two-area example](composition.md#apply-and-reset-in-a-selector-group) illustrates the checks.

1. **Check each group.** Record when the widgets finish, when the choices load and when the action you need becomes usable in each group. One ready group can coexist with a disabled Reset in another. Check Reset with a changed selection. It may be absent or disabled at the default. Never force a click. Wait for observable changes within the check budget. A fixed pause cannot establish readiness. Report controls still unavailable at the limit.
2. **Try a quick selection.** With `buttonApply`, choose the value and click Apply once as soon as the action is available. Capture the displayed choice as pending. An updated dependent selector alone cannot confirm the change. Compare with an ordinary selection from the same starting state. For immediate groups, skip Apply.
3. **Check the applied result.** Wait for every affected widget, including slower tables and other affected tabs. Compare the values and effective filters with the expected slice and verify that unrelated controls stayed put. Record partial refreshes or errors. If the evidence cannot distinguish the two states, leave application unverified.
4. **Check the link independently.** The card can finish updating while the address bar still shows the previous state. Capture the current link when the state changes or the check budget expires. Open it in a fresh view without inherited filters. Match the dashboard, revision and access level. Check tab, URL overrides, choices and all affected results. An earlier link can legitimately restore the earlier selection. Even a new URL can still open old values. For an existing state hash, check the dashboard and hash with `dl_entry_state_get`. Never create a state to test an existing link. If replay is unavailable, report it separately.
5. **Handle a mismatch.** Recheck the active view and link by observation only. Distinguish delayed completion from a choice still pending or an applied change with a stale link. Keep the first result. A timeout or unchanged URL alone cannot prove that the action had no effect. Do not retry Apply automatically, repeat a write or attribute the mismatch to MCP without evidence. Test a separate user action only after confirming no effect or obtaining explicit repeat authorization. Compare all widgets and reopen the current link again.
6. **Check reset.** Once the action is usable, reset the group. If the selector clears while the card and link retain the old slice, check whether the group stages changes. Use Apply once for a pending reset, then verify the configured defaults, dependent choices, widgets and reopened link. Restore the original selection if it differed from the defaults.
