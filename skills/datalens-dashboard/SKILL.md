---
name: datalens-dashboard
description: Use when composing, updating, or visually verifying DataLens report slides, dashboard tabs, widgets, selectors, parameters, relations, styles, or layout. Not for standalone HTML Pages, SDK scripts, or metadata-only inspection.
---

# DataLens Dashboard

Decide what should change on screen and which independent value or reference will confirm it. Use [checks by change](references/decision-quality.md#checks-by-change) for affected views. Report expected and observed behavior and any gap. An ordinary dashboard task requires no server test suite.

For layout, migration or visual edits, check every affected view **inside its dashboard slot**, including alternate tabs. Each chart and table needs one readable title unless explicitly hidden. Compare the same widget before and after resizing, a real selection and reset. Check the last mark, tooltip, controls and usable table rows after the title and legend appear. Apply these checks to existing custom charts too.

## Choose the view

For a new ClickHouse tab or rebuild, prepare [Wizard charts and lists](../datalens-dataset-wizard/references/lookup-projection.md#grouping-controls) and [Editor sources](../datalens-editor/references/editor-authoring.md#prepare-chart-queries) with `dl_editor_validate` and `prepare_queries=true`. Map controls to consumers before creation. Compare repeated requests on the same tab and check each group's search, selection and reset independently. When a grouping expands the shared source, [check the cost to lists and other charts](../datalens-dataset-wizard/references/lookup-projection.md#measure-the-cost-for-other-widgets). Measure [the complete tab](../datalens-sql/references/results.md#compare-a-whole-tab) as well as individual calls.

For a new report, redesign or migration, [map the decisions and interactions](references/report-decisions.md) before placing widgets. [Choose the first screen](references/report-decisions.md#choose-the-first-screen) for the reader's task. Keep comparisons visible together. [Check shared and local controls](references/report-decisions.md#two-rankings-and-a-local-selector) against the values each must change or preserve. Use the same guide when reviewing repeated tabs, incomplete hints, overlapping labels or a changing denominator.

Apply the [dashboard defaults](references/decision-quality.md#widget-copy-and-calendars) without asking the user to repeat them. Keep titles stable, show source timestamps separately and use a shared time step for compatible trends. Include comparable periods on overview cards when supported by the data. For new Editor charts use [packaged templates](../datalens-editor/references/templates.md) and pass their placement into dashboard items. Preserve the current technology on edits. Use Wizard for standard new charts unless the request or a documented feature gap calls for Editor.

Apply [tile alignment and table sizing](references/composition.md) when placing navigation, definitions or tables. End hint paragraphs without a final full stop. Preserve abbreviations and punctuation within a paragraph. A changing measure needs a matching visible label and unit.

For a new dashboard or a color change, first allocate one [shared color plan](references/decision-quality.md#shared-color-plan) across the relevant widgets and tabs. Use `dl_authoring_defaults` with `explicit.color_plan`. Keep brand accents, signal colors, measures and separate category dictionaries distinct. Check marks and labels separately in both themes with and without filters. Follow [reading order and compact figures](references/decision-quality.md#reading-order-and-compact-figures).

For new or edited titles, hints, filters and data status, apply [widget copy and calendars](references/decision-quality.md#widget-copy-and-calendars). Check the question each view answers, its denominator, and the next action. Keep the existing project language.

For new elements, use the effective authoring profile: current explicit requirements override project and user choices; references supply structure/technology below the common visual policy. `visible_title` is canonical (`title` remains an input alias). Keep object name, visible title, hint and geometry separate. Preserve current tabs, widgets, relations and manual layout outside the requested change.

## Read and apply the smallest change

For a version-sensitive placement, check the [active contract](../datalens-inspect/references/installation-and-sdk.md#choose-the-active-contract) for `createDashboard` or `updateDashboard` as appropriate. Inspect the existing tab's native layout and selector targets. Verify the serialized settings. For a selector change, [check each group, Apply, Reset and link replay](references/decision-quality.md#apply-reset-and-shared-links). A selected label alone leaves the applied result unverified.

If the dashboard is known, confirm its current identity, parent and affected bindings through addressed reads; a supplied workbook URL does not add a full inventory step. Establish the workbook card and complete inventory when the target or requested group must be discovered, or completeness/absence must be proved. Reuse sufficient current evidence. Route dependencies by actual subtype/renderer; keep unknown types explicit. Project examples and browser tabs supply context, never a replacement target.

For a single metadata field, follow the [narrow change sequence](references/authorized-scope.md#narrow-change-sequence); no graph traversal or Browser tour is needed. For existing tab items, globalItems, grouped control children, layout or connections, use `dl_object_update` with `dashboard_patch` and the fresh `expected_revision`; send only changes addressed by native IDs. Read [composition](references/composition.md) for this shape and only the affected bindings. For new composition, validate the complete draft batch with `dl_editor_validate(drafts=...)`; carry a compiled recipe's `visual_contract` into item `presentation`. Use a meaningful hint when it helps explain the metric; missing hint text does not block placement or require invented prose. Use native `selector_group` for grouped Dataset/parameter controls. Retain raw snapshots for exact imports or documented adapter gaps.

For an explicit insight request or a change to a linked chart, check [insight sources and targeted checks](references/composition.md#insight-sources-and-targeted-checks). Confirm the allowed analysis inputs and keep the existing model policy. Review `insight_data_use` before saving.

## Verify the result

For tab-wide selector merges, segmented controls, images and manual refresh, check [the affected tabs and state](references/composition.md#shared-controls-images-and-refresh) on the intended installation.

Follow [authorized scope and delivery](references/authorized-scope.md) for mutations, continuation and completion across projects. For a visual or semantic choice, load the relevant part of [visualization decisions](references/decision-quality.md). For visible changes, check the affected rendered state with Browser read-only after API and applicable data checks; a correct readback alone does not prove correct layout. An API error or review-size rejection does not authorize switching dashboard edits to Browser, shell or an opaque payload. If the request is too large, use the supported compact delta through the same reviewed tool route. If that route is unavailable or fails, report the exact contract or access limitation; keep Browser read-only unless the user explicitly requests UI editing.

Route field/native chart changes to `datalens-dataset-wizard`, JavaScript runtime changes to `datalens-editor`, discovery to `datalens-inspect`, and backup/cleanup or standalone Page work to `datalens-maintenance`.

For unknown effects follow [repeat-effect recovery](references/authorized-scope.md#unknown-outcomes-and-repeat-effects): only proven non-application or separate informed repeat authorization permits another attempt. Failed reconciliation, absent inventory and a new operation_id do not make a retry safe.

When a chart is reused across views, [keep parameters local to each widget tab](references/composition.md#parameters-in-a-group-of-charts). Check the default, explicit periods, no rows and reset. Time selectors separately.

For a new composition or requested rebuild, [place the compiled charts](references/composition.md#place-compiled-charts-on-a-new-dashboard) with their returned placement and check the effective grid, dependent lists and links. Preserve the original layout for exact copies.

For new dashboards keep the [dashboard title hidden](references/composition.md#dashboard-composition-contract). Use widget titles and methodology hints, left-aligned labels and two grid units per selector row. Reserve a further row for titles above the fields. Check [selector widths and receivers](references/composition.md#effective-presentation-and-native-selectors) including the buttons and full date range. Use independent KPIs. Combine alternatives in a `chart_group` only if they answer one question. Give a time trend and a ranking separate widgets. Put the legend directly beside the mode controls. Explain derived fields on header hover. Check the [native placement example](references/composition.md#native-placement-in-api-v3). Verify every affected tab and inner view, scrolling each page to the bottom. Use [interactive acceptance](references/decision-quality.md#evidence-and-interactive-acceptance) for wide, laptop and 420 px layouts in both themes.
