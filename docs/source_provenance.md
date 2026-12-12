# Происхождение справочных данных

[Карта источников](sources.md) · [Source map](sources_en.md) · [Уведомления о сторонних материалах](../THIRD_PARTY_NOTICES.md)

## Код и правила проекта

Исходный код и собственные правила проекта распространяются на условиях [Apache License 2.0](../LICENSE). Состав встроенных рецептов задаёт [реестр](../src/datalens_dev_mcp/assets/recipes/registry.json). Стандарт оформления использует общие правила, синтетические примеры и проверки.

## Документация и контракты

Страницы документации Cloud от YANDEX LLC обрабатываются с указанием источника и [лицензии CC BY 4.0](../LICENSES/CC-BY-4.0.txt). [Индекс](https://yandex.cloud/llms.txt) использовался для поиска документации. Материалы сокращены и нормализованы для проверки совместимости. Ссылки и контрольные суммы страниц находятся в индексах [Cloud](../src/datalens_dev_mcp/schemas/yacloud-pages.json) и [On-Premises](../src/datalens_dev_mcp/schemas/enterprise-pages.json).

Методы, типы и ограничения извлечены из спецификаций для совместимости с Public API. В [реестре операций](../src/datalens_dev_mcp/schemas/supported-operations.json) указаны источники и контрольные суммы. Для Enterprise используется также [официальный SDK](https://github.com/datalens-tech/datalens-sdk). При подключении приоритет имеет Swagger конкретной установки. Подробности приведены в [отчёте о покрытии](datalens/api_contract_coverage.md).

В репозиторий не входят полный архив страниц, снимки частных установок, файлы ключей и исходные ответы API. Сырые локальные экспорты предназначены для частной проверки. Порядок сравнения изменений приведён в [инструкции](contract-updates.md).

## Материалы DataLens Skills

Правила HTML-страниц учитывают [официальную инструкцию](https://github.com/datalens-tech/datalens-skills/tree/8fbb3aabac6b09d4c44f053fa63affea1dc386f7/skills/datalens-html-pages) о среде исполнения, теме, языке и переходах. Обработка API страниц определяется спецификацией. Источники адаптированных инструкций и состав изменений указаны в [описании происхождения](../skills/datalens-inspect/references/upstream-provenance.md).

[Предыдущая редакция для v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/source_provenance.md)
