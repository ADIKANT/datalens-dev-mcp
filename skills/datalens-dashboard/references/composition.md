# Dashboard composition contract

Count visible titles in each active widget tab, including tables and alternate charts. A saved name alone can be invisible. On `widget_title_hidden_review`, look for a visible heading in the content first. Keep the widget title hidden for a verified body heading or a standalone key. Restore the native title for an otherwise unnamed analytical view within scope. Recheck the resulting body height and neighboring cards.

For navigation tiles, center the whole link inside a consistent target. Remove heading margins that push the label down. Group related destinations under clear headings. Test every link, focus and wrapped title. Keep definitions and adjacent KPIs on the same top and bottom edges. Check auto-height after rendering and reflow all affected neighbors together.

Compare the center of the rendered label with the center of its clickable area on both axes. Verify the destination tab and the return path. Keep native text links when they work. Test native Markdown formatting before depending on inline HTML, which a viewer may print literally. For an agreed custom index, use a responsive grid with wrapping links and follow the [Editor link and paging checks](../../datalens-editor/references/javascript.md#links-and-paging). Keep the index independent of data queries and preserve other tabs and filters.

For a new table use the compiled `placement.suggested_height`. For custom tables allow space for wrapped headings, totals, toolbar, visible groups and paging. Aim to show a short complete list without vertical scrolling. Verify the final row, first and last page and expanded state. Keep existing manual heights until a layout change is requested.

Keep the overall dashboard title hidden by default. Typed `dashboard.settings.hide_dash_title=true` becomes `data.settings.hideDashTitle=true` inside the native dashboard entry. Check it in the prepared request, after saving and after publication, especially when copying a dashboard snapshot. A `dashboard_title_visible` warning identifies the imported setting. Keep object names, tab names, individual widget titles and the data horizon. Omit a banner that only repeats the object name. Preserve explicit choices and unrelated settings on updates.

- A new typed dashboard uses `dashboard.tabs[].items[]`; every item has `kind` and `at: [x, y, width, height]`. Charts and external selectors use `chart_id` and `title` (values below are synthetic):

  ```json
  {
    "object_type": "dashboard",
    "client_ref": "dashboard",
    "name": "Overview dashboard",
    "dashboard": {
      "tabs": [
        {
          "title": "Overview",
          "tab_id": "overview",
          "items": [
            {
              "kind": "external_selector",
              "chart_id": "selector-id",
              "title": "Region",
              "item_id": "region-selector",
              "at": [0, 0, 36, 2],
              "defaults": {"region_filter": []}
            },
            {
              "kind": "chart",
              "chart_id": "chart-id",
              "title": "Revenue",
              "hint": "Sum of order revenue within the selected period and region.",
              "item_id": "revenue",
              "at": [0, 2, 12, 8]
            }
          ]
        }
      ],
      "settings": {
        "dependent_selectors": true,
        "hide_dash_title": true
      }
    }
  }
  ```

  Do not replace `kind` with `type` or split `at` into top-level `x/y/w/h` fields. Validate the complete draft batch before create.
- Start from a fresh saved dashboard and apply only requested paths. Existing tabs, widgets, unknown fields, and manual `x/y/w/h` geometry are authoritative.
- Keep target and visual reference as separate objects. A reference supplies structure and bindings below current visual policy; it is never the update target.
- A selector declares parameter name, type, default, empty/select-all behavior, and every consumer. A typed `external_selector` must repeat its parameter defaults in `defaults`; DataLens ignores external-control values that are absent there. Remove stale widget-level overrides of that same parameter before publishing.
- Do not use reserved URL/runtime parameter names: `tab`, `state`, `mode`, `focus`, `grid`, `scale`, `tz`, `timezone`, `date`, `datetime`, `_action_params`, `_autoupdate`, `_opened_info`, `report_page`, `preview_mode`.
- A fixed semantic matrix status legend is not a dynamic series legend and remains visible. Cumulative comparison may intentionally overlap periods.
- Create object graphs in explicit `depends_on` order. There is no fixed 25-object ceiling and no claim of batch atomicity.

## Place compiled charts on a new dashboard

For a new layout or a requested rebuild, pass `adaptive_layout` alongside the draft's `dashboard` or `snapshot`. Populate `charts` with the saved chart IDs and each recipe's returned `placement`. Keep the ID, family and placement together. The plugin can then reserve the largest suggested height in a group of widget tabs, move affected rows below it and give an adjacent definition and KPI the same fixed frame. A title owned by the chart body hides the widget title only for a single chart. Review the actual wire preview and check for a single visible title in every state.

```json
{
  "adaptive_layout": {
    "charts": [
      {"chart_id": "table_id", "family": "interactive_table", "placement": {"suggested_height": 15}},
      {"chart_id": "card_id", "family": "kpi_sparkline", "placement": {"title": {"owner": "body"}}}
    ],
    "optimize_selectors": true
  }
}
```

Leave out the option for an exact snapshot copy. On Enterprise 26.10 an immediate dataset list already loads when mounted. In a new typed group, the plugin defaults `update_on_change` to false for that case. An explicit setting wins. On import, `optimize_selectors` opts into this change. Keep groups with Apply intact. Check that a selection refreshes dependent options, that a cleared value restores the original options and that all consumers finish in both states. Measure time to unlocked controls separately from opening a populated list and rendering its charts.

If a navigation tab consists entirely of local Markdown links, compile the complete tab with `tab_navigation` when a responsive menu is requested. Include its placement in the same draft. The plugin checks the original labels, sections and target tabs. Read the new dashboard ID from the save result. Bind that ID to the declared global parameter, check the single change with `dl_object_diff`, save with the observed revision and read back before publishing. The preview before binding shows labels without active links. Verify that every link stays on the intended dashboard. Preserve any extra text or interactive content in its existing layout.

## Compact edits to existing tabs

`items` and `globalItems` are separate native collections. For a global external
selector, declare new parameters without changing its current selection:

```json
{
  "changes": [{
    "object_type": "dashboard", "object_id": "dashboard-id",
    "expected_revision": "observed-saved-revision",
    "dashboard_patch": {"tabs": [{"id": "overview", "globalItems": {
      "update": [{"id": "global-selector", "namespace": "default",
        "patch": {"defaults": {"event_from": [], "event_to": []}}}]
    }}]}
  }],
  "operation_id": "declare-period-parameters"
}
```

Use actual tab/item IDs. An optional `namespace` checks/disambiguates the native
identity; an unqualified ambiguous ID fails. Both collections support
add/update/remove. To edit one group child, use
`update: [{id: "group-id", group: {update: [{id: "child-id", patch: {defaults: {field: ""}}}]}}]`.
This addresses `data.group[]`; it does not replace the group or replicate it
across tabs. `remove` accepts an ID or `{id, namespace}`. New global controls
must fit the SDK native carrier; existing unknown fields are preserved.

Empty values are subtype-specific. External Editor parameter declarations can
use `[]`; native Dataset date controls use their field key with `""` when empty.
Missing keys, null, empty arrays/strings, false and zero are not interchangeable.
Verify Params → defaults → impactTabsIds/aliases → actual Editor.getParams() →
query → data → rendered result. See the explicit date input contract in
[Editor authoring](../../datalens-editor/references/editor-authoring.md#native-calendar-inputs).

Dashboard lazy/visible-widget loading and concurrency are existing settings to
inspect when relevant to a load problem. Change them only for the requested
dashboard; they neither replace purpose-specific Sources nor impose a global cap.

Use `dashboard_patch` in `dl_object_update` for existing native tabs. Read the
current saved identity, revision and affected records first. The server reads the
complete saved object, checks `expected_revision`, applies the addressed delta
and saves through the existing writer. It verifies the complete resulting tabs,
including untouched neighbors, against saved readback. The full array stays out
of the tool arguments.

```json
{
  "changes": [{
    "object_type": "dashboard",
    "object_id": "dashboard-id",
    "expected_revision": "observed-saved-revision",
    "dashboard_patch": {
      "tabs": [{
        "id": "overview",
        "items": {
          "update": [{"id": "revenue", "patch": {"data": {"title": "Revenue by month"}}}]
        },
        "layout": {
          "update": [{"i": "revenue", "patch": {"y": 4, "h": 10}}]
        },
        "connections": {
          "add": [{"from": "revenue-chart-tab", "to": "region-selector", "kind": "ignore"}]
        }
      }]
    }
  }],
  "operation_id": "dashboard-layout-edit"
}
```

IDs and the native item payload above are synthetic; inspect the actual widget
subtype before choosing its fields. `items` uses `id`, `layout` uses `i`, and
`connections` uses the ordered pair `from`/`to`. Each collection supports `add`
(complete new native records), `update` (identity plus a narrow `patch`), and
`remove` (ID strings, or `{ "from": "…", "to": "…" }` pairs). Adds append;
updates preserve position and unknown fields. Missing/ambiguous targets, existing
add identities and repeated identities in one request fail before dispatch.
Patches cannot change identity keys. Widget deletion does not cascade: include
the requested layout and connection removals explicitly.

For this native patch, connection endpoints are wire IDs from saved readback:
use a widget's `data.tabs[].id`, a grouped selector's `data.group[].id`, or a
standalone control's item ID. Widget/group wrapper IDs are not wire endpoints.
`from` is the receiver that ignores parameters from `to`; the example stops the
`revenue-chart-tab` chart tab receiving `region-selector` parameters. Native
edges require `kind: "ignore"`; add the reverse edge explicitly for mutual
isolation. Unlike the logical composition form below, native patches do not
expand wrapper IDs or a `mutual` flag.

A tab's `patch` supports `title`, `aliases` and `settings`. Mapping values merge;
explicitly supplied nested arrays replace their addressed value, so preserve
every required member when changing an alias group. This route does not add,
remove or reorder tabs. Do not combine it with `patch`, `artifact_path` or
`remove_global_params` in the same change. `dl_object_diff` accepts the same
`dashboard_patch` for a compact read-only preview. Save/readback and publication
remain separate steps with their existing revision and unknown-outcome guards.

### Raw dashboard patches

For tab items and selector groups, use `dashboard_patch` with the native IDs. To change a group's Reset button, address the group and set its item-level `patch.data.buttonReset`. This inner patch is relative to the item.

When a raw `patch` is needed, inspect the full saved `object` first. Match its document level in both `dl_object_diff` and `dl_object_update`. Omit the outer `object` key.

| Saved data | Raw data patch | Description patch |
| --- | --- | --- |
| `object.entry.data` | `patch.entry.data` | `patch.entry.annotation.description` |
| `object.data` | `patch.data` | `patch.annotation.description` |

Keep `data`, `meta` and `annotation` together on that level. Use `patch.name` for a supported rename. For example, `object.entry.data.tabs` maps to `patch.entry.data.tabs`. Public API v2 requires `dashboard_patch` for tab edits.

Supplying both levels fails even with equal values. `dl_object_diff` returns `code=input_error` without a proposal. `dl_object_update` reports `code=input_error`, `dispatch_state=not_dispatched` and `effect_outcome=not_applied` on the affected item. Check each batch result. Correct the failed item and preview it again without repeating successful neighbors. For inline previews omit `expected_revision`. For the update use the fresh saved revision.

Raw patches replace entire arrays. To remove authorized tabs when no native tab-removal operation is available, retain all other current tab records, including items, columns, layout and unknown fields. Verify those fields after saving. A gap in a typed helper alone does not establish an API limitation. Keep Browser read-only unless UI editing is explicitly requested.

## Effective presentation and native selectors

Presentation precedence, from lowest to highest, is recipe defaults → reference → common visual policy → user → project → explicit current requirements. A reference supplies structure/technology and lower-priority styling; promote only the styling the user explicitly requests to the explicit layer.

New typed dashboards resolve user/project defaults automatically. `dashboard.project_root`
selects the exact project; `dashboard.presentation` and item `presentation` are
explicit scoped overrides. Copy `draft.visual_contract` into the item when placing
a recipe. `visible_title` is canonical; legacy `title` objects normalize at their
own precedence layer. Conflicting aliases in one layer fail with their paths.

Defaults hide the page title, show each widget title, suppress the chart/body
header, and enable its native `tabs[].enableHint` with concrete `hint.text`.
Supply `item.hint` or `presentation.hint.text` when useful. Without text the hint stays disabled; placement remains supported. Explicit owner/visibility changes remain supported; existing narrow
updates preserve their unrelated presentation and descriptions.

`kind: "selector_group"` uses the SDK's native group builder. For example:

```json
{
  "kind": "selector_group", "item_id": "filters", "at": [0, 0, 36, 2],
  "apply_button": false, "reset_button": true, "update_on_change": true,
  "members": [{
    "item_id": "region", "title": "Region", "dataset_id": "dataset-id",
    "field": {"guid": "region-guid", "title": "Region", "data_type": "string", "type": "DIMENSION"},
    "element": "select", "multiselect": true, "default_value": []
  }]
}
```

Use actual Dataset field readback. Manual members use `param_name` and `options`
instead of `dataset_id`/`field`. Members support SDK selector options, stable IDs,
`default_value`, `affects`, `hint`, and left titles by default. A date interval is
`{"start": "2026-01-01", "end": "2026-01-31"}`; add `relative: true` for SDK
relative intervals. An interval default enables range selection; explicit
`is_range: false` conflicts with it. Preserve wrapper `show_on_tabs`, apply/reset
settings and member order. Tab `aliases` is an array of field/parameter-name arrays;
The logical composition form's `connections` contains `from`, `to`, optional
`mutual` ignore edges; SDK builders expand widget/group IDs to wire endpoints.
Here too, `from` is the receiver that ignores `to`. Empty
connections retain the native broadcast behavior unless the item declares its own audience. Chart `params` must not mask
selector defaults. External Editor selectors stay standalone: the provider does
not support them inside native groups.

For a standalone Editor control on the current tab, copy `placement.consumers` from the compiled draft and translate client references to the dashboard's `item_id` values. Set `consumers` on the corresponding `external_selector`. For example, `"consumers":["trend","by-area"]` targets a chart and every view of the named chart group. Use unique chart or chart group IDs on this tab. The generated ignore edges run from each excluded widget view to the control. Other selectors keep their own links. Omit `consumers` for native broadcast. A global selector needs separate scope checks on each tab.

Verify the saved and published edges by native widget-tab ID. Change the selection, inspect an intended chart and an excluded neighbor, reopen the applied link and reset. A chart with fixed sample data cannot prove that a filter works.

Omit `width_percent` for automatic sizing. The desktop layout assigns 99% to fields in a row without buttons. On the final row it also reserves the width of each native action and its gap. With Russian labels the conservative field budgets are:

| Grid width | Immediate | Reset | Apply | Both buttons |
| --- | ---: | ---: | ---: | ---: |
| 36 columns | 99% | 90% | 89% | 81% |
| 18 columns | 99% | 82% | 79% | 62% |

Allow two grid units per occupied row and one more for each row with visible titles above the inputs. Use `at: [x,y,width]` to calculate the group height. For manual heights check the lower edge in the actual widget. Give a date range room for both dates and the separator. When automatic fields have less than a button's width each, the builder allows an additional row for the actions. A hint takes space inside its field. Give long labels and selected values more room. An explicit width stays in effect. If the group wraps, check the actual grid, language, zoom, gaps and button labels, then widen the group or split it by purpose. Check the last control and the buttons at the narrowest supported width with and without hints. Exercise selection, clear and reset where available.

For an affected selector/control, inspect the actual saved container and its layout representation. Check the sum of child widths/heights and all gaps against available geometry; checking each child separately is insufficient. Read exact field GUIDs and data types before choosing date/time operators.

For deleting only explicitly named `settings.globalParams` keys, use `dl_object_update` with `object_type="dashboard"`, `object_id`, fresh `expected_revision` and `remove_global_params=["synthetic_unused_key"]`. First inspect current bindings and usage; the server verifies the exact container and absence after saving. This route preserves neighboring parameters and settings. Do not send an entire dashboard for a single-key removal. For normal values use the existing narrow patch; for compiled Editor tabs use the verified artifact reference. A host refusal before dispatch proves no write was sent, but is not permission to bypass review with an opaque payload or shell write.


## Shared controls, images and refresh

- For a few short, stable choices, check whether the current dashboard schema supports `element="segmented"` on a `selector_group` member. Confirm the actual labels, stored values, default and width. Use `all_option="include"` with an allowed nonnegative `all_option_index` only if the all choice is intended. Do not add a multiselect option. When unsupported, preserve existing controls and disclose any proposed alternative before changing behavior.
- Before a [selector merge](https://yandex.cloud/ru/docs/datalens/operations/dashboard/add-selector), compare the actual field or parameter, default, scope, aliases and exceptions on every tab. Merge all can change Show on tabs. Undo is available before saving. Reopen each affected tab and test local exceptions, cross-tab state and reset. Matching captions alone establish no common scope.
- [Manual refresh](https://yandex.cloud/ru/docs/datalens/operations/dashboard/update-dashboard-charts) can target one chart or the current tab. Check that filters and parameter values persist and compare the affected results. The Wizard refresh button may be disabled while work completes. Use readiness signals. Refresh alone cannot establish a cache miss, committed selector state or a saved revision.
- For a Cloud [image widget](https://yandex.cloud/ru/docs/datalens/operations/dashboard/add-image), use `kind="image"` with a stable authorized HTTPS `src`, meaningful `alt` and `preserve_aspect_ratio` (true by default). For Yandex Object Storage check bucket CORS for origin `https://datalens.ru` and methods GET and HEAD. Confirm the actual client origin in other deployments. A dashboard request alone does not authorize changing storage access. Check loading and fallback text as the intended viewer at the actual grid size.

## Limit a grouping parameter

For a new Wizard tab, review the [grouping consumers](../../datalens-dataset-wizard/references/lookup-projection.md#check-which-charts-need-a-parameter) before narrowing the audience of a manual parameter. This is a list of possible dependencies inside one validation batch. It does not change a dashboard.

Suppose the member `view` controls a breakdown. A table uses it, a total ignores it, and both need a date filter in the same group. After checking all views, add `{"from":"total","to":"view"}` to the tab's `connections`. Use the widget ID and the individual member ID. Targeting the group wrapper would also disconnect the date. A chart group ID expands to all its views. Keep the group connected if any view needs the parameter. Leave aliases, other links, defaults, selector dependencies and reset behavior intact.

Compare a selection, a second parameter change and a reset with an unrestricted copy. Wait for every consumer. Check widget texts, data, dependent lists and totals at each step. A stable number can still conceal a repeated query. Count requests and bytes read over the same interval, including selectors and charts outside the first screen. Retain the original links if reducing the audience changes results or brings no useful saving.

## Apply and reset in a selector group

Use this fragment in `dashboard.tabs[].items` when the reader should confirm the selection. The example uses a manual parameter. Preserve the existing group mode on edits.

```json
{
  "kind": "selector_group", "item_id": "areas", "at": [0, 0, 36, 2],
  "apply_button": true, "reset_button": true, "update_on_change": true,
  "members": [{
    "item_id": "area", "title": "Area", "param_name": "area",
    "element": "select", "options": ["North", "South"], "default_value": "North"
  }]
}
```

Match `apply_button`, `reset_button` and `update_on_change` to `buttonApply`, `buttonReset` and `updateControlsOnChange` on readback. The [Apply and Reset buttons](https://yandex.cloud/ru/docs/datalens/release-notes/2407) act on the group. Check [automatic updates of dependent selectors](https://yandex.cloud/ru-kz/docs/datalens/release-notes/2501) separately. Their choices can refresh before the charts. Treat `selector_apply_unverified` as a prompt to [check Apply, Reset and shared links](decision-quality.md#apply-reset-and-shared-links) in view mode. It leaves the draft valid.

For a synthetic check, give North two rows worth 11 and 19 and South one row worth 7. A sum card and a row count should move from 30 and 2 to 7 and 1. After reset expect 30 and 2 again. Keep an unrelated group unchanged throughout.

## Diagnose a create before dispatch

For an already concrete typed dashboard, call `dl_editor_validate(drafts=[...],
destination={"workbook_id":"workbook-id"}, output_dir="/absolute/private/directory")`.
This uses the installed pinned SDK create converter and HTTPX JSON encoder without
transport. Each valid item returns a private 0600 wire artifact, byte hash, versions,
normalization and required fields. Provider scope/access is **not verified** by this
static route. It does not reserve IDs, prove server acceptance or authorize a retry.
The create wire contract has no mode field; delivery still requires saved readback
and an explicit subsequent publication. Keep wire artifacts out of public Git.

After an uncertain create without identity, use
`dl_operation_reconcile(operation_id="existing-operation", investigate_create=true)`.
It appends bounded inventory/name candidate reads and their coverage. A matching
name/content or an empty complete inventory does not establish request ownership
or non-application. Without a returned ID or provider attribution, preserve unknown;
retain the original receipts and prepare request/trace/time evidence for the owner.

Before publishing selected dependencies, use `dl_object_relations(object_id="dashboard-id",
direction="from", publish_targets=[{"object_type":"editor_chart", "object_id":"chart-id",
"expected_saved_revision":"intended-revision"}, ...])`. The manifest distinguishes
object identity, subtype/workbook, saved, published and intended revisions. It reads
only selected dependencies and orders them before the root. Review all unpublished
changes in each selected object, publish each intended revision explicitly, then
read the published root and dependencies. The manifest is a preflight, not atomic CAS
or authorization to publish other saved changes. Revision IDs are not object IDs.

## Parameters in a group of charts

One chart can serve several views with different `params`. Keep one native widget tab per view. `main` chooses the initial tab. A [Dataset parameter default](../../datalens-dataset-wizard/references/dataset-wizard-contracts.md#constrained-source-parameters) supplies the value when no override reaches the source. Check chart settings, [dashboard and URL parameters](https://yandex.cloud/ru/docs/datalens/dashboard/dashboard_parameters), aliases, active filters and reset before relying on that default.

For example, place this object in `dashboard.tabs[0].items` after verifying the chart ID and parameter key. Confirm the meaning and timezone of each interval. Define the boundaries of the day, week to date, month to date, quarter to date, year to date and previous calendar year in the source contract. Reuse the existing chart only if the metric, grain and filter scope agree.

```json
{
  "kind":"chart_group", "item_id":"totals", "at":[0,0,36,10],
  "charts":[
    {"chart_id":"volume","title":"День","params":{"window_code":["day"]},
     "hint":"Только отчетный день."},
    {"chart_id":"volume","title":"Неделя","params":{"window_code":["week"]},
     "hint":"С понедельника по отчетную дату."},
    {"chart_id":"volume","title":"Месяц","params":{"window_code":["month"]},"main":true,
     "hint":"С первого дня месяца по отчетную дату."},
    {"chart_id":"volume","title":"Квартал","params":{"window_code":["quarter"]},
     "hint":"С начала квартала по отчетную дату."},
    {"chart_id":"volume","title":"С начала года","params":{"window_code":["ytd"]},
     "hint":"С 1 января по отчетную дату."},
    {"chart_id":"volume","title":"Прошлый год","params":{"window_code":["year"]},
     "hint":"Полный календарный год перед отчетным."}
  ]
}
```

- Check tab labels, hints and access to the last tab at the target widths. Put an independent widget without that override below the test group. Check its effective default, then each view and reset. Distinguish zero, no rows and a failed request.
- Read `entry.data.tabs[].items[].data.tabs[]`. Compare each native tab ID, selected chart ID, title, order, `isDefault`, parameters and neighboring settings. A repeated chart ID cannot identify a specific view.
- For a targeted edit, use the native view ID in `dashboard_patch.tabs[].items.update[].charts.update[]`. A patch like `{"params":{"window_code":["week"]}}` changes only the named key. Inspect `dl_object_diff` locally with `include_proposed=true`. Aligned collections with stable IDs give individual paths. A reorder or an ambiguous ID keeps a collection diff. Verify the saved and published revisions separately.
- For an execution check, use the exact observed parameters. A standalone chart request does not inherit a dashboard view. When a date selector and a view-specific period code feed one [parameterized Dataset](../../datalens-dataset-wizard/references/dataset-wizard-contracts.md#constrained-source-parameters), verify both together. Reset each in turn and confirm which value falls back to its default. Compare [chart and selector readiness](../../datalens-inspect/references/direct-reads.md#chart-and-selector-readiness) separately.

## Native placement in API v3

Use a stable `item_id` for every addressed item. The following fragment fits into `dashboard.tabs[].items`. Replace synthetic identifiers using the exact project reads. Both a literal chart ID and `{"$object_ref":"trend"}` in `chart_id` are supported.

```json
[
  {
    "kind": "selector_group", "item_id": "filters", "at": [0, 0, 30],
    "show_on_tabs": "all",
    "members": [
      {"item_id": "period", "title": "Период", "param_name": "time", "element": "date",
       "field_type": "date", "is_range": true, "width_percent": 40, "row": 1},
      {"item_id": "category", "title": "Категория", "param_name": "category",
       "element": "input", "width_percent": 30, "row": 1},
      {"item_id": "compare", "title": "Сравнение", "param_name": "compare", "element": "switch",
       "default_value": true, "width_percent": 29, "row": 1}
    ]
  },
  {
    "kind": "chart_group", "item_id": "views", "at": [0, 2, 36, 14],
    "charts": [
      {"chart_id": "trend", "title": "Динамика", "hint": "Сумма по дням", "main": true, "order": 1},
      {"chart_id": "table", "title": "Детализация", "hint": "Одна строка на событие", "order": 2}
    ]
  }
]
```

Rows are layout inputs only. Unspecified widths share the space left in each row. `at` accepts three coordinates for a group with computed height. For common controls check both `globalItems` and `items`. Verify native scope, `impactTabsIds`, `placementMode`, `width`, `fieldType` and the real selector field. The fourth coordinate is the independent height for a freshness chart.

Specify `background` or a title's `text_color` using `{"light":"#222222","dark":"#ffffff"}`. Use `pinned` with `fixed` or `collapsible` for SDK header zones. Keep manual coordinates, parent and namespace. Use `settings.global_params`, `load_priority`, `max_concurrent_requests`, `autoupdate_interval` and `load_only_visible_charts` only when appropriate. Check the actual v3 entry, including `annotation.description` and colors under `backgroundSettings.color` and `textSettings.color`. Omit obsolete `schemeVersion` on new objects. Preserve existing `widgetTabIds` arrays and unfamiliar fields.

A group view can carry `params`, `hint`, `description`, `enable_action_params`, `auto_height` and `filter_targets`. Exactly one view is primary. Set an explicit `main` when order changes. For a new chart that filters one known receiver, supply its widget ID in `filter_targets` and declare field aliases on the tab. DataLens broadcasts parameters by default. The compiler emits ignore edges from other receivers to the source widget tab. Check each edge against the resulting native IDs and the actual data.

Edit one existing view through `dashboard_patch.tabs[].items.update[].charts`. Each `update` entry contains the **native widget-tab ID** and a `patch`. `add` needs a complete native tab and `remove` takes native IDs. Retain one `isDefault`, preserve unrelated params and review any ignore edges before removing a view.

## Align a heading

For a standalone [title widget](https://yandex.cloud/ru/docs/datalens/operations/dashboard/add-title) check `horizontalAlignment` on the active create or update method. A new Cloud title defaults to left alignment. Omit the setting to inherit the default. The other choices are `center` and `right`.

```json
{"kind":"title","item_id":"section","title":"Sales","at":[0,0,36,2],"horizontal_alignment":"center","show_in_toc":true}
```

On an existing title, address its tab and item in `dashboard_patch` and use `patch.data.horizontalAlignment`. For a report use `report_patch.edits[].data.horizontalAlignment` on the title in its own slide group. Preserve text, hint, table of contents, colors and layout. Check the heading at narrow and wide widths. In Cloud full screen hides the navigation and page controls. Exit with Escape to verify the normal view too.

## Check the load on each tab

For a new build, include the typed dashboard, charts and Datasets together in `dl_editor_validate` with `prepare_queries=true` and a private absolute `output_dir`. Bind `chart_id` and `dataset_id` via `$object_ref`. Read `query_preparation.tab_workload` on the dashboard item. The check leaves the layout and selector targets unchanged.

- `tab_index` and `dataset_index` count from zero in the tab array and draft batch respectively. With a shared saved Dataset, locate its binding via `first_chart_index`. Saved chart IDs without a draft count as `unresolved_views` even when an ID happens to equal a local name.
- A group contributes its default view. Without an explicit default use the first in display order. Inspect `alternate_views` separately. Check `dataset_lists`, `external_selectors` and `tables_with_totals` on each tab. A list shared across tabs contributes to each tab on which it appears.
- Start with `shared_datasets` where several charts, totals and lists may compete. These are declarations. Lazy loading, caches, more than one SQL statement per chart and an Apply button can all change actual execution. [Measure each interaction](../../datalens-sql/references/results.md#measure-a-single-interaction), including activation of alternate views, selection and reset.

## Insight sources and targeted checks

Use an [insight widget](https://yandex.cloud/ru/docs/datalens/operations/dashboard/add-ai) only for an explicit analysis request. Saving or opening the dashboard can trigger model processing of the selected chart data. Check source permissions, model policy and data boundaries before saving. Respect internal-only processing. Never enable the assistant or external models during an unrelated layout change.

For an explicitly requested insight, add the following item to the previous example. Its source is the trend view inside the existing group.

```json
{
  "kind": "neuro_widget",
  "item_id": "trend-summary",
  "at": [0, 16, 36, 6],
  "title": "Динамика за период",
  "prompt": "Сравни дни с наибольшим и наименьшим объемом. Отметь пропуски.",
  "show_title": true,
  "show_actions": false,
  "sources": [{"item_id": "views", "chart_id": "trend"}]
}
```

Use one to five distinct chart tabs from the same page when supported. A single-chart item needs only its `item_id`. For a chart group specify `chart_id` or a unique `tab_title`. Use both for repeated occurrences. A pending `chart_id` can use the same `$object_ref` as the chart. The compiler binds generated tab IDs after ordering, then checks the selected request schema. Check `widgetTabIds` in the saved dashboard. A supplied legacy `widgetTabId` becomes a one-element array only in an array contract without a current array. Keep the singular field in a single-source contract. Check support for `show_actions` separately.

Before removing a view, inspect insight sources and the tab's `connections`. Address any linked item or obsolete edge in the same authorized patch. Keep unaffected edges intact. In `dl_object_diff` review `insight_data_use` when changing an input chart, its parameters or an analysis request. A new binding can change which data the assistant receives. Check the exact selected data and the initial render independently.

The paths in `widget_hint_missing` refer to the proposed page or slide group, item and chart tab. A hidden hint and a description alone leave the chart without an active hint. Review `widget_hint_repeats_title` and `widget_hint_axes_only` on that tab. Explain a comparison or decision in the widget hint and keep exact point values in the tooltip. Parameter-only edits preserve existing text. Unchanged neighbors and view reordering do not require a style rewrite. Check `selector_row_overflow` against the actual widths including automatic allocations.

## Reports

In a report use the document schema for that release. The reviewed v3 report requires a single `widgetTabId` in the same slide group. Check the referenced view and prompt before changing a linked chart.

Use `object_type=report` for slide decks. Read the exact saved revision and its `data` including slides, `slidesOrder`, slide groups, settings, aliases, item layouts and connections. Verify `createReport` with `dl_method_schema` for a new report, then supply `report.data` and optionally `report.description` and `report.meta` on the draft. Skip obsolete version fields. The normal title, widget hint, accessible theme and analytical standards apply at slide size. To filter other charts use `report.filter_targets` keyed by group ID, then source chart tab ID, with a list of target widget IDs. Check the field mapping, excluded widgets, multiple selections and clear behavior on data.

For edits use `dl_object_diff` with `report_patch.edits[]` keyed by `group_id`, `item_id` and optionally `tab_id`, supplying only the changed `data` or `layout`. Save with `dl_object_update` and the exact current `expected_revision`. Check fresh saved content, fields and calculations. For requested publication use `dl_object_publish` with the verified saved ID. Read the published revision and check every affected slide and view in the browser, including selectors and chart filters.
