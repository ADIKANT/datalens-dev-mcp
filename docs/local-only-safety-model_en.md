# Security boundaries of the local plugin

[Русский](local-only-safety-model.md) · [Configuration](configuration_en.md) · [Saving and recovery](safe-apply_en.md)

The stdio process runs locally. Object reads and writes contact the selected DataLens deployment. Reading data can trigger a source query. An S3 screenshot, workbook export and file transfer each have separate effects. Local execution alone does not imply offline operation.

Select one installation and a credential source valid for that deployment. Keep keys, environment files and certificates outside the repository. Never paste tokens into a chat, log, filter or public example. Use TLS verification with the appropriate CA. Reconnect DataLens MCP when switching connections. Do not reuse a receipt or deletion scope across deployments.

Match the effect to the user's explicit request. Chart styling never implies permission to change access, enable delivery, launch paid compute or mutate an upstream database. For deletion check current dependencies and the exact target set. For permissions and [administration](administration.md) use the corresponding preview.

Keep one-time secrets only in a prepared private directory and respect temporary URL expiry. If a response is lost inspect the original operation. Report only the outcomes that the authorized checks could establish.

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/local-only-safety-model_en.md)
