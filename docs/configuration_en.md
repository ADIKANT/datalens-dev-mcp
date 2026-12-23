# Select one connection

[Русский](configuration.md) · **English** · [Authentication](access_en.md)

Set `DATALENS_ENV_FILE` to an absolute protected file, for example `/secure/config/datalens-cloud.env` or `/secure/config/datalens-enterprise.env`. Give only the owner access. Set the edition and all its options together in this file. This isolates it from ambient DataLens variables intended for another installation.

With no explicit profile Cloud uses `${XDG_CONFIG_HOME:-~/.config}/datalens-dev-mcp/credentials.env` and process variables. An old, previously ignored API 1 value found only in the implicit Cloud file preserves effective v3 behavior with a warning. Use the reviewed numeric API version in an explicit file.

### Cloud

```dotenv
DATALENS_INSTALLATION=yacloud
DATALENS_API_BASE_URL=https://api.datalens.tech
DATALENS_API_VERSION=3
DATALENS_ORG_ID=<organization-id>
DATALENS_YC_PROFILE=<profile>
DATALENS_ENABLE_TOKEN_REFRESH_ON_401=true
```

### Enterprise

This example assumes the installation permits service account exchange. If it disables exchange for MCP, replace the `DATALENS_SERVICE_ACCOUNT_KEY_FILE` setting with `DATALENS_TOKEN` and an existing authorized API access token. You can [check the schema without credentials](access_en.md#check-the-schema-without-a-key).

```dotenv
DATALENS_INSTALLATION=enterprise
DATALENS_API_BASE_URL=https://analytics.example.com/datalens
DATALENS_API_VERSION=3
DATALENS_ENTERPRISE_VERSION=26.10.0
DATALENS_SERVICE_ACCOUNT_KEY_FILE=/secure/keys/datalens-sa.json
```

### Options

| Variable | Purpose |
|---|---|
| `DATALENS_IAM_TOKEN` | Cloud IAM token. Disable refresh for a static-only profile |
| `DATALENS_YC_BINARY`, `DATALENS_YC_IMPERSONATE_SERVICE_ACCOUNT_ID` | YC executable and authorized service account impersonation |
| `DATALENS_TOKEN` | Static Enterprise token, mutually exclusive with the key file |
| `DATALENS_ENTERPRISE_VERSION` | Optional numeric product version without a build suffix |
| `DATALENS_SCHEMA_URL` | Explicit same-origin HTTPS OpenAPI URL |
| `DATALENS_OPENAPI_FILE` | Local Swagger export of that installation and API version instead of a URL |
| `DATALENS_SQL_TIMEOUT_SEC` | Synchronous [SQL](../skills/datalens-sql/SKILL.md) timeout in seconds, 1–1800, default 120 |
| `DATALENS_SECRET_DIR` | For one-time embedding keys and [Airflow Git credentials](../skills/datalens-platform/references/resources.md#compute). Use an existing absolute 0700 directory owned by this account outside Git on a protected volume. Files are 0600 and contain the private key without application-level encryption |
| `DATALENS_CA_BUNDLE` | Trusted corporate PEM file. TLS verification remains enabled |
| `DATALENS_PRINCIPAL_ID`, `DATALENS_TENANT_ID` | Additional scope identifiers when known |
| `DATALENS_REQUEST_TIMEOUT_SEC`, `DATALENS_READ_BUDGET_SEC`, `DATALENS_READ_RETRIES` | Request timeout, read budget and retry count. Defaults are 30 s, 60 s and 2 |
| `DATALENS_OPERATION_BUDGET_SEC`, `DATALENS_MAX_RESPONSE_BYTES` | Write and verification budget (120 s) and response size bound (32 MiB) |
| `DATALENS_PLUGIN_ROOT` | Optional absolute active plugin path for manifest and skills digest checks |

Cloud uses `/3/json/` and `/json/`. Enterprise uses `/api/docs/swagger/3/json/` and `/api/docs/swagger/json/`. All routes retain the reverse proxy prefix. For the example installation a dashboard read uses `/datalens/rpc/getDashboard`. Observe `x-dl-api-stable-version` and `deprecation` through diagnostics. New versions require review before changing the pinned write version.

After switching reconnect only this MCP. Check `dl_server_info`, `dl_capabilities(refresh=true)` and `dl_auth_check`. Resume prior operations, drafts and delete previews only under the original scope. The [authoring profile](editor-authoring.md) is separate.
