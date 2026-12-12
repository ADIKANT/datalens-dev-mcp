# Official sources and coverage

[Русский](sources.md) · [Tools](tools_en.md) · [Installation](installation.md)

Use the [Cloud OpenAPI](https://api.datalens.tech/json/) for Cloud and the selected instance's versioned Swagger or its private export for Enterprise. [On-Premises API access](https://datalens.ru/on-premises/docs/ru/operations/api-start.html), the [Enterprise changelog](https://datalens.ru/on-premises/docs/ru/changelog.html) and [official SDK](https://github.com/datalens-tech/datalens-sdk) help identify version differences.

## Documentation

| Area | Official page | Project use |
| --- | --- | --- |
| DataLens | [DataLens documentation](https://yandex.cloud/ru/docs/datalens/) | Terminology, object model, and user capabilities |
| Charts | [Wizard, QL, and Editor](https://yandex.cloud/ru/docs/datalens/concepts/chart/) | Technology and visualization selection |
| Public API | [API getting started](https://yandex.cloud/ru/docs/datalens/operations/api-start) | API URL, IAM token, organization ID, and request example |
| API methods | [DataLens API Reference](https://yandex.cloud/ru/docs/datalens/openapi-ref/) | Method names and request/response fields |
| Editor | [Editor tabs](https://yandex.cloud/ru/docs/datalens/charts/editor/tabs) | JavaScript Editor object structure |
| Editor runtime | [Editor methods](https://yandex.cloud/ru/docs/datalens/charts/editor/methods) | Validation of allowed `Editor.*` calls |
| HTML Pages | [HTML Pages](https://yandex.cloud/ru/docs/datalens/html-pages/), [API Reference](https://yandex.cloud/ru/docs/datalens/openapi-ref/) | Object model, versions, and create/get/update lifecycle |
| Standalone HTML sandbox | [`datalens-html-pages`](https://github.com/datalens-tech/datalens-skills/tree/main/skills/datalens-html-pages) | Sandbox/CSP, theme/lang, and parent-message protocols |
| Dashboards | [Dashboard model](https://yandex.cloud/ru/docs/datalens/concepts/dashboard/) | Tabs, widgets, selectors, relations, and layout |
| Workbooks | [Workbooks and collections](https://yandex.cloud/ru/docs/datalens/workbooks-collections/) | Object location and access control |
| Datasets | [Dataset documentation](https://yandex.cloud/ru/docs/datalens/dataset/) | Fields, relations, calculations, and data model |
| Connections | [Connections](https://yandex.cloud/ru/docs/datalens/concepts/connection/) | Connection types and confidential-setting boundaries |
| Access | [DataLens roles](https://yandex.cloud/ru/docs/datalens/security/roles) | Permissions for reading, editing, and publishing |
| Documentation license | [CC BY 4.0 in yandex-cloud/docs](https://github.com/yandex-cloud/docs/blob/master/LICENSE) | Attribution for adapted reference data |

## Verification

Check the [catalog](datalens/api_contract_coverage.md), [technical sources](source_provenance.md) and [update procedure](contract-updates.md). A method page and OpenAPI can change independently. Include schema-only operations and compare nested references. Keep exported installation files private.

Use `dl_server_info` and `dl_capabilities` to inspect compatibility and `dl_method_schema` for one provider method. Confirm account permissions and run only the authorized domain operation. Verify its outcome separately. See [chart technology](route-policy_en.md) and [saving and recovery](safe-apply_en.md).

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/sources_en.md)
