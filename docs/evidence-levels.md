# What a verification result establishes

Use the evidence that matches the claim. A read-only task can verify data without saving anything. A successful write can leave rendering and source behavior unverified.

| Evidence | Scope |
|---|---|
| Source and synthetic contract tests | Local behavior with modeled requests and responses |
| Installed smoke | Observed build identity, package import, startup and public tool schemas |
| Installation discovery | Methods and schemas in the selected Swagger or reviewed export |
| Provider read | Specific object or result observed with current credentials |
| Save readback | Observed saved revision and fields in the authorized scope |
| Published readback | Observed published revision, checked independently of the saved revision |
| Data verification | Specific period, filters, revision, access and extract freshness |
| Screenshot | A single rendered state at the observed viewport |
| Browser review | Screens, interactions, scrolling, links and themes actually inspected |
| Controlled lifecycle | Authorized disposable target, all recorded effects, cleanup and preservation checks |

Record missing checks and inconclusive results explicitly. Keep synthetic, provider and host evidence distinct. See [data verification](data-validation.md), [visual acceptance](editor-authoring.md#composition-and-verification) and [controlled tests](public-autonomy-canary.md).
