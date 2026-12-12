# Access and diagnostics

[Русский](access.md) · **English** · [Profile examples](configuration_en.md)

Keep separate files outside the project with owner-only access (directory 700, files 600). Never put credentials in command arguments, MCP calls, chat, GitHub issues or artifacts.

## Cloud

Confirm [Public API access](https://yandex.cloud/en/docs/datalens/operations/api-start), organization, entry and source roles. Set `DATALENS_ORG_ID` and either `DATALENS_IAM_TOKEN` or an authorized YC CLI profile with `DATALENS_ENABLE_TOKEN_REFRESH_ON_401=true`. The existing profile can use an authorized service account or impersonation. The global profile stays unchanged. The client supplies `Authorization`, `x-dl-org-id` and the numeric API version.

Check access with `dl_auth_check`. Explicit `dl_auth_refresh` permits the system browser to complete a YC login. Use `allow_browser=false` for a noninteractive probe. The temporary credential stays inside the runtime.

## Enterprise

Use `DATALENS_INSTALLATION=enterprise`, the real API base including any proxy prefix and exactly one credential. Cloud organization and YC are unnecessary.

- Replace an expired static `DATALENS_TOKEN` in the protected profile and reconnect DataLens MCP.
- For service accounts use `DATALENS_SERVICE_ACCOUNT_KEY_FILE` pointing to the exported JSON. Required fields are `id`, `service_account_id` and `private_key`. Additional fields are supported. A locally signed PS256 JWT carries `kid`, `iss`, `iat` and a five-minute `exp`. The `exchangeServiceAccountToken` exchange normally issues a 15-minute access token. SDK and HTTP calls share a credential renewed 60 seconds early. The provider notices a rotated key on subsequent use.

Check [Public API setup](https://datalens.ru/on-premises/docs/ru/operations/api-start.html), Swagger access and CA trust. Use a local Swagger export for a disconnected site. Installation contracts and licensing determine capability.

## Recovery

Check the active profile, clock, key validity, account and assigned seat first. HTTP 401 indicates an authentication problem. For 403 check roles on the API, entry and source. A 404 can mean a hidden entry, incorrect scope or missing path. Compare Swagger separately. On a revision or lock conflict read the saved object again. Respect the read budget and any `retry_after_sec` for 429.

On a lost write response retain the operation ID and use `dl_operation_reconcile` for receipted actions. Re-authentication never authorizes an uncertain retry. Keep the safe error code, stage, method and correlation IDs. Omit response bodies, signed URLs, SQL and credentials.
