# Connection and dataset contracts

Inspect the selected edition through `dl_server_info`, `dl_capabilities` and `dl_method_schema`. Resolve the connector discriminator and its required fields for the intended method. Creation and a partial update have separate contracts. Keep password placeholders, absent fields and explicit nulls distinct. Do not send a masked secret back to a connector.

Read a new connection again and check any background operation before treating the connector as ready. Confirm supported source types, access mode, dialect, feature settings and permissions. Reuse an existing connection when it fits the authorized target. Use the appropriate QL workflow for Monium.

Read dataset metadata in the intended revision. Preserve physical field GUIDs, formulas, source parameters, aggregation, relations, existing fields outside the edit and provider extensions. Check the proposed dataset through `dl_dataset_validate`. Provider validation requires an explicit request and connector access. A proposed source refresh still requires a scoped save and readback to change the stored dataset.

Use [dataset and Wizard rules](../../skills/datalens-dataset-wizard/references/dataset-wizard-contracts.md) and [data verification](../data-validation.md). Confirm the connector from the installation's own contract. The SDK and Cloud catalogs alone cannot establish Enterprise support.

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/datalens/dataset_connection_official_notes.md)
