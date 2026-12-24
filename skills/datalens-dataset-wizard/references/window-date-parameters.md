# Parameter dates in a window measure

This synthetic draft uses two date parameters to choose between the previous amount and the current amount. The condition runs in the same calculation as a window function. Check parameter typing at that execution stage even when the Dataset declares both parameters as dates.

## Reproduce the static check

Pass this draft to `dl_editor_validate` on the Enterprise 26.10 Wizard contract. The identifiers are synthetic. For a real chart, use the target's actual Dataset readback.

```json
{
  "object_type": "wizard_chart", "client_ref": "previous_amount", "name": "Previous amount",
  "dataset_fields": [
    {"guid": "day", "title": "Day", "type": "DIMENSION", "calc_mode": "direct", "source": "day",
     "data_type": "date", "cast": "date", "valid": true},
    {"guid": "amount", "title": "Amount", "type": "MEASURE", "calc_mode": "direct", "source": "amount",
     "data_type": "float", "cast": "float", "aggregation": "sum", "valid": true},
    {"guid": "start", "title": "Window start", "type": "DIMENSION", "calc_mode": "parameter",
     "data_type": "date", "cast": "date", "default_value": "2024-02-01", "valid": true},
    {"guid": "end", "title": "Window end", "type": "DIMENSION", "calc_mode": "parameter",
     "data_type": "date", "cast": "date", "default_value": "2024-02-29", "valid": true}
  ],
  "wizard": {
    "dataset_id": "daily", "visualization": "line", "roles": {"x": ["day"], "y": ["previous"]},
    "local_fields": [
      {"guid": "previous", "title": "Previous", "type": "MEASURE", "data_type": "float",
       "formula": "IF(DATETRUNC([Window start], \"month\") = DATETRUNC([Window end], \"month\"), LAG([Amount], 1 ORDER BY [Day]), [Amount])"}
    ]
  }
}
```

On the reviewed Enterprise v3 draft path, the measure stays valid. `window_date_parameter_unverified` points to its formula without copying it. The check looks for a consumed Wizard measure with [LAG](https://datalens.ru/on-premises/docs/ru/function-ref/LAG.html) and an IF test or CASE selector containing [DATETRUNC](https://datalens.ru/cloud/docs/en/datalens/function-ref/DATETRUNC). The first argument must directly name an unambiguous Dataset parameter of type date or one without type metadata.

Use the actual `dataset_fields`, including parameter metadata. A field reference in a role, filter, sort or another calculation can activate the measure. The check covers both functions in the same formula. Expressions split across helpers, other window functions and parameters missing from metadata need manual review. Explicit conversion suppresses this particular warning. It cannot prove execution.

## Identify the failing stage

1. Check the chart revision, the date parameters, the sort key and the filter scope. Verify the source aggregation at the same grain. A successful Dataset preview or static Wizard validation leaves window execution unverified.
2. On `getChartData` HTTP 427, [check the provider code](../../datalens-inspect/references/direct-reads.md#installation-and-data-evidence). For `ERR.CHARTS.DATA_FETCHING_ERROR`, use the matching error details in DataLens if authorized. Keep the cause open when only the outer code is available. Even if the UI shows `ERR.DS_API.DB.DB_OPERATIONAL_ERROR`, that class alone cannot identify a type mismatch.
3. Only if the details point to ambiguous date truncation in the window stage, compare a controlled version with an explicit date conversion, such as `DATETRUNC(DATE([Window start]), "month")`. Test both parameters. [DATE](https://datalens.ru/cloud/docs/ru/datalens/function-ref/DATE) can discard time information. Check time zone, day boundaries and connector support first. Preserve the original chart until the change is authorized and the results agree.
4. Compare the condition alone, the ordered window alone and the combined measure. Keep filters, partition, direction, offset and missing previous rows unchanged. A previous available row can differ from the previous calendar day.

## Independent value check

For this synthetic formula, keep the two daily rows fixed. Only the month comparison uses the parameters. Use ordered input amounts 7 and 5, with a gap between the dates. With the default February dates, expect a missing first value and 7 for the second row. Move the end into March and expect 7 and 5. Reset to February and verify the original pair. Also check an empty selection. When a real control changes the row set, recompute the expected result for each state.

Use a value-bearing query only when permitted. `timing_only=true` can report a failed read or latency. It cannot verify the numbers. Never include SQL, parameter values, raw errors or source details from the installation in a handoff.
