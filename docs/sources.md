# Официальные источники и покрытие

[English](sources_en.md) · [Инструменты](tools.md) · [Установка](installation.md)

Для Cloud используйте [публичную спецификацию](https://api.datalens.tech/json/). Для Enterprise приоритет имеет Swagger выбранного экземпляра нужной версии или его закрытый экспорт. Уточняйте различия версий по [руководству On-Premises](https://datalens.ru/on-premises/docs/ru/operations/api-start.html), [истории релизов Enterprise](https://datalens.ru/on-premises/docs/ru/changelog.html) и [официальному SDK](https://github.com/datalens-tech/datalens-sdk).

## Документация

| Область | Официальная страница | Как используется |
| --- | --- | --- |
| DataLens | [Документация DataLens](https://yandex.cloud/ru/docs/datalens/) | Термины, модель объектов и пользовательские возможности |
| Чарты | [Wizard, QL и Editor](https://yandex.cloud/ru/docs/datalens/concepts/chart/) | Выбор технологии и типов визуализации |
| Public API | [Начало работы с API](https://yandex.cloud/ru/docs/datalens/operations/api-start) | Адрес API, IAM-токен, ID организации и пример запроса |
| Методы API | [DataLens API Reference](https://yandex.cloud/ru/docs/datalens/openapi-ref/) | Имена методов, поля запросов и ответов |
| Editor | [Вкладки Editor](https://yandex.cloud/ru/docs/datalens/charts/editor/tabs) | Состав JavaScript-объекта Editor |
| Editor runtime | [Методы Editor](https://yandex.cloud/ru/docs/datalens/charts/editor/methods) | Проверка разрешенных вызовов `Editor.*` |
| HTML Pages | [HTML-страницы](https://yandex.cloud/ru/docs/datalens/html-pages/), [API Reference](https://yandex.cloud/ru/docs/datalens/openapi-ref/) | Объект, версии и create/get/update lifecycle |
| Standalone HTML sandbox | [`datalens-html-pages`](https://github.com/datalens-tech/datalens-skills/tree/main/skills/datalens-html-pages) | Sandbox/CSP, theme/lang и parent message protocols |
| Дашборды | [Устройство дашборда](https://yandex.cloud/ru/docs/datalens/concepts/dashboard/) | Вкладки, виджеты, селекторы, связи и компоновка |
| Воркбуки | [Воркбуки и коллекции](https://yandex.cloud/ru/docs/datalens/workbooks-collections/) | Расположение объектов и управление доступом |
| Датасеты | [Документация по датасетам](https://yandex.cloud/ru/docs/datalens/dataset/) | Поля, связи, вычисления и модель данных |
| Подключения | [Подключения](https://yandex.cloud/ru/docs/datalens/concepts/connection/) | Типы подключений и границы конфиденциальных настроек |
| Доступ | [Роли DataLens](https://yandex.cloud/ru/docs/datalens/security/roles) | Права на чтение, изменение и публикацию объектов |
| Лицензия документации | [CC BY 4.0 в yandex-cloud/docs](https://github.com/yandex-cloud/docs/blob/master/LICENSE) | Атрибуция адаптированных справочных данных |

## Проверка

Сверьте [каталог](datalens/api_contract_coverage.md), [происхождение материалов](source_provenance.md) и [порядок обновления](contract-updates.md). Страница метода и OpenAPI могут измениться независимо. Учитывайте операции без отдельной страницы и отличия вложенных схем. Локальные экспорты установок оставляйте за пределами репозитория.

Проверьте совместимость через `dl_server_info` и `dl_capabilities`. Схему отдельного метода запросите через `dl_method_schema`. Подтвердите необходимые права и выполните только запрошенное доменное действие. Результат проверьте отдельно. См. [выбор технологии](route-policy.md) и [порядок сохранения](safe-apply.md).

[Предыдущая редакция для v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/sources.md)
