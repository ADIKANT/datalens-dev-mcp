# Access and diagnostics

[Русский](access.md) · **English** · [Profile examples](configuration_en.md)

Keep separate files outside the project. On POSIX use directory mode 700 and file mode 600. On Windows follow the [private file and ACL instructions](installation.md). Never put credentials in command arguments, MCP calls, chat, GitHub issues or artifacts.

## Command availability

Check the exact operation with `dl_capabilities`. When the provider marks it `provider_mcp_disabled`, the server stops before dispatch. For example, `getQLChart` can remain available while QL creation and updates are disabled. Check Wizard writes separately on API v2, and check upload and download links in Cloud. Do not retry a disabled command with different credentials.

## Cloud

Confirm [Public API access](https://yandex.cloud/en/docs/datalens/operations/api-start), organization, entry and source roles. Set `DATALENS_ORG_ID` and either `DATALENS_IAM_TOKEN` or an authorized YC CLI profile with `DATALENS_ENABLE_TOKEN_REFRESH_ON_401=true`. The existing profile can use an authorized service account or impersonation. The global profile stays unchanged. The client supplies `Authorization`, `x-dl-org-id` and the numeric API version.

Check access with `dl_auth_check`. Explicit `dl_auth_refresh` permits the system browser to complete a YC login. Use `allow_browser=false` for a noninteractive probe. The temporary credential stays inside the runtime.

## Enterprise

Use `DATALENS_INSTALLATION=enterprise`, the real API base including any proxy prefix and exactly one credential. Cloud organization and YC are unnecessary.

- With an authorized Public API access token, set `DATALENS_TOKEN` in the protected profile. MCP needs no separate private key in this mode. Replace an expired token and reconnect. A browser login does not authenticate the server.
- For service accounts use `DATALENS_SERVICE_ACCOUNT_KEY_FILE` pointing to the exported JSON. Required fields are `id`, `service_account_id` and `private_key`. Additional fields are supported. A locally signed PS256 JWT carries `kid`, `iss`, `iat` and a five-minute `exp`. The `exchangeServiceAccountToken` exchange normally issues a 15-minute access token. SDK and HTTP calls share a credential renewed 60 seconds early. The provider notices a rotated key on subsequent use.

The status `provider_mcp_disabled` on `exchangeServiceAccountToken` blocks direct MCP invocation. With `credential_provider_only=true`, the configured service account can obtain and renew its access token, as in the [official DataLens MCP sign-in test](https://github.com/datalens-tech/datalens-mcp/blob/b7c6ee4811b747dccd36653124342395a0f433b0/src/components/stdio/auth/__tests__/enterprise-auth-provider.test.ts#L266-L298). The credential provider keeps the key and token private. A changed exchange contract returns `schema_mismatch` before dispatch. Older installations can document the exchange separately from Swagger.

Run `dl_auth_check` to test the profile. After signing in, it requests one workbook from the list. An `enterprise_auth` failure occurs while obtaining the token. A `provider_response` failure on `getWorkbooksList` concerns the subsequent read. Successful sign-in leaves access to individual reports untested.

Check [Public API setup](https://datalens.ru/on-premises/docs/ru/operations/api-start.html), Swagger access and CA trust. Use a local Swagger export for a disconnected site. Installation contracts and licensing determine capability.

When Enterprise requires `workbookId` and `name`, create the object in a workbook. Check supported controls, settings and connectors against the installation schema. Check SQL access inside Editor separately from the availability of `runRawSqlQuery`.

### When the access probe stops before dispatch

`dl_auth_check` calls `getWorkbooksList` with `pageSize=1`. A compatibility failure with `dispatch_state=not_dispatched` leaves account permissions untested. Refreshing a token cannot fix a schema mismatch.

1. Run `dl_capabilities(method="getWorkbooksList", refresh=true)`. A verified document matches the selected API version. Check `operations[].availability` for the individual route.
2. For `not_available_in_installation`, check whether the selected Swagger includes the route. For `schema_mismatch`, inspect `compatibility.reason` and `compatibility.path`. A `type_changed` result at `/request_schema/properties/pageSize/type` identifies the page size type. The summary in `status.incompatibility_reasons` counts the first blocker per method.
3. Once the probe method is available, run `dl_auth_check`. After a healthy response, read the target workbook with `dl_object_get`. Check write rights separately.

### Check the schema without a key

For Enterprise v3, specify the API base with any proxy prefix. The first command reads Swagger from that installation. The second reads a local export without network access. Both skip the connection profile and credentials.

```text
datalens-dev-mcp check-compatibility --enterprise-url https://analytics.example.com/datalens getWorkbookEntries getConnection getDataset validateDataset getEditorChart getChartData
datalens-dev-mcp check-compatibility --enterprise-url https://analytics.example.com/datalens --openapi-file swagger.json createDataset updateDataset getPermissionsBulk
```

Check each selected method under `operations`. The summary separates recognized provider restrictions (`provider_disabled_operations`), unreviewed methods (`unreviewed_operations`) and contract mismatches (`incompatible_operations`). A compatible schema leaves account permissions untested.

To check Enterprise v3 extensions, append the required names after the file path, for example `updateSharedEntryAccessBindings runRawSqlQuery`. If the installation supports the first method and omits the second, the command reports `available` and `not_available_in_installation` and exits with code 1. A changed authorization scope yields `schema_mismatch`. The check never changes grants or runs SQL.

To use the active profile, run the following command in the MCP environment.

```text
datalens-dev-mcp check-compatibility getWorkbooksList getWorkbook createWorkbook createDataset getEditorChart createEditorChart updateEditorChart getDashboard createDashboard updateDashboard
```

The command reads only Swagger or the configured `DATALENS_OPENAPI_FILE`. It never requests a token or calls the named operations. With no arguments it checks `getWorkbooksList`. Exit code 0 means the selected methods are compatible, 1 means unavailable or incompatible, and 2 means invalid configuration or an unknown catalog name.

Under `compatibility_notes`, `enterprise_bearer` indicates a recognized installation Bearer scheme. With `catalog_scope_retained` the installation omitted `x-mcp-scope` and the catalog restrictions still apply. Share only the command output. Keep full Swagger, client logs, profile and key files local.

## Recovery

Check the active profile, clock, key validity, account and assigned seat first. HTTP 401 indicates an authentication problem. For 403 check roles on the API, entry and source. A 404 can mean a hidden entry, incorrect scope or missing path. Compare Swagger separately. On a revision or lock conflict read the saved object again. Respect the read budget and any `retry_after_sec` for 429.

On a lost write response retain the operation ID and use `dl_operation_reconcile` for receipted actions. Re-authentication never authorizes an uncertain retry. Keep the safe error code, stage, method and correlation IDs. Omit response bodies, signed URLs, SQL and credentials.
