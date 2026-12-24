# Migrating older clients to direct domain tools

The installed package, the provider's Public API and the authoring profile each have their own version. Verify them separately with `dl_server_info`, `dl_capabilities` and `dl_authoring_defaults`. Use [configuration](configuration_en.md) to select one deployment. Configure an older API version only where a matching contract is available.

| Former integration | Current ownership |
|---|---|
| Task plan or named workflow | The caller identifies the project and selects [typed tools](tools_en.md) |
| Automatic chart routing | Preserve existing technology. Use Wizard for new standard charts, Editor for an explicit request or documented gap, QL by explicit request |
| Stored project identity | Read the exact target and scope from the active connection |
| Combined save and release | Review the object, save, verify, then publish the specific saved revision when requested |
| Task journal | Use the scoped operation ID for safe readback and recovery |

Refresh the client from `tools/list` and validate each input against its public schema. Re-read any queued request against the current target before changing the provider. Keep local settings and credentials outside the repository.

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/migration-v1-to-v2.md)
