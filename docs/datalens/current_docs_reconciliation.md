# Comparing documentation to the active API

Maintain separate reference sets for Cloud and Enterprise. [The coverage report](api_contract_coverage.md) explains the pinned specifications, method counts and verification levels. [The comparison command](../contract-updates.md) checks page digests, route metadata, direct and transitive schema changes, compatibility and release drift.

1. Compare the complete machine-readable specification to the previous one. Include operations without a separate method page or provider scope.
2. Compare each edition's page inventory, API changes and product release notes. Resolve broken page anchors against the saved page. Review text changes for changes to permissions, limits, effects and meaning.
3. For Enterprise consult the instance's Swagger or its matching exported file. Keep SDK candidates and release-only features conditional on a compatible route and schema.
4. Map changes to an existing typed owner or add a reviewed domain contract. Classify effects and completion. Exercise successful and invalid requests, responses, permission failures and uncertain writes through public tools.
5. Rebuild normalized files, run drift checks, update guides and review the package. Keep full exports and installation data private.

For a live question, use `dl_capabilities` for the selected installation and `dl_method_schema` for the method. Check permissions separately. No provider write is required for discovery.

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/datalens/current_docs_reconciliation.md)
