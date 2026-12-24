# Maintaining compatibility

Check upstream changes before each release. Use [contract comparison](contract-updates.md), update the affected domain owners and rerun [offline acceptance](testing.md). Keep a newly detected route unavailable for execution until the request, response, permissions, effects, completion rules and domain tests are reviewed.

The current [coverage report](datalens/api_contract_coverage.md) distinguishes published methods, implemented adapters and installation availability. Deployment-specific work includes qualifying new Enterprise Swagger variants, checking disabled features and verifying authoring behavior in the actual version. Retain existing compatible methods when an unrelated contract changes.

For visual work extend the [synthetic gallery](testing/golden_runtime_gallery.md) with targeted regressions. Use a separately authorized [controlled workspace](public-autonomy-canary.md) for end-to-end verification with cleanup. Record publication, data freshness and browser checks independently.
