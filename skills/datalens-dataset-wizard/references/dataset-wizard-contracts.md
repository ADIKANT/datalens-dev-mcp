# Dataset and Wizard contracts

`dl_dataset_preview(fields=...)` validates a local field description and queries GUIDs from the selected provider revision. It does not save fields. Include every selected, filter, sort and parameter field in the description. Supplied calculated fields are checked against the selected Dataset metadata before the data query; an absent GUID or changed formula requires an explicit Dataset save followed by fresh readback. Do not substitute field titles for GUIDs or remove filters to obtain success. A preview query is data evidence, not chart rendering evidence.

For a saved Dataset, confirm workbook and revision first. A second export comparison must account for the read-only `sources[].parameter_hash` on both sides. Compare the actual SQL, parameters, source identity, schema, policies and component errors independently. A difference at `/sources` alone cannot identify the changed field. Record a bounded field path without values. Reuse a verified receipt before considering another write.

For an Enterprise v3 Dataset backed by a shared connection, keep the Dataset's own workbook as the context. An HTTP 200 read can still report `ERR.DS_API.REFERENCED_ENTRY_ACCESS_DENIED` on a source. The server rechecks that exact revision with the verified parent. If the denial remains, inspect the binding, permissions and source without changing access. For a prior acknowledged write, use `dl_operation_reconcile` with the original operation ID. Check revision, source, SQL and row policies before continuing. Never strip an error from a snapshot to force a match.

For a new standard table, `dl_compile_recipe(recipe_id="native_detail_table", bindings={dataset_id, object_name, columns:[{field_guid, label?}]})` produces a typed Wizard draft. Columns must be nonempty and use distinct readback GUIDs; `label` optionally overrides the column title. The name can instead come from effective presentation/project `object_name.value`, then `metric.label`; a visible title does not name the object. Inspect `dl_authoring_defaults(family="native_detail_table").recipe_contract` for the effective binding schema and synthetic example. Preserve readback GUIDs and supply `wizard.dataset_fields` from the actual Dataset when validating a manual draft against the SDK.

A minimal manual Wizard draft uses this shape (replace synthetic GUIDs with readback):

```json
{"object_type":"wizard_chart","client_ref":"orders","name":"Orders",
 "wizard":{"dataset_id":"existing-dataset-id","visualization":"flat_table",
           "roles":{"columns":["order-id-guid","amount-guid"]}}}
```

`flat_table` is the authoring value; provider serialization `flatTable` and a guessed `table` are not authoring values. `roles.columns` contains GUID strings, not field objects or root `columns`. On a validation error, repair the returned field path using its allowed settings/visualizations before retrying the single draft. `dl_method_schema` returns method metadata, not this complete authoring schema.

- A single-source Dataset uses this typed draft. For a [LEFT join on one connection](#two-sql-sources-in-one-dataset), use the two-source example below.

  ```json
  {
    "object_type": "dataset",
    "client_ref": "events_dataset",
    "name": "Events dataset",
    "dataset": {
      "connection_id": "existing-connection-id",
      "source": {
        "alias": "Events",
        "source_type": "CH_SUBSELECT",
        "parameters": {
          "manual": true,
          "subsql": "SELECT 'North' AS region, 42 AS amount"
        }
      },
      "fields": [
        {
          "guid": "region-guid",
          "title": "Region",
          "kind": "dimension",
          "source": "region"
        },
        {
          "guid": "amount-guid",
          "title": "Amount",
          "kind": "measure",
          "source": "amount",
          "aggregation": "sum"
        }
      ]
    }
  }
  ```

  Keep `connection_id`, `source`, and `fields` inside `dataset`. Do not add `snapshot` to this typed form. Run `dl_editor_validate` on the batch before `dl_object_create`; static validity still does not prove provider acceptance.
- `dl_dataset_validate` defaults to local field/formula checks. For an existing Dataset, `provider=true` validates the exact current saved state without saving. Optional `refresh_source_ids` must be source IDs from that Dataset; this requests provider schema refresh without forcing field replacement. Check `validation.status`. A valid result confirms the provider check only. For `dataset_invalid`, inspect `validation.error_codes` and the counts of invalid fields and sources. For `dataset_validation_unverified`, the response lacks conclusive component metadata. An HTTP rejection or permission failure also leaves validation unverified. Keep the status, recognized code and request ID, without the error body or parameter values. Set `include_provider_state=true` only when the complete returned candidate is needed for an authorized, separately revision-guarded update. Never fabricate `raw_schema`, set validity flags, or clear component errors to hide a source failure. Validate SQL against the Dataset's actual connection, not another engine. Query preview and chart rendering remain separate checks.
- `dl_dataset_preview` accepts `columns` as a list of exact Dataset GUID strings; `fields` has a different method-specific role and is not a substitute. A short valid call is `dl_dataset_preview(dataset_id="synthetic-dataset-id", columns=["synthetic-amount-guid"])`. Multi-page reads require an explicit sort and unique tie-breaker; query success proves returned data only, not a saved or published chart. If a nested argument is rejected, correct it from the typed tool error before any provider request instead of guessing alternate payload shapes.
- Preserve an existing Dataset field GUID and meaning on update. A chart-local calculated field remains local unless the user explicitly requests a shared Dataset change.
- `Measure Names` and `Measure Values` are chart-generated technical fields. Neither can filter a chart. Do not invent Dataset GUIDs or source columns for them. `Measure Values` sorting is limited to the documented area/normalized-area case after `Measure Names` is placed in Colors.
- Check [LOD and time function limits](https://datalens.ru/on-premises/docs/ru/concepts/lod-aggregation.html) within each query, including dependencies of the selected fields. For a combined chart, check each layer with its shared inputs separately. A field on another layer alone is insufficient evidence of a conflict. If the provider and local checks disagree, keep the formula intact, verify the active contract and report the discrepancy.
- For ratios such as average check, preserve business grain: prefer `SUM([revenue]) / SUM([orders])` with explicit zero-denominator behavior over an unreviewed average of row ratios.
- Compile new Wizard shapes with the pinned SDK. Current API v3 Wizard V1 uses `data.sources.datasetsIds`, `links`, `updates`, `filters` and `hierarchies`, with fields in visualization role slots. Read and preserve the actual full state before updating. Multi-dataset links map each dataset ID to its exact field GUID/title and dataset ID/name; matching display titles do not establish matching fields. Preserve chart-local updates, each measure's dataset binding, aliases and date filter semantics. Wizard get/update endpoints are experimental; successful save and exact published readback do not prove execution. If published rendering fails, compare saved/published state, bounded source previews and the same period in standalone/dashboard views before a minimal sandbox reproduction. Do not repeatedly resave equivalent payloads or remove business filters without new evidence.

- For an in-place Dataset change, read the saved object, retain the full nested `dataset` state and patch only requested fields through `dl_object_update`. Root `revId` and `dataset.revision_id` are different: retain both; never substitute one for the other. An explicitly returned null inner revision is preserved and compared against the fresh read; it requires the observed outer saved revision. A missing inner revision remains invalid. The adapter checks the fresh revisions and sends the nested revision to `updateDataset` API v3. SDK 3.4.0 raw replacement still strips it, so this one route uses the existing direct provider adapter. Use `dl_method_schema(method="updateDataset",detail=true)` for the provider schema and reachable definitions.
- On conflict, read back the source IDs and changed content before deciding whether anything applied. For unknown effects, follow [repeat-effect recovery](../../datalens-dashboard/references/authorized-scope.md#unknown-outcomes-and-repeat-effects); changing operation ID does not make a replay safe. A confirmed non-applied outcome permits a corrected in-scope request without another approval conversation.
- For a Dataset in a workbook, validation and updates use its saved `workbook_id`. Creation uses the selected destination. A shared connection can have a different owner. If validation returns 403, check the Dataset parent, the binding and effective rights before suggesting any permission change. A change of parent requires a fresh read.
- Preserve the provider's row policies and revision fields in the saved snapshot. When a verified Enterprise v3 request excludes the legacy `rls` property, the adapter omits only an empty `rls={}` on the wire. A nonempty or malformed value blocks that operation. The server also rejects a create that would drop a policy. Keep `rls2` intact. If rules differ after a save or publish, reconcile the exact readback before any further change. Never remove a policy to satisfy a schema.
- Dataset save readback excludes the documented provider-owned `sources[].parameter_hash`, which changes when source parameters change. It still checks authored parameters, fields and revision guards. The returned `dataset_validation` summarizes provider validity independently: a saved SQL change can coexist with stale/invalid source metadata and does not prove data readiness. Existing uncertain receipts remain unchanged until an explicit, evidence-based reconciliation.
- Summarize changes with paths, counts and source references; return complete source arrays only when requested. API-only source changes need update/readback checks, not a Browser render check. Read applicable local `reference_files` when a visual component is requested; those paths are not automatically interpreted as visual settings.

Before changing a formula or relative-date filter, read the exact field GUIDs and provider data types, validate the expression and preview the relevant values. A load-date-like name does not establish time semantics: `date` and `timestamp` are different. Resolve the supported relative-date syntax before saving, not afterward.

## Dataset reference order

In the [DataLens backend](https://github.com/datalens-tech/datalens-backend/tree/23a1304eadbb97cdf7ffa7640412128eaaa1def4), `FieldInterDependencyItem` stores direct references as a set. The API returns them as an array. For example, `[Revenue] - [Charge]` can reference the same two GUIDs in either order. Reversing the operands in the formula changes the calculation.

On verified Enterprise v3, check `results[i].normalizations` after an acknowledged Dataset write. The classification `dataset_reference_order` identifies the exact path `/dataset/result_schema_aux/inter_dependencies/deps/<index>/ref_field_ids` and the number of references. The same unique, nonempty IDs must belong to the same `dep_field_id` at the same index. A duplicate, missing or substituted ID fails this comparison. Preserve the original snapshot, formulas, field order, source bindings and the ordered `deps` list. The server compares copies and keeps the provider's order in readback.

For a historical `readback_mismatch` or `applied_history_unverified`, [reconcile the original operation without replay](../../datalens-inspect/references/direct-reads.md#reconcile-without-replay). Check Dataset validity separately. A successful comparison alone cannot prove a formula's business meaning.

## Two SQL sources in one Dataset

Use this shape for one LEFT join between two `CH_SUBSELECT` sources on the same confirmed ClickHouse connection. Check Dataset usage and SQL permissions first. Keep one `dataset.connection_id`. Choose either `source` or `sources` with `relations`. For several lookups, declare each source once and add one LEFT relation per lookup. Use the same left alias throughout and a distinct right alias on each relation. See [optional Wizard lookups](lookup-projection.md) for SQL projection and verification. Retain the native snapshot for other join types, formula keys or more than one parent.

Each direct field uses a physical `source` column and an exact `source_alias`. The relation uses aliases as endpoints and physical columns as equality keys. The left alias identifies the root regardless of list order. Give the two keys distinct titles and stable GUIDs. Formulas use the resulting titles, including hidden helpers. Declare any [period parameters](#constrained-source-parameters) once on the Dataset.

```json
{
  "object_type": "dataset",
  "client_ref": "areas_example",
  "name": "Area totals",
  "dataset": {
    "connection_id": "existing-connection-id",
    "sources": [
      {"alias": "facts", "source_type": "CH_SUBSELECT",
       "parameters": {"manual": true, "subsql": "SELECT 'a' AS area_key, 7 AS amount UNION ALL SELECT 'z', 5"}},
      {"alias": "areas", "source_type": "CH_SUBSELECT",
       "parameters": {"manual": true, "subsql": "SELECT 'a' AS area_key, 'North' AS label"}}
    ],
    "relations": [
      {"left": "facts", "right": "areas", "join_type": "left", "required": false,
       "conditions": [{"left": "area_key", "operator": "eq", "right": "area_key"}]}
    ],
    "fields": [
      {"guid": "fk", "title": "Fact key", "kind": "dimension", "cast": "string",
       "source_alias": "facts", "source": "area_key", "hidden": true},
      {"guid": "pk", "title": "Area key", "kind": "dimension", "cast": "string",
       "source_alias": "areas", "source": "area_key", "hidden": true},
      {"guid": "label", "title": "Area label", "kind": "dimension", "cast": "string",
       "source_alias": "areas", "source": "label", "hidden": true},
      {"guid": "amount", "title": "Amount", "kind": "measure", "cast": "integer",
       "source_alias": "facts", "source": "amount", "aggregation": "sum"},
      {"guid": "area", "title": "Area", "kind": "dimension", "cast": "string",
       "formula": "IFNULL([Area label], \"Unknown\")"}
    ]
  }
}
```

Set `required` explicitly. Use `true` when the join must participate in every query. With `false`, review `optional_join_unverified`. [DataLens documents limits for SQL sources](https://datalens.ru/cloud/docs/ru/datalens/concepts/data-join). Keep the relation separate from the two SQL statements. Do not promise that the engine will skip a join. For a facts-only view, check all chart roles, hidden filters, sorts, formulas and selector dependencies for references to the lookup. Preserve any required business restrictions.

Use the [dynamic dimension example](conditional-join.md) to compare a KPI, direct fields and a CASE that reads a lookup through a hidden helper. The default branch can return the same codes as the direct field and still cost another read and JOIN. Treat `right_reference` as a dependency hint and check the actual chart SQL before and after reset.

1. Validate with `dl_editor_validate`. Check uniqueness on the full right key and the count of unmatched left rows. With NULL for a missing label, this example gives 12 overall, 7 for North and 5 for Unknown. An empty string does not trigger `IFNULL`. Verify actual null handling. A second match for key `a` would raise the joined total to 19.
2. After authorized creation, read the exact revision with `dl_object_get`. Match each `sources[].id` to `source_avatars[].source_id`, then match the avatar ID to each direct field and both `avatar_relations` endpoints. Check the root, keys, `required`, hidden flags, formula, parameter defaults and constraints. Run `dl_dataset_validate(provider=true)`. If it returns `dataset_join_changed`, compare the saved bindings before editing.
3. Compare bounded `dl_dataset_preview` requests for `columns=["amount"]` and `columns=["area","amount"]` with identical periods and filters. Check the default and an explicit period, then reset. Only use revision selectors offered by `getDatasetData`. Verify the published Dataset separately. Use authorized query evidence to check whether each actual chart read touched the lookup. Timing or matching totals alone cannot establish this.
4. For an edit, start with a fresh saved read. Find the source by its stable ID. Copy the complete `sources` array and change only that source's `parameters.subsql`. Omitting an entry from a list removes it from the proposed state. Check the single changed path with `dl_object_diff(include_proposed=true)`. Retain both revisions, all GUIDs, row policies and the other source. Use `dl_object_update` with the observed `expected_revision`. Verify the save and, when authorized, publish the reviewed Dataset content as a new revision with `dl_object_update(delivery_mode="publish")`. Reopen the published revision and repeat the checks.

## Constrained source parameters

First inspect the [active contract](../../datalens-inspect/references/installation-and-sdk.md#choose-the-active-contract) for the selected installation. Confirm that the connection supports [source parameters](https://yandex.cloud/ru/docs/tutorials/datalens/data-from-ch-dataset-parametrization) and that the source settings are authorized. A chart can reuse an existing parameter without a change to the Dataset.

For a shared ClickHouse connection, verify the binding to the destination workbook. Keep the existing delegation setting. A successful local draft check does not read the connection. During typed creation, the server reads it before `validateDataset` and sends the destination workbook ID with validation and creation. If `options.allow_dataset_usage` is false or `raw_sql_level` disables subqueries, report the restriction without changing the connection. If `getConnection` returns `invalid_response`, check the active schema and the operation receipt. Keep provider metadata out of write requests and diagnostic messages. Do not switch to a snapshot to bypass the failed read.

For typed creation, place ordinary parameters in `dataset.parameters`. Give each a unique name, type, scalar default and, for a stable binding, a unique GUID. Keep direct and calculated columns in `dataset.fields`. Use the same typed draft in Cloud and Enterprise. The server checks types, including zero and false. Cloud uses tagged defaults in field actions. On the verified Enterprise 26.10 contract the server puts parameter defaults in `result_schema`. For templated SQL it enables the template before the source is checked, turns off automatic field generation and disables the default preview. It checks the full set of authored fields before creation. Do not build either request by hand. After saving, compare each GUID, cast, default, constraint and source permission with the requested values.

An eventual `valid` response cannot confirm that every source probe succeeded. If authorized diagnostics are available, check the first schema query for unresolved placeholders or date parsing errors and verify that field titles are unique. Keep the SQL and parameter values private. A separate bounded preview can confirm the data for a chosen date and period.

Enable `template_enabled` on the Dataset and on each parameter used by an authorized SQL source. Leave other fields out of source substitution. The typed draft supports two forms.

- A native `date` takes an actual calendar date in `YYYY-MM-DD` format, without `value_constraint`. For example, `2024-02-29` is valid. A timestamp, an incomplete date or a date that does not exist fails validation. Keep the date typed when changing the reporting day.
- A `string` takes an anchored list such as `^(full|day|week)$`. Each literal uses ASCII letters, digits or underscores. Include the default. Never pass free text, interpolate user SQL or widen an existing pattern.

These limits apply to typed creation. [DataLens source parameters](https://yandex.cloud/ru-kz/docs/datalens/dataset/parametrization) also depend on the connection and installation. For an existing list containing Cyrillic letters or spaces, keep the provider's native `snapshot.dataset` and complete `result_schema`. Preserve the exact pattern, defaults, identifiers, SQL and row policies. Read the requested revision and compare it after the change. Do not transliterate values or remove restrictions to make a typed draft pass. When a compatible snapshot is unavailable, report that limit before writing.

This synthetic draft returns the received code and date so you can detect a lost override. Its one-row result checks routing only. Run `dl_editor_validate(drafts=[dataset_draft])` without a destination. Prepare the separate Dashboard request with `dl_editor_validate(drafts=[dashboard_draft], destination={"workbook_id":"verified-id"}, output_dir="private-directory")` using a verified workbook and an absolute private directory. Neither static check executes a source query.

```json
{
  "object_type": "dataset",
  "client_ref": "window-data",
  "name": "Period totals",
  "dataset": {
    "connection_id": "existing-connection-id",
    "template_enabled": true,
    "parameters": [
      {
        "name": "window_code",
        "guid": "window_code",
        "type": "string",
        "default": "full",
        "template_enabled": true,
        "value_constraint": {
          "type": "regex",
          "pattern": "^(full|day|week|month|quarter|ytd|year)$"
        }
      },
      {
        "name": "as_of",
        "guid": "as_of",
        "type": "date",
        "default": "2024-02-29",
        "template_enabled": true
      }
    ],
    "source": {
      "alias": "Totals",
      "source_type": "CH_SUBSELECT",
      "parameters": {
        "manual": true,
        "subsql": "SELECT '{{window_code}}' AS period_name, toDate('{{as_of}}') AS report_day, 1 AS amount"
      }
    },
    "fields": [
      {
        "guid": "window-label",
        "title": "Period",
        "kind": "dimension",
        "source": "period_name"
      },
      {
        "guid": "report-day",
        "title": "Report day",
        "kind": "dimension",
        "source": "report_day"
      },
      {
        "guid": "amount",
        "title": "Amount",
        "kind": "measure",
        "source": "amount",
        "aggregation": "sum"
      }
    ]
  }
}
```

Check [each widget view](../../datalens-dashboard/references/composition.md#parameters-in-a-group-of-charts) on the actual report. Change only the date, then only the period code, then both. Reset each control and wait for all consumers. Verify that the source receives the intended date and code and applies the expected date bounds. Compare zero, null and no matching rows separately. A successful save or a smaller query result cannot prove that a scan became cheaper. For an existing snapshot compare the native default, `template_enabled` flags, `value_constraint`, source query and `rls2` before and after a narrow edit.

## Current source readiness

A valid Dataset can still fail when a chart executes its SQL. For a ClickHouse subquery, review `sql_multiple_join_using` at `dataset/source/parameters/subsql` in a typed draft or `dataset/sources/<index>/parameters/subsql` in saved state. Follow [the synthetic join control](../../datalens-sql/references/results.md#control-with-a-two-column-key). Keep identifiers, field mappings, workbook, both revisions, row policies and parameter types intact. Verify the same filters against a bounded preview. Preserve the existing chart technology.

Source specialization has three separate costs: requests declared by the chart, physical Dataset SQL work, and Prepare work after loading. Returning fewer fields does not prove fewer physical scans or removed joins/CTEs. Use the actual request/SQL and available read-only plan/metrics; never assume universal CTE materialization. Preserve date/filter/sort fields even when they are not returning columns. Non-additive KPI totals need source aggregation without an accidental daily grain; distinct actor windows need their union, and ratio/Apdex measures need correct weights and denominators. Keep global daily denominators independent of team selection/top-N. A narrow recent-detail query retains its ordering/tie-breaker and exact requested limit. Do not change connections, credentials, RLS, physical DWH objects or share a result cache across users as an optimization shortcut. Existing Editor consumers may use [explicit Dataset query bindings](../../datalens-editor/references/editor-authoring.md#explicit-dataset-query-needs); preserve Wizard technology for native consumers.

For upstream-dependent metrics, establish the contract in the connection actually used by the target. A repository column, merge, release promotion or green CI is implementation evidence, not proof of a changed physical source. Use addressed metadata and a small real query; report a missing query capability or denied access as unverified, not as an absent field.

| Evidence | Establish before depending on it |
| --- | --- |
| Physical source and connection | Current connection identity and source/query used by the Dataset or direct-source Editor |
| Fields | Physical names/types, current Dataset GUIDs and formulas, scalar versus array, business key versus display label |
| Freshness and missingness | Actual data dates/load timestamp and expected NULL, empty arrays, historical gaps and unresolved keys |
| Grain and units | Row key, booking/entity versus day or allocation, duration unit and aggregation; compare the requested totals |
| Filter binding | Exact bound field/parameter, selected values and NULL behavior; check totals before/after and affected UI |

For booking format and Insight-style driver dimensions, inspect their actual values and relationship to customers/teams. A multi-select label, user picker and object identifier can be different fields despite similar names. Resolve IDs through the declared key relationship; never pair two arrays by incidental order. Do not explode arrays or add many-to-many joins that duplicate hours or booking counts. Check the grain before/after the join or filter, including an actual NULL/empty case when available; name coverage gaps when no such case exists. A materially different metric definition, such as allocating one booking's hours among multiple drivers, requires the business rule rather than a cosmetic patch.

If only part of the source is ready, complete independent authorized UI/metadata changes and identify each dependent item and the evidence needed to unblock it. Do not substitute invented zeros, a temporary Dataset or another source with different semantics. Retain upstream errors as errors; a valid empty query is different from a missing source or an invalid KPI. The ready subset does not complete the whole request.

Before changing formula/source/grouping, apply the [affected metric check](../../datalens-dashboard/references/decision-quality.md#affected-metric-check). Preserve source-computed weighted/distinct totals and the agreed denominator; a metadata-only patch stays on the narrow path.

Dataset reads honor saved/published and exact historical revision. Save remains the default. Explicit `dl_object_update(delivery_mode="publish")` publishes new content as a new revision; `dl_object_publish` cannot promote an existing Dataset revision. Source metadata refresh uses `dl_dataset_validate(provider=true, refresh_source_ids=[...], include_provider_state=true)` without saving. Inspect preserved GUIDs/formulas/avatars, save the validated state with the observed expected revision, then run the affected query/preview. Report actual connector settings and source errors; do not change global connector settings to hide an upstream defect.

## Choosing data evidence

Check the [active contract](../../datalens-inspect/references/installation-and-sdk.md#choose-the-active-contract) for `getDatasetData` separately from `getDataset` and `getChartData`. Read `method_check.revision_selectors` and `workbook_id_supported`. With an empty selector list, `metadata_revision` can identify the field schema while `revision_selection=provider_default` leaves the query revision unproven. Do not retry by omitting a requested selector. See [source diagnostics](../../datalens-inspect/references/direct-reads.md#distinguish-the-failing-layer).

Use `dl_dataset_preview` with the observed dataset ID and GUID columns. If supported, supply either `branch` (`saved` or `published`) or `revision_id` for a particular revision. Include `workbook_id` when required. Metadata and values must address the same revision. The adapter handles `revId` and `rev_id` per route. A saved or historical Cloud selection reads the source. Published and default reads can use an extract. Confirm its schema and refresh horizon before asserting freshness. When the installation omits revision selection, report that limitation. Use the supported default query only for what it can actually establish.

Order every paged query by selected GUIDs. For example, use `sort=[{"column":"date-guid","direction":"asc"}]` with a selected unique tie breaker in `tie_breaker_guids`. Offset requires ordering. Limit one page to 1–100000 rows, default 100. Avoid paginating over a changing source. Compare boundary keys, missing records and totals with an independent control. Equal counts cannot prove equal values.

## Layers and field assignments

Choose a [view for the comparison](../../datalens-dashboard/references/decision-quality.md#choosing-the-presentation) before assigning GUIDs. `dl_authoring_defaults().editor_templates` lists Editor presets. For a native chart, use `wizard.visualization` with the supported roles and check `dl_capabilities` on the active installation.

- For `combined_chart`, declare the shared `roles.x` and one to five layers. Each layer takes a single measure GUID in either `y` or `y2`, for example `{"type":"column","y":"actual"}`. Use one axis for comparable quantities. Check the period, unit, sort and filters on every layer. [Cloud](https://yandex.cloud/ru/docs/datalens/visualization-ref/combined-chart) and [Enterprise](https://datalens.ru/on-premises/docs/ru/visualization-ref/combined-chart.html) run the layers as separate queries. Verify the response, alignment and cost per layer where observable.
- In v3 bind `wizard.formats` by measure GUID for a combined chart's `y` and `y2`, or a map's size, color, label and tooltip measures. Read back the actual slot in each layer. Avoid assigning formats to unrelated fields, including filter-only references. Check both units on the axes and in tooltips. Keep time, amounts and volume on separate scales. Column layers in a combined chart cannot use coloring by measure.
- For `geolayer`, roles may be empty. Each layer needs one geometry field. Use `geopoint` for points, clusters and heatmaps, `polygon` for `geopolygon` and `polyline` for lines. Supply lists of GUIDs for `tooltips` and `labels`, for example `{"type":"geopoint","geopoint":"location","tooltips":["branch"]}`. Resolve the real geometry type and check a known location. A place name alone does not supply coordinates.
- Validate structure even while waiting for the Dataset. Once bound, verify field membership, type and layer order in the prepared request, then in saved and published readback as applicable. A successful local projection leaves the native UI, query execution and provider limits unverified.

On v3 a layer can refer to a chart-local `DIMENSION` with `data_type="geopoint"` and a formula such as `GEOPOINT(55.7, 37.6)`. Bind the local GUID in the layer. Check latitude and longitude order against a known location and verify the point count and total after filtering. A coordinate pair belongs to a dimension.

### Copy a Wizard chart on API v3

1. Read the exact source revision with `dl_object_get`. Keep the complete current Dataset schema in `dataset_fields`. Check the dataset ID and the GUIDs used in roles, filters and formulas. For an in-place edit, use the saved revision and a narrow patch.
2. For a map or combined chart copy each `layerSettings.id` to the matching `wizard.layers[].id`. Keep the original order and explicit names. Copy `visualization.selectedLayerId` to `wizard.selected_layer_id`. IDs must be unique. A new layer without an ID gets a stable ID from its definition and occurrence. Editing a definition can change that ID. The last layer is selected by default. The SDK names unnamed layers by position.
3. New charts use the current Dataset parameters. To reproduce an older chart on the same Dataset, copy its entire `data.sources` into `wizard.expected_sources`, preserving the order of `updates`, filters and the difference between an absent key and an empty list. For example, a chart with no bindings or filters can have `"expected_sources":{"datasetsIds":["dataset"]}`. Only use that form if the original actually has no bindings or filters.
4. Run `dl_editor_validate` with the destination and a private `output_dir`. Compare the prepared request with the source. The SDK still resolves the full schema. The plugin can omit an automatically added parameter binding only if the chart does not depend on it. It checks filters and formula dependencies and takes every retained value from the SDK. Unresolved dependencies or a changed default stop the transfer. Check the reported `/data/sources/...` path. Keep all Dataset fields, defaults and chart-local formulas intact.
5. For a native chart that the typed settings cannot express, review the complete v3 response snapshot, dataset references, custom defaults and destination rights. Use a `wizard_chart` draft with `snapshot` instead of `wizard` only for an authorized copy with verified references. Save once, read the returned revision and compare sources, layer order, IDs, selection and values. Publish only the verified saved revision when authorized. Repeat the comparison on the published revision. For an uncertain result use `dl_operation_reconcile` without repeating creation.

## Chart-local fields and styling

For a [window measure with parameter dates](window-date-parameters.md), check the condition and the window together. `window_date_parameter_unverified` is an advisory. Keep the formula intact and compare both branches and reset.

Place observed fields in top-level `dataset_fields` and chart calculations in `wizard.local_fields`. Each calculation has a unique chart GUID, title, formula, role (`type`) and `data_type`. Reference existing fields by their exact title in formulas and use GUIDs in roles. For example, given confirmed additive measures, a calculated unit price uses an aggregate ratio.

```json
{
  "guid": "local-price",
  "title": "Unit price",
  "formula": "IF([Units] = 0, NULL, [Net sales] / [Units])",
  "type": "MEASURE",
  "data_type": "float"
}
```

The compiler adds a field to the chart's source updates. It leaves the underlying dataset and file connection intact. Use `dl_editor_validate` with `destination.workbook_id` and a private `output_dir` for the serialized Wizard request. Inspect `prepared_request`, then verify the saved and published data. Local checks cannot execute a formula against the source. When changing datasets, replace source references in every affected section, including sort and filters. Keep unknown fields outside the edit.

- For accumulated totals, partition by the correct month or year and order by the business date. An expression such as `RSUM([Revenue] WITHIN [Month] ORDER BY [Date] ASC BEFORE FILTER BY [Date])` requires an actual month including the year in the grouping. Check the first visible row against the source when a range starts mid-month. Use a verified year partition or isolate one year explicitly. Keep dimension filters active.
- Assign `measure_colors` and `series_titles` by field GUID. The provider keys series colors by the displayed title. Check both in readback. When copying a chart, `expected_sources` preserves source bindings only. For `copy_palette_unverified`, match original `visualization.colors.settings.mountedColors` keys to displayed titles and pin each GUID before rebuilding. Compare the complete prepared body and published colors. Use `dimension_colors` for stable category identities, `indicator_style` for size and fixed color, and `column_styles` for hints or signed bars. A fixed color cannot indicate whether the value met a target. Test a confirmed threshold above, below and at the target.
- If lines overlap, use `measure_dashes` for two or more measures on a line chart. Assign every y and y2 GUID exactly once, for example `{"observed-guid":"Solid","target-guid":"Dash","baseline-guid":"Dot"}`. Use `dl_capabilities` with `visualization="line"` to check the supported choices. Verify the displayed titles in `shapes.settings.mountedShapes`, color bindings and legend symbols. Keep category splits and gradient color encodings separate.
- An axis with one assigned field can set `mode` to `continuous` for elapsed time or `discrete` for equally spaced observations. A discrete date uses the field's `format`. Verify both ends of the axis at 420 px and on a wide screen. Check short ranges, a single observation, long periods and filters that leave calendar gaps. Explain skipped days when using observation order. Use `labels_view` only with a supported orientation. Turning labels sideways can still clip the last date.
- Use `axis_settings` keyed by an assigned `x`, `y` or `y2` role. A numeric scale can set `title`, `precision`, `postfix` and increasing `limits`. For an already scaled percentage use `{"x":{"precision":1,"postfix":"%","limits":[0,100]}}`. Use `date_format` on a time axis. Check a filtered single point as well as the full range. Scale tick formatting must not round the underlying measures.

## Hidden rank filters

For a top ten by amount, first confirm the category grain and how to handle ties. [RANK_UNIQUE](https://yandex.cloud/en/docs/datalens/function-ref/RANK_UNIQUE) assigns different positions to equal amounts. If every category tied at the cutoff must appear, agree on a ranking rule that preserves ties.

This Cloud v3 and Enterprise 26.10 v3 example assumes a dimension with GUID `group` and a measure titled `Amount` with GUID `amount` and sum aggregation. Put the following settings inside `wizard` alongside the observed `dataset_id`.

```json
{
  "visualization": "bar",
  "roles": {"x": ["amount"], "y": ["group"], "labels": ["amount"]},
  "local_fields": [
    {"guid": "rank", "title": "Position", "type": "MEASURE", "data_type": "integer",
     "formula": "RANK_UNIQUE([Amount], \"desc\")"}
  ],
  "filters": [{"field_guid": "rank", "operation": "LT", "values": ["11"]}],
  "sort": [{"field_guid": "amount", "direction": "desc"}]
}
```

For a column chart, swap the two axes. To order by rank, set `sort` to `[{"field_guid":"rank","direction":"asc"}]`. Keep a hidden rank out of `roles.labels` and `formats`. If a rank is explicitly requested as a label, keep its formatting. When the sum is also chart-local, declare it before the rank.

The same distinction applies to a line, a table and an indicator. A field can filter rows without becoming a plotted value or a column. An indicator has no category order. Omit its `sort` and check that the filter still reaches the request. Check the grouping and window calculation against independent values before presenting a filtered KPI.

Check each `dl_editor_validate(drafts=[...])` item by `client_ref`. With current `dataset_fields`, a destination and an output directory, inspect `data.sources.updates`, `data.sources.filters`, `data.visualization.sort` and `data.visualization.labels` in its prepared request. Check the same fields after publication. Verify the returned categories and amounts separately, including a tie near tenth place, a smaller selection and a reset.

## Flat table totals

Before creating a Wizard `flat_table`, check `dl_capabilities(method="createWizardChart", refresh=true)` for the selected installation. Resolve each column, color and sort GUID against Dataset readback or `wizard.local_fields`. A numeric identifier can be a dimension. A date used only as a filter does not group rows.

Keep filter and sort references even when they are absent from the displayed columns. For example, a table grouped by store can show revenue and use order count only as a filter. Use `wizard.formats` for measures in `roles.columns` or `roles.colors` and `wizard.column_titles` for columns. If a measure only filters or sorts the table, omit its formatting and title. Verify the filter and sort in the saved chart.

- On the verified Enterprise 26.10 v3 create contract, a table with only confirmed `MEASURE` fields and no grouping defaults to `wizard.table.totals=false`. A second total can repeat the same row and cause another source query. Pagination, bars and frozen columns do not establish grouping.
- An explicit boolean wins. A configured `table.total_position` in the presentation, project or user profile takes precedence over the family default. Review `flat_table_totals_redundant` before retaining an explicit total on a single aggregate row. Preserve deliberate totals and existing charts.
- A grouping dimension keeps the configured table behavior. For `flat_table_totals_unverified`, read the missing field roles by GUID. Do not infer a measure from a numeric type, a formula or a short result. For a confirmed single aggregate row that needs no separate total, set `wizard.table.totals=false`. Pivot subtotals have their own settings.

### When a filter changes the total

On Enterprise 26.10 a saved `totals="on"` can still yield only detail rows. Inspect the **complete** `dl_chart_data` result with the widget parameters. Check `statistics.tables` and the actual total row. For a truncated tool response, use the private artifact. A complete response can still contain just one page. A second SQL statement alone cannot establish that the total is visible.

First check the page boundary. The `flat_table_totals_pagination` warning flags an explicit request for a paged total. Use the effective page size `p`. Test `p−1`, `p`, `p+1` and `2p` groups on an isolated copy. For 50 groups per page, check the first page with 49 groups. With 51, check the second page for the total over all 51 groups. With 50 or 100, the last full page can lack a total and the next can be empty. Verify the return to the last data row and to page one. Compare with the same groups on a single larger page and an independent calculation over the full population. Preserve the requested page size on the original.

If a total must remain visible, offer a separate summary for the entire filtered population. Verify its source grain, access rules, parameters and response to selection and reset. Recompute ratios from their components. Do not sum the displayed page or silently add a second query.

For `flat_table_totals_measure_filter`, compare the same data with and without the measure filter on a page large enough to leave a free row. A filter such as `COUNT([Group]) > 0` can suppress the second result even when all displayed groups pass the filter and pagination is off. Verify the rendered total separately.

For `flat_table_calculated_null_filter`, check nulls and empty strings separately. An `ISNOTNULL` filter on a calculated dimension can leave an unassigned group. Test a control without that filter on an isolated copy. Predict each measure at its original grain, including rows contributed only by a separate source. Compare the detail rows and the total before filtering, after filtering and after reset. Report missing or changed totals even if validation succeeds.

For example, events of 30 and 20 in named groups and 5 without a group sum to 55. A separate target of 180 without that breakdown belongs to the overall total. Filtering to named groups can leave 50 and no target. If the intended population includes unassigned rows, preserve the original expression as a separate field and test a display label such as `IFNULL([Original group], "Unassigned")`. Check for collisions with real labels. Never substitute a dimension filter, fallback label or zero for a measure filter or missing total without proving equivalence for the required population.

For example, two measures in `roles.columns` can show actual and planned amounts in one row. Add a site dimension and the same measures now have a row per site. Check the intended population and the aggregation of each measure before showing a grand total. A ratio may require a separate calculation.

With current `dataset_fields`, inspect the request prepared by `dl_editor_validate` using `drafts`, `destination` and `output_dir`. Check `data.visualization.chartSettings.totals` for `"off"` or `"on"`. After an authorized save and publication, read both revisions with `dl_object_get`. Verify the published setting, column order, row values and any total against a same-grain control. Compare [default and widget timings](../../datalens-inspect/references/direct-reads.md#chart-timing-by-parameter-set) separately.

## Series and legends

For `bar` and `bar_100p`, count measures on `x`. For `column`, `column_100p`, `line`, `area` and `area_100p`, count measures on `y` and include `y2` where supported. Fields repeated in `labels` add no series. In this horizontal Wizard example, one category field on `y` groups two measures.

```json
{
  "visualization": "bar",
  "roles": {"x": ["actual", "target"], "y": ["category"], "labels": ["actual", "target"]},
  "measure_colors": {"actual": "#4E86CC", "target": "#C560A3"},
  "legend": "show"
}
```

Replace the example GUIDs with verified fields from the dataset. Check the units and grain of actual and target before comparing them. Keep a key for multiple measures, a category in `colors` or `shapes`, or a gradient scale. For a category split, bind its dimension to `roles.colors` and use `dimension_colors` for fixed category colors. Keep `measure_colors` for series keyed by measure. A single measure with plain labels usually needs no legend. `legend_redundant` is advisory. Preserve explicit settings, including a separate shared legend.

In the prepared v3 request and saved chart check `chartSettings.legendMode`, the fields on each axis, displayed titles and color assignments. In the published view check all series, filter to one category and reset. Verify that colors stay attached to the same measures. For an expressly requested QL chart inspect its own `extraSettings.legendMode` and the measure placeholder. Check the active contract before any write.

### Compare measures and stages in Wizard v3

For one category and several measures on a single bar or column axis, the builder places the measures side by side. Check the category followed by `Measure Names` in the prepared axis. Use `bar_mode="stacked"` for additive parts of a whole. Grouping excludes a separate color split, overlap and stack totals. A normalized stack needs a verified denominator. Check the displayed labels against a hand-calculated share. With a category split the builder leaves implicit labels off unless a profile enables them. Set `presentation.labels.visible=false` on the chart when the amounts obscure the shares or lines cross.

When a chart compares several measures, `chartSettings.tooltipSum` defaults to `"off"` where supported. Enable `tooltip_sum="on"` only for an interpretable sum. A useful hover on actual and plan gives both numbers. Check a crossing, a missing observation and the last period.

For a funnel with one measure per stage, supply `roles.measures` in process order, for example `["ordered","shipped","accepted"]`. Omit the dimension and map `measure_colors` by GUID. In the prepared and published chart verify `Measure Names` in dimensions, the displayed stage titles in the color map and `Measure Values` for shared labels. For a long-format dataset keep its real stage dimension and a single measure. Check stage names, order, values and units in the widget even when the data response is correct.

For shared `Measure Values` labels in a funnel or series chart, `point_label_precision=0` rounds just the label. Keep measure precision in `formats` or `presentation.labels.precision`.

For indicators, `indicator_style.color` takes precedence over the color bound to the measure by `presentation.color_plan`. The advisory `indicator_contrast_low` reports both calculated ratios on the reference backgrounds `#FFFFFF` and `#343535` and identifies which falls below 3:1 for large text before rounding. It does not inspect the open theme. Check the rendered number in both themes and keep the chosen color unless the user requests a change.

For a new large indicator, omit custom ink or use a null assignment in the [shared color plan](../../datalens-dashboard/references/decision-quality.md#shared-color-plan). For `mark_contrast_low` inspect the suggested hue, then check adjacent marks and their labels. Preserve requested colors. On Cloud, check small comparison labels against the actual badge background. Verify support first. Enterprise 26.10 lacks `metricComparison`.

For a native table, prefer a plain value when a bar would run under small text. With a separate numeric column already visible, a bar column can use `column_styles.<measure GUID>.bars={"color":"#4E86CC","show_labels":false}`. The default is true. Confirm `barsSettings.showLabels`, units, sort and export in readback and in the view. For `table_bar_contrast_low`, check the bar against the row, then the number against the filled and unfilled parts of the cell. The estimate assumes an opaque bar and text at 85% opacity.

## Native visualization settings

For Wizard recipes bind `metric.number_kind` to `count`, `volume` or `unit_price` when known. Their default native precision is 0, 0 and 2 respectively. For a fraction use `metric.value_scale="fraction"` with native percentage formatting. For numbers already expressed as percentages use `"percent"` with a percent postfix. Check 0.8 and 80 independently. Both should display 80%. For `percent_scale_review` check the input before any formatter. A local formula ending in `* 100` can multiply the share twice when combined with `format="percent"`. Review explicit `native.formats` first. Wizard precision is fixed per format. Preserve hand-tuned formats and choose enough digits to reveal a material difference. See [metric examples](../../datalens-editor/references/metric-examples.md) for comparison arithmetic.

For a single metric without a comparison, omit comparison settings. If an earlier save reported only a missing empty `metricComparison`, run `dl_operation_reconcile` with the original operation ID. On Enterprise v3 the server checks whether the schema omits this section and compares all other requested content and the revision. Never recreate the chart to clear a receipt. A lost measure or configured comparison still needs investigation.

Check `dl_capabilities(visualization="indicator")` or the exact family and the observed edition. Put native options on `wizard` in a typed draft. Preserve its actual `dataset_fields`. The following indicator compares a measure with the previous week.

```json
{
  "metricComparison": {
    "settings": {
      "dateField": {"guid": "date-guid", "datasetId": "dataset"},
      "period": "week", "comparisonType": "previous", "valueMode": "relative",
      "position": "bottom", "labelMode": "auto", "background": false, "arrow": true
    }
  },
  "direction": "lower_is_better"
}
```

### Seven days or a calendar week

For an existing indicator call `dl_capabilities(method="updateWizardChart", visualization="indicator", include_features=true)`. For a new one use `createWizardChart`. The input name `indicator` corresponds to `visualization.type="metric"`. Check that the exact operation is available and that its features and the metric settings include `metricComparison`. Confirm `days`, `previous` and the intended value mode. Check the method schema when a setting is unclear. A successful create cannot establish support for an update.

For two adjacent seven-day windows use `period="days"` with `days=7`. A previous calendar week uses `period="week"` without `days`. Here is the `wizard` fragment for the absolute change in a duration where a decrease is favorable. Replace the date GUID and dataset ID with the verified binding.

```json
{
  "metricComparison": {
    "settings": {
      "dateField": {"guid": "date-guid", "datasetId": "synthetic-dataset"},
      "period": "days", "days": 7, "comparisonType": "previous", "valueMode": "absolute"
    }
  },
  "direction": "lower_is_better"
}
```

Confirm the last complete business day, time zone and filter range. For an inclusive current window of 8–14 December, compare 1–7 December at the same grain. Check both values independently. A fall from 12 to 9 minutes is a change of −3 minutes. A missing prior period has no delta. For relative change, handle a zero denominator separately. Verify the selected and reset states on the dashboard. If the installation lacks a requested setting, preserve the existing chart and report the limitation.

### Other settings

- For bars and columns, including normalized charts, `group_padding` sets the space between categories and `bar_padding` separates bars within one category. Each accepts `"auto"` or a percentage from 0 to 100. For example, `{"group_padding":24,"bar_padding":4}` makes the categories easier to distinguish. Manual spacing can remove the maximum bar width. Check a single remaining category after filtering, then reset. In native `chartSettings.barSettings` the names are `groupPadding` and `barPadding`. Preserve the existing grouping, overlap and totals.
- For [individual line markers and links](context-and-categories.md#highlight-one-line), verify the nested marker contract and the viewing context. The size shown in the Cloud interface and the API radius have different scales. Check the saved result at the intended width.
- Require a real date or datetime. Match day, week, month, quarter, year or a positive count of days to the requested window. Check previous, to-date or rolling semantics. A second `items` measure needs a legitimate aggregation. For text labels supply `labelText`. Verify direction, positive and negative colors, relative versus absolute delta, the absence of prior values and available space in narrow cards.
- For a comparison with the same weekday last week, check `dl_capabilities(visualization="indicator", refresh=true)` on the active installation. Use `today-week-ago` or `yesterday-week-ago` only when listed under `visualization.settings["metricComparison.settings.comparisonType"]` and only with `period="day"`. For a selected historical week, compare the requested date ranges directly. Confirm the business date and data cutoff before saying “today”.
- For an area chart, first check `colors.settings.fill.type` in the selected visualization's settings. A typed draft can use `area_fill={"type":"solid","opacity":35}` on a supported area, normalized area or combined-chart area layer. Opacity is a percentage from 0 to 100. Check overlap with the actual palette. Leave fill unset if the contract lacks it.
- For ordinary lines, bars, columns and areas, Wizard and Editor use the same default hues for a shared set of measure keys. Supply the same GUIDs and a complete project color plan to keep colors stable across different selections. Pin planned and actual values separately from success and failure. Check labels when many series share the available colors.
- Use `line_settings` for `shapes.settings` with `lineWidth`, `linecap`, `linejoin` and `interpolation` (linear, step or monotone). Preserve historical `commonLineSettings` unless changing the line. Assign `gradient` with verified minimum, maximum and palette to map Measure Values to color across comparable panels. Keep a category color dimension separate.
- Check `shapes.settings.markers` in `dl_capabilities` before setting `line_settings.markers`. A small `{"shape":"circle","radius":3,"fillColor":"line"}` can make sparse observations easier to locate. For dense series, omit markers or use `shape="none"` when hiding dots is intended. Other shapes include diamond, square, triangle and triangle-down. The radius accepts 1 to 30 pixels and borderWidth accepts 0 to 12. Leave inherited colors intact unless contrast calls for a different borderColor or fillColor. Check the saved chart and tooltip at actual display size.
- Verify multi-measure labels on a date with distinct values. Compare both series with `dl_chart_data` and the rendered chart. New drafts automatically bind shared labels to `Measure Values`. The first measure alone can repeat on other lines if you set several ordinary label fields. Preserve an intentional custom label.
- For ordinary bars and columns the typed builder accepts `labels_position="auto"` and omits the property. When editing an existing v3 chart, check `dl_capabilities(visualization=...)`. The native `labels.settings.labelsPosition` field accepts `inside` or `outside` where supported. Verify the proposed change with `dl_object_diff`. Preserve existing label settings outside the edit.
- When values overlap, check support for `labels.settings.labelsDisplayMode="selective"`. Pick distinct `labelsSelectionRules` from `first`, `last`, `min` and `max`. Use `overlap="off"` and verify labels after filtering. Remove the selection rules for `all`.
- Use `stack_totals="on"` for additive absolute stacks only, including supported combo layers. It emits `labels.settings.totals`. Omit redundant 100% totals. Compare plan and actual using `bar_overlap={"enabled":true,"width":67,"opacity":20}` for `chartSettings.barSettings.overlap`. Check the background, order and units. Use `legendPosition` (auto, top, bottom, left or right) for several series. A single series rarely needs a legend.
- Validate actual SDK serialization and readback. If an option is missing in the active contract, report the affected setting and preserve the existing technology. QL needs its own evidence for legend position. Use SQL, Prometheus or Monium QL only on direct request. Check `createQLChart` or `updateQLChart` independently of `getQLChart`. On API v2 also check the corresponding Wizard write. If the provider disables the command, report the limitation and preserve the existing chart technology. For Monium use the supported query route without a dataset. Check connection mode, permitted dialect and source rights before any direct query. A dashboard filter alone is never RLS.

## Analytical checks

Before a formula change record the active installation and source, environment, one row's meaning, unique key, business time zone, horizon, units, filters, numerator, denominator, null rules, aggregation, comparison, extract and row security. Trace one metric through KPI, trend and detail on identical selections. Compare real values with `dl_chart_data`. Give each metric a consistent definition and apply approved exclusions to every consumer.

- Keep entities distinct from child events and issues. Check joins for fan-out. Count distinct across the union of overlapping groups. Never sum distinct subtotals or average ratios, averages, medians and quantiles blindly. Unit cost is the ratio of appropriate sums. Keep the global denominator when filtering only visible categories. Reconcile normalized shares against the correct whole.
- Separate currencies and distinguish original price, prepayment, actual payment, refund and funding. Determine status from confirmed rules. Keep unknown and unmatched rows visible. Separate current state, state at a date, time in repeated status intervals and historical membership. Use the real work calendar for working time. Do not conflate elapsed days, working hours and person-days.
- Date limit, actuals, remaining amount, elapsed period and usage against the same source horizon. Keep overall and category budgets distinct. Never sum a repeated limit. Calculate daily pace and the explicitly labeled scenario separately. With complete data a month-end projection must match actuals. Use documented coefficient and horizon selectors without modifying inputs. Do not infer monetary impact from a generic error rate.
- Keep null, a true zero, an empty period, unavailable fields, missing table, denied access, stale extract, failed execution, provider limit and unsupported evidence distinct. For methodology, describe source fields separately from calculations. Explain formula, exclusions, history, parameters and limitations per complex column. For status blocks show source purpose, relevant dates and actual freshness. Make each consequential issue traceable to an affected record without duplicate alerts.
- In a pivot distinguish hierarchy expansion from drill-down. Use linked views if needed, sort dates chronologically and reconcile right and bottom totals at the real source grain. Compute independent non-additive totals, avoid counting parent and child rows together and check cell limits and export. Use `AMONG` for window totals only if the installed engine and required partition support it. For context parameters verify `_sys.user_language`, `_sys.user_timezone` and `_sys.today` on the selected connector and version before using them in SQL or a calculated field.

## Source design and performance

Reuse a compatible connection and dataset. Keep shared formulas in the dataset and local presentation calculations near their chart. Preserve physical fields required by dependencies. Check actual connector functions, field types and null semantics. Update obsolete workarounds when source defects are fixed. Verify affected joins and expressions again. With a missing source retain unaffected dataset properties and explain what cannot be validated.

Fetch an aggregate for a simple KPI, a series for a sparkline and a comparable prior window only when enabled. Avoid `SELECT *`. Restrict rows and columns early, inspect the generated engine SQL and real query count, check grouping and nested aggregates. Use exact distinct unless approximation is agreed. Verify the result on the selected engine with the chosen connection and user rights.

For repeated heavy ClickHouse queries follow the [datamart guide](https://yandex.cloud/ru/docs/datalens/cookbook/ch-datamart/). Measure BI workload and read volume first. Review connection limits, data types, sort keys against common predicates, projections and data-skipping indexes. Compare a view, pre-aggregated materialized view or dictionary lookup against freshness and join semantics. Filter before large joins, reduce the window partition where valid and profile again. Recommend source changes separately. A dashboard request never authorizes production DDL.

### Changes to connectors and datasets

Read the active connector with `dl_capabilities(connector_type=..., include_features=true)` and inspect each relevant operation. Verify source types in the selected installation. On Enterprise, StarRocks needs matching connection and dataset contracts for the requested table or subquery. Confirm the SQL level for a subquery. A release note by itself cannot establish availability.

A narrow change to a connection preserves unrelated parameters. Never return masked passwords or tokens in a patch. If the connection changed between reads, reconcile the actual settings first. For typed dataset creation, inspect missing or changed fields and provider validation errors before retrying. Check the saved material, dependencies, field GUIDs, calculations and source permissions before publication.

For Enterprise SQL drivers, unavailable sources, system parameters and Cloud connector credentials, use [edition-specific checks](../../datalens-maintenance/references/edition-checks.md).
