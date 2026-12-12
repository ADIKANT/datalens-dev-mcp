# Connecting DataLens to Codex

[Русский](codex_setup.md) · [Installation](installation.md) · [Configuration](configuration_en.md)

1. Install a verified wheel in a dedicated environment. Keep the previous wheel and skill bundle for rollback. Make `datalens-dev-mcp` available to the MCP process.
2. Enable the existing plugin through its [manifest](../.codex-plugin/plugin.json). It provides eight domain skills and the [stdio configuration](../.mcp.json). Keep one DataLens MCP registration. A standalone server registration alone does not install skills.
3. Select one private profile through `DATALENS_ENV_FILE`. Use the Cloud organization and IAM for Cloud. For Enterprise set the deployment URL and one Enterprise credential source. Reconnect only DataLens MCP when switching profiles.
4. Start an ordinary task in the exact subproject. Inspect `dl_server_info` for the running and installed versions, build, SDK and skill agreement. Obtain `tools/list` and check names and arguments against the [tool reference](tools_en.md). If the process retains an earlier version, reconnect it before using the new features.
5. Check authentication with `dl_auth_check`, compatibility with `dl_capabilities` and access to an authorized object with `dl_object_get`. A successful read under one profile cannot prove access under another.

For offline verification use `scripts/installed_smoke.py` from the matching release. It checks the `site-packages` import, stdio startup and tool schemas. Record provider access and interactive acceptance separately.

[Diagnostics](access_en.md) · [Protocol](mcp/local_stdio_contract.md) · [Example arguments](datalens/api_examples.md)
