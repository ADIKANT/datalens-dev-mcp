# Where the installed plugin gets its behavior

One Python stdio server exposes a closed set of typed tools. The host selects the relevant instructions from the installed skills. The runtime uses package resources and the selected connection. A documentation checkout and a catalog of other dashboards are unnecessary.

| Responsibility | Maintained source |
|---|---|
| Instructions | [Domain skills](../../skills/) and [instruction ownership](runtime_instruction_model.md) |
| Public interface | [Server](../../src/datalens_dev_mcp/server.py) and [domain schemas](../../src/datalens_dev_mcp/schemas/) |
| Provider contract | [Normalized operations](../../src/datalens_dev_mcp/schemas/supported-operations.json), edition-specific schema files and [contract updates](../contract-updates.md) |
| Recipes | [Registry](../../src/datalens_dev_mcp/assets/recipes/registry.json) and [compilation](../../src/datalens_dev_mcp/authoring/recipes.py) |
| Results | Direct read and write services, scoped [receipts](../../src/datalens_dev_mcp/operation_store.py), provider readback and a separate browser check |

Do not introduce a generic RPC relay or a second task execution system. Extend the typed owner, tests and affected domain references together.

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/architecture/mcp_native_content_model.md)
