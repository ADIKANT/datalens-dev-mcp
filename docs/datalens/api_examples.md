# Read-only MCP examples

Read the public input schema from `tools/list`. The following argument objects use synthetic IDs. Substitute confirmed IDs within the authorized scope.

### `dl_capabilities`

```json
{"method":"getChartData","refresh":true}
```

### `dl_method_schema`

```json
{"method":"getChartData","detail":true,"section":"response"}
```

### `dl_object_get`

```json
{"object_type":"report","object_id":"synthetic-report","branch":"saved","view":"summary"}
```

### `dl_dataset_preview`

```json
{
  "dataset_id": "synthetic-dataset",
  "branch": "saved",
  "columns": ["date-guid", "measure-guid"],
  "sort": [{"column": "date-guid", "direction": "asc"}],
  "limit": 100
}
```

### `dl_chart_data`

```json
{"chart_id":"synthetic-chart","branch":"published","params":{"region":["region-a"]}}
```

The last two calls can query a source. Confirm permissions, field identities and revision support first. Consult [data checks](../data-validation.md) and [the method catalog](api_methods_catalog.md).

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/datalens/api_examples.md)
