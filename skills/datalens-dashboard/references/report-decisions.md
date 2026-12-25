# Design a report around decisions

Use the relevant checks when creating, migrating or redesigning a report. Leave unrelated objects and manual decisions intact during a scoped fix. [Technology and source selection](../../datalens-inspect/SKILL.md#technology-and-source-selection) still applies.

## Before placing widgets

1. Read the existing tabs, alternate widget views, metadata, field definitions, actions, links and filter relations. Follow a reader from the overview to a specific exception and its detail. Check mobile entry points and saved links when present.
2. For each requested placement record its question, population, grain, measure and unit, base, interaction and destination. Several placements can map to one widget if every action remains accessible. Verify each mapping on the correct tab including hidden variants. Separate decorative items, deliberate consolidations, source gaps and missing behavior. A chart count cannot establish coverage.
3. Assign each tab a purpose. An overview can show the decision and largest changes. An exception view can rank contributors. A detail view can expose records and actions. Combine near-identical tabs only when their audiences, filters and navigation allow it. Recheck inbound links. Reuse styles across reports while choosing the layout from each report's questions.
4. Look for a question the available fields can answer better. Show who could act, what to compare and how to reach the cause. Keep assumptions, unavailable fields and unverified source mappings explicit.

### Check each grouping independently

Match every displayed choice to its own source field or expression, filter key and drill target. Include hidden views and secondary breakdowns. Check against an independent example in which the groupings produce different results. A matching grand total can hide a swapped field.

| Brand | Segment | Units |
| --- | --- | ---: |
| A | Retail | 2 |
| A | Wholesale | 5 |
| B | Retail | 11 |

Grouping by brand must give A 7 and B 11. Grouping by segment must give Retail 13 and Wholesale 5. Both totals are 18. Select A, check that Retail now shows 2, then clear the selection and confirm 13 returns. If a source view labeled Brand actually groups by segment, flag the conflict and verify the intended mapping. Preserve the discrepancy when exact reproduction is required and report it separately. Do not infer meaning from a field name alone.

## Choose the first screen

Start with the reader, the decision and the point at which it changes. For a new view, sketch the reading order in words. A short note is enough. Use the [chart choice table](decision-quality.md#choosing-the-presentation) once the comparison is clear.

| Task | First useful view | What can wait |
| --- | --- | --- |
| Monitor a process | Scope, cutoff, actual value and a meaningful reference. Make the largest actionable deviation easy to locate. | Investigation and row detail below the first screen or on a linked tab. |
| Assign work | A ranked exception list with volume, impact and a way to act. Give the list the most room. | Trends that explain unusual cases. Keep an overview only if it changes priority. |
| Diagnose a change | A trend and its contributors for the same slice. Align comparable scales, periods and category order when readers trace the same rows. | Additional hypotheses and alternative representations. |
| Look up or export records | Search, essential filters, stable keys, exact values and a clear scope for the result. | Summary graphics with no role in selection. |

On a left-to-right page, put the first answer near the upper left after its shared controls. Allocate width by the longest task-critical label, comparison or column group. Keep related elements closer together than unrelated ones. Use common edges and headings to separate tasks. Give equal weight to true peers. A bright map or a row of cards can distract from the only exception requiring action.

Read just the headings, then read the same view without relying on color or hover. A reader should be able to locate the exception and tell what the comparison means. Keep factual conclusions tied to the verified slice. A fixed claim such as "North is worst" can become false when the period changes. For an exploratory view, keep a neutral question and let the selection reveal the answer.

On a narrow screen, preserve the decision sequence. Keep each selector beside its consumers when stacking. Check the first and last rows, the middle values under sticky totals, and the destination of a flow. If the question requires comparing two numbers, keep both visible at once. A working scrollbar only proves access. Give the block more width, move secondary columns to detail or use a compact comparison within the agreed scope. Check what is observable without a pointer on a phone or wall display.

## Interaction cost and filter scope

- Keep two complementary measures visible together when the reader compares them routinely. A contribution column beside the time trend often saves a screen of scrolling. Use one selector for interchangeable measures with the same population, grain and visual task. Preserve original switches that support a required workflow. Avoid adding the same switch to every chart.
- Put a common date at the top and local controls directly above their consumers. Keep table columns with the table. Name the business choice, such as "Показатель для сравнения". A filter group should tell the reader which dimensions it contains. Leave simple selectors without extra help when their meaning and reach are evident.
- Explain what each ambiguous selector changes, its available units and what clear or reset does. For separate period and base controls state which dates apply. Example for a report whose manual dates override only the base, use "Период задает дни продаж. База определяет, с чем их сравнить. При выборе своих дат задайте начало и конец базы. Период продаж останется прежним." Match the text to the implemented precedence and verify it after clearing dates.
- For a metric switch use a stable question and show the active metric next to the value. Keep the unit, precision, sort, favorable direction, axes, denominator and hint consistent across every option. Check the second option and reset. A nearby selector and a fixed title merit inspection. Grid adjacency alone cannot establish a dependency.
- Large catalogs need search, a bounded list and access to selected values outside the first page. Keep other filters usable. Offer a ranked exception view with exact amounts, scope and a way to reach the remaining items. A Top N filter applied to the denominator changes the question.

- Order dependent choices from broad to specific. Place frequently used controls in the reading path and keep secondary options discoverable. Show the active restriction when its control is out of view. Test the longest selected value, a parent change that invalidates a child, an empty result, clear and reset. For cross-filtering, make selection and recovery visible.
- Trace each control to one changing value and one value that must stay fixed, where applicable. Check the [delivery example](#two-rankings-and-a-local-selector) before relying on position or a group title to establish scope.

## What to do with the data

| Reader's question | Useful view and independent check |
| --- | --- |
| Which categories explain the shortfall? | Pair a few disjoint contributions with their amount and the trend. A share of absolute error uses absolute errors in the denominator. Signed bias may cancel. Explain the chosen formula, sign, reference point and unit. Suppress unused legend sides. |
| Where was a product missing? | If the grain permits, rank items by missing days or the share of eligible locations affected. Separate zero availability from missing observations. Break ties deterministically and offer detail by item and location. Compare the same eligible population. |
| What happened during an offer? | Inspect start and end, price, quantity, availability, eligibility and comparable non-offer history. When supported, compare the same products and sites before, during and after. Split by offer type or availability. Check overlapping campaigns and incomplete weeks. Label the observed difference without implying causality. |
| Which rows require action? | Order by a verified exception, show an identifier and name, value, base, signed gap and a relevant link or drill. Use in-cell bars only on columns with meaningful scales. Keep numeric sorting. A mapping from each hierarchy to its own stable keys must survive regrouping, selection, drill and clear. |
| Is a target met? | Show a common target value once if it is constant and the same unit applies. For distinct targets keep the per-row value. A tick crossing the bar makes a small miss visible. Use outcome color only with known favorable direction. A shorter duration may be favorable. A signed balance alone carries no verdict. |

## Reading the chart

- When lines overlap, identify the question before changing the chart. For a changing mix, use normalized columns with a complete additive base per period. Show the total and the contribution on hover. For absolute change, keep comparable scales or separate the trends. A flow needs observed links and their amounts. Never infer transfers from consecutive shares or stack independent rates.
- Give a pie legend two aligned columns for category and amount. Place shares outside crowded slices or in the key. On a treemap use a normal-size key for each encoded measure. Keep the list switch apart from hover zones and verify the return to tiles. Leave categorical colors unscaled.

- State the calculation first in a hint. For example, "Доля просроченных заказов равна числу заказов с опозданием, деленному на число доставленных заказов за выбранные дни." Add a short reading instruction or incomplete-data note only where useful. A hint that only describes hover, colors or partial periods leaves the measure unexplained.
- Print resolved inclusive dates for both values. Use the same dates on points, hover, table columns, heatmap headers and raw export. Label a partial week with its actual bounds. Check the Monday crossing New Year, leap day, a custom comparison and reset. A week number needs its ISO year. A KPI benefits from a sparkline when there are comparable observations. Keep true gaps. A single aggregate cannot establish a trend.
- Use the [metric examples](../../datalens-editor/references/metric-examples.md) for units. Reserve signal colors for outcomes. Keep a stable category mapping across adjacent charts, distinct from a target or a positive result. Check both themes. A heat scale needs its measure and unit next to its endpoints. Explain whether the domain is fixed or changes with the filter.
- Keep a donut key adjacent to the ring. A readable treemap tile can carry name, amount, unit and share by itself. Keep an accessible list for small tiles. In a ranking, size the name column to the longest visible label within the available width. In Pareto, place the amount near the bar end and cumulative share in a separate aligned column. Two categories usually need a compact comparison. Wrap long names, keep the last row reachable and test narrow widths with a numeric category suffix.
- On scatter and bubble charts label both axes and units. Explain area and category color, and separate the category from its number in hover. A short series can carry labels on every mark. For dense or four-line charts protect endpoints and informative extremes, stagger nearby labels and keep hover for all points. A click on an interactive legend must isolate and restore the intended series with its comparison. Recheck totals and export after reset.
- Build synthetic examples that make the choices visible. Include ties, zero, missing data, small changes, both sides of a target, a large group and a tiny one. Check deliberate differences by hand. Run [checks by change](decision-quality.md#checks-by-change) on the actual surface and record the limits of each result.

### Check a clipped week

For a Monday calendar, the week starting 5 October 2026 covers 05–11.10.2026. A selection starting on Wednesday clips it to 07–11.10.2026. Use the same cutoff in the KPI, table, tooltip and export. Print the actual base dates beside the comparison. Test the preceding interval, prior year, custom dates, a missing base and reset. Show both years across New Year.

Keep a machine date for ordering. In Wizard use a range label or paired bounds if a single truncated date would imply one day. A short tick works when the axis states the grain and hover gives both bounds. A daily observation keeps its date. Show a lone point with a marker and retain the trend when history returns.

### Check labels at the available width

- Try a short category, a two-line name and one long unbroken word at phone and desktop widths. Wrap first. Make the full name available on hover when clipping remains. Check the last row by scrolling. Keep the scale next to its caption.
- Label a common target once and keep distinct targets separate. Use a neutral color for magnitude or a balance without an agreed favorable direction. Keep both amount and share legible, moving only labels that do not fit.
- With four series, check important crossings as well as endpoints and extremes. Resolve actual collisions at each width. Keep labels that fit when a fourth series appears. Omit a legend that repeats a single labeled value. Isolate one series and then restore all of them.

## Two rankings and a local selector

A service lead assigns review staff to the region with the most late deliveries. A process owner investigates the highest late rate. With one record per delivered order in the same closed period, North has 8 late deliveries out of 100, South 3 of 20 and West 0 of 5. East has no eligible deliveries. North leads on count, South on rate (15%). West has 0%. East has no rate. The overall rate is 11/125 = 8.8%. Weighting regions equally would answer a different question.

Use this synthetic tab inside `dashboard.tabs`. Both rankings are visible. Sort each by its own measure and label that order. If comparison across the same rows matters more, align count and rate in one table. Use real chart IDs and verify the following input contract before adapting the example.

```json
{
  "title": "Сроки доставки",
  "items": [
    {"kind":"selector_group", "item_id":"areas", "at":[0,0,36,2], "members":[
      {"item_id":"area", "param_name":"area", "title":"Регион", "element":"select",
       "multiselect":true, "options":["Север","Юг","Запад","Восток"], "default_value":[]}
    ]},
    {"kind":"chart", "item_id":"count", "chart_id":"count-chart", "at":[0,2,18,9],
     "title":"Доставки с опозданием", "hint":"Число опозданий по регионам за отчетный период."},
    {"kind":"chart", "item_id":"rate", "chart_id":"rate-chart", "at":[18,2,18,9],
     "title":"Доля опозданий", "hint":"Число доставок с опозданием делим на все доставки в регионе за тот же период."},
    {"kind":"selector_group", "item_id":"detail", "at":[0,11,36,2], "members":[
      {"item_id":"scope", "param_name":"detail_scope", "title":"Доставки в списке", "element":"select",
       "options":["С опозданием","Все"], "default_value":"С опозданием"}
    ]},
    {"kind":"chart", "item_id":"list", "chart_id":"list-chart", "at":[0,13,36,10],
     "title":"Список доставок", "hint":"Одна строка на доставку. Фильтр над списком меняет только его строки."}
  ],
  "connections": [{"from":"count","to":"detail"}, {"from":"rate","to":"detail"}]
}
```

All three charts must accept `area`, with an empty selection covering all eligible regions. The list alone interprets `detail_scope`. The two [ignore connections](composition.md#effective-presentation-and-native-selectors) protect the rankings. Confirm the native receiver and group member IDs on readback.

1. Toggle the list from late deliveries to all deliveries. Expect 11 then 125 records across pages. Both rankings must stay fixed.
2. Select South. Expect 3, 15% and 20 records. Reset the local control. Expect 3 records with South still selected.
3. Select West and East in turn. Check zero against an absent denominator. Reset the shared filter and reopen a saved South link. Verify the actual consumers and their effective values.
