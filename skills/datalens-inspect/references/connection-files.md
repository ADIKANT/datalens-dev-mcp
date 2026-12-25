# Cloud files and spreadsheets

Check the exact installation and import methods first. The imported file, each parsed source and a saved DataLens connection have separate identities. A ready import cannot establish that a connection was created or refreshed.

## Inspect an import

Use `dl_connection_file` with `action=status` and the observed `file_id`. Wait for `ready=true`, then list `sources`. File readiness may coexist with a failed sheet. Review the issue count and choose a source with `is_applicable=true` and `has_error=false`. Use `schema` to inspect types and available parsing settings. A `column_types` override by unique column name previews conversion through `updateFileSource`. It does not save a connection. Verify dates, decimal separators, identifiers with leading zeros and null handling. Check `valid` and `overrides_verified` when overrides are supplied. Rows are omitted by default. Request `sample_rows` only for authorized inspection of a valid source, up to 50.

## Start or reprocess

Use `dl_connection_file_preview` for the exact effect.

- `upload` takes a reviewed private CSV or XLSX file with `source_file` and its SHA-256. Confirm size, each sheet and absence of credentials before transfer. Signed form fields and URLs must remain private. An ambiguous upload must not be repeated.
- `google_sheet` takes a Google Sheets sharing URL. `yandex_document` takes one `public_link` or `private_path`. Private access requires a verified `connection_id` or a scoped `credential_handle`. Never put credentials in the tool request. Where locally provisioned, `DATALENS_SECRET_DIR/file-<handle>.json` must match the provider scope and the service, `gsheets` or `yadocs`.
- `refresh_google` and `refresh_yandex` take the reviewed source list. Retain source IDs, sheet IDs, titles and header choices. Preserve the distinction between numeric Google and string Yandex sheet IDs.
- `settings` changes one source. Supply `data_settings.first_line_is_header` and only supported delimiters or encodings. Poll `source_status` for that source until ready, then call `schema` again. Check the resulting column mapping, including any name changes.

On `dl_connection_file_apply` pass the unchanged `change`, `provider_scope`, `preview_digest`, a unique `operation_id` and `allow_import`. Upload also requires `allow_upload`. Follow `next_check` and inspect every returned file and source. A processing acknowledgment with `connection_saved=false` proves no persistence. Check the active `createConnection` or `updateConnection` schema independently. If the connector accepts only a URL or lacks source IDs, use its supported setup flow and read back the verified connection before continuing. Avoid inferring spreadsheet support in Enterprise from Cloud.
