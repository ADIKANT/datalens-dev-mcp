# Design a report around decisions

Use the relevant checks when creating, migrating or redesigning a report. Leave unrelated objects and manual decisions intact during a scoped fix. [Technology and source selection](../../datalens-inspect/SKILL.md#technology-and-source-selection) still applies.

## Before placing widgets

1. Read the existing tabs, alternate widget views, metadata, field definitions, actions, links and filter relations. Follow a reader from the overview to a specific exception and its detail. Check mobile entry points and saved links when present.
2. For each requested placement record its question, population, grain, measure and unit, base, interaction and destination. Several placements can map to one widget if every action remains accessible. Verify each mapping on the correct tab including hidden variants. Separate decorative items, deliberate consolidations, source gaps and missing behavior. A chart count cannot establish coverage.
3. Assign each tab a purpose. An overview can show the decision and largest changes. An exception view can rank contributors. A detail view can expose records and actions. Combine near-identical tabs only when their audiences, filters and navigation allow it. Recheck inbound links. Reuse styles across reports while choosing the layout from each report's questions.
4. Look for a question the available fields can answer better. Show who could act, what to compare and how to reach the cause. Keep assumptions, unavailable fields and unverified source mappings explicit.

## Interaction cost and filter scope

- Keep two complementary measures visible together when the reader compares them routinely. A contribution column beside the time trend often saves a screen of scrolling. Use one selector for interchangeable measures with the same population, grain and visual task. Preserve original switches that support a required workflow. Avoid adding the same switch to every chart.
- Put a common date at the top and local controls directly above their consumers. Keep table columns with the table. Name the business choice, such as "Показатель для сравнения". A filter group should tell the reader which dimensions it contains. Leave simple selectors without extra help when their meaning and reach are evident.
- Explain what each ambiguous selector changes, its available units and what clear or reset does. For separate period and base controls state which dates apply. Example for a report whose manual dates override only the base, use "Период задает дни продаж. База определяет, с чем их сравнить. При выборе своих дат задайте начало и конец базы. Период продаж останется прежним." Match the text to the implemented precedence and verify it after clearing dates.
- For a metric switch use a stable question and show the active metric next to the value. Keep the unit, precision, sort, favorable direction, axes, denominator and hint consistent across every option. Check the second option and reset. A nearby selector and a fixed title merit inspection. Grid adjacency alone cannot establish a dependency.
- Large catalogs need search, a bounded list and access to selected values outside the first page. Keep other filters usable. Offer a ranked exception view with exact amounts, scope and a way to reach the remaining items. A Top N filter applied to the denominator changes the question.

## What to do with the data

| Reader's question | Useful view and independent check |
| --- | --- |
| Which categories explain the shortfall? | Pair a few disjoint contributions with their amount and the trend. A share of absolute error uses absolute errors in the denominator. Signed bias may cancel. Explain the chosen formula, sign, reference point and unit. Suppress unused legend sides. |
| Where was a product missing? | If the grain permits, rank items by missing days or the share of eligible locations affected. Separate zero availability from missing observations. Break ties deterministically and offer detail by item and location. Compare the same eligible population. |
| What happened during an offer? | Inspect start and end, price, quantity, availability, eligibility and comparable non-offer history. When supported, compare the same products and sites before, during and after. Split by offer type or availability. Check overlapping campaigns and incomplete weeks. Label the observed difference without implying causality. |
| Which rows require action? | Order by a verified exception, show an identifier and name, value, base, signed gap and a relevant link or drill. Use in-cell bars only on columns with meaningful scales. Keep numeric sorting. A mapping from each hierarchy to its own stable keys must survive regrouping, selection, drill and clear. |
| Is a target met? | Show a common target value once if it is constant and the same unit applies. For distinct targets keep the per-row value. A tick crossing the bar makes a small miss visible. Use outcome color only with known favorable direction. A shorter duration may be favorable. A signed balance alone carries no verdict. |

## Reading the chart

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
