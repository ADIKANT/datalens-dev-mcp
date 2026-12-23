# Настройка одного подключения

**Русский** · [English](configuration_en.md) · [Авторизация](access.md)

Укажите в окружении процесса один `DATALENS_ENV_FILE` с абсолютным путем, например `/secure/config/datalens-cloud.env` либо `/secure/config/datalens-enterprise.env`. Храните каждый профиль отдельно с доступом только владельцу. В явном файле задайте редакцию и все значения этого профиля. Тогда фоновые переменные DataLens другой установки не применяются.

Без явного пути Cloud по умолчанию читает `${XDG_CONFIG_HOME:-~/.config}/datalens-dev-mcp/credentials.env` и переменные процесса. В старом автоматически найденном профиле Cloud ранее игнорируемое значение API 1 сохраняет фактическое поведение v3 с предупреждением. В явном файле выберите проверенный номер API.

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

Пример для установки, разрешающей обмен токена сервисного аккаунта. Если установка запрещает обмен через MCP, замените строку `DATALENS_SERVICE_ACCOUNT_KEY_FILE` на `DATALENS_TOKEN` с уже выданным токеном Public API. [Проверить контракт можно без учетных данных](access.md#как-проверить-схему-без-ключа).

```dotenv
DATALENS_INSTALLATION=enterprise
DATALENS_API_BASE_URL=https://analytics.example.com/datalens
DATALENS_API_VERSION=3
DATALENS_ENTERPRISE_VERSION=26.10.0
DATALENS_SERVICE_ACCOUNT_KEY_FILE=/secure/keys/datalens-sa.json
```

### Параметры

| Переменная | Назначение |
|---|---|
| `DATALENS_IAM_TOKEN` | Действующий IAM-токен Cloud. Для полностью статической настройки отключите обновление |
| `DATALENS_YC_BINARY`, `DATALENS_YC_IMPERSONATE_SERVICE_ACCOUNT_ID` | Путь к YC и разрешенная работа от имени сервисного аккаунта Cloud |
| `DATALENS_TOKEN` | Статический токен Enterprise. Исключает файл ключа |
| `DATALENS_ENTERPRISE_VERSION` | Необязательный числовой номер продукта для диагностики, без суффикса сборки |
| `DATALENS_SCHEMA_URL` | Явный HTTPS-адрес схемы на том же сервере |
| `DATALENS_OPENAPI_FILE` | Альтернатива URL для закрытого контура, локальный экспорт Swagger выбранной версии |
| `DATALENS_SQL_TIMEOUT_SEC` | От 1 до 1800 секунд, по умолчанию 120. Отдельное ожидание синхронного [SQL](sql.md) |
| `DATALENS_SECRET_DIR` | Для [ключей встраивания](administration.md) и [доступа к Git из Airflow](platform.md#вычисления). Закрытый каталог владельца вне Git с правами 0700. Файлы 0600 содержат ключ в открытом виде на локальном диске |
| `DATALENS_CA_BUNDLE` | Доверенный сертификат или набор сертификатов PEM для корпоративной сети. TLS остается включенным |
| `DATALENS_PRINCIPAL_ID`, `DATALENS_TENANT_ID` | Дополнительные значения для изоляции состояния при известной идентичности |
| `DATALENS_REQUEST_TIMEOUT_SEC`, `DATALENS_READ_BUDGET_SEC`, `DATALENS_READ_RETRIES` | Таймаут запроса, срок попыток чтения и число повторов. По умолчанию 30 с, 60 с и 2 |
| `DATALENS_OPERATION_BUDGET_SEC`, `DATALENS_MAX_RESPONSE_BYTES` | Бюджет записи с проверкой, по умолчанию 120 с, и ограничение ответа, по умолчанию 32 МиБ |
| `DATALENS_PLUGIN_ROOT` | Необязательный абсолютный путь к подключенному плагину для сверки манифеста и контрольной суммы skills |

Для Cloud используются `/3/json/` и `/json/`. Для Enterprise используются `/api/docs/swagger/3/json/` и `/api/docs/swagger/json/`. Префикс прокси сохраняется во всех маршрутах. Например, на сервере из примера запрос дашборда идет по пути `/datalens/rpc/getDashboard`. Проверяйте `x-dl-api-stable-version` и `deprecation` через диагностику. Автоматической смены версии записи нет.

После изменения профиля переподключите только этот MCP. Сверьте `dl_server_info`, `dl_capabilities(refresh=true)` и `dl_auth_check`. Продолжать ранее начатые операции, использовать черновики и подтверждения удаления можно только в исходной области. Настройки оформления версии 2 хранятся отдельно. См. [руководство](editor-authoring.md).
