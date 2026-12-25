# Инструменты MCP

**Русский** · [English](tools_en.md) · [Документация](README.md)

Используйте `tools/list` установленной версии для параметров и обязательных полей. Для выбора метода провайдера есть отдельный справочник. Универсального вызова произвольного RPC нет.

| Задача | Инструменты | Что проверить |
|---|---|---|
| Активное подключение | `dl_server_info`, `dl_auth_check`, `dl_auth_refresh` | Версия работающего процесса, способ входа и доступ к API |
| Поддержка функций | `dl_capabilities`, `dl_method_schema` | Редакция, версия, схема запроса и ответа, реализация и доступность |
| Инвентаризация | `dl_workbooks_list`, `dl_workbook_entries` | Полнота страниц и продолжение в той же области |
| Состояние объекта | `dl_object_get`, `dl_object_revisions`, `dl_object_relations`, `dl_dashboard_snapshot` | Полная ревизия, направление связей и продолжение по страницам |
| Датасеты | `dl_dataset_validate`, `dl_dataset_preview` | GUID, выбранная ревизия, устойчивый порядок и свежесть экстракта |
| Данные и снимки | `dl_chart_data`, `dl_screenshot` | Все таблицы, rawData, полнота результата и параметры отображения. Загрузка в S3 требует разрешения |
| Состояния дашборда | `dl_entry_state_get`, `dl_entry_state_create` | Соответствие хеша нужному объекту. Создание только по запросу |
| Подготовка | `dl_authoring_defaults`, `dl_compile_recipe`, `dl_editor_validate`, `dl_object_diff` | Локальные настройки и структура, адресные предупреждения, изменения относительно свежего чтения |
| Сохранение и выпуск | `dl_object_create`, `dl_object_update`, `dl_object_publish` | Чтение после записи. Публикация отдельно из проверенной сохраненной версии |
| Неизвестный исход | `dl_operation_get`, `dl_operation_reconcile` | Квитанция и фактический результат без повторной записи |
| Резервная копия и удаление | `dl_backup_export`, `dl_cleanup_preview`, `dl_cleanup_apply` | Полнота локальной копии, зависимости, точное подтверждение целей и проверка оставшихся объектов |
| Отчеты и страницы | `dl_html_page_preview`, `dl_object_diff`, `dl_object_update` | Временная ссылка по запросу. Для отчетов проверяйте ID слайда, элемента и вкладки |
| Каталог | `dl_tenant_details`, `dl_navigation`, `dl_collections` | Доступность папок, настройки установки, поиск, избранное, содержимое и родительская цепочка |
| Изменение структуры | `dl_container_preview`, `dl_container_apply`, `dl_entry_lock` | Точный состав, конфликты имен, наследуемые права и владение блокировкой |
| Перенос воркбуков | `dl_workbook_transfer_preview`, `dl_workbook_export`, `dl_workbook_import`, `dl_workbook_transfer_status` | [Порядок переноса и восстановления](workbook-transfer.md), состояние процесса, возможные пропуски, соответствие объектов и настроек |
| Права | `dl_access`, `dl_access_preview`, `dl_access_apply` | Прямые и наследуемые роли, получатель и риск потери доступа |
| Общие объекты | `dl_shared`, `dl_shared_preview`, `dl_shared_apply` | Исходный объект, получатель, ссылка и делегирование |
| Аудит | `dl_audit` | Разрешенный период, страницы, явное право на доступ к метаданным |
| Встраивание | `dl_embed`, `dl_embed_preview`, `dl_embed_apply`, `dl_embed_url` | Локальное хранение ключа, экспорт и защищенные параметры |
| Рассылки | `dl_subscription`, `dl_subscription_preview`, `dl_subscription_apply` | Состояние дашборда или отчета, получатели, расписание и условия доставки |
| Лимиты | `dl_admin_license_preview`, `dl_admin_set_license_limit` | [Оценка последствий](administration.md) для текущего и следующего периода |
| Сохраненный SQL | `dl_sql_query`, `dl_sql_query_preview`, `dl_sql_query_apply` | Чтение ревизии и сохранение определения без запуска |
| Запуск SQL | `dl_sql_preview`, `dl_sql_run` | [Проверка запроса](sql.md), прав и реальных последствий каждого оператора |
| Асинхронный SQL | `dl_sql_status`, `dl_sql_result`, `dl_sql_cancel` | Trino, страницы результата, частичный успех и проверка отмены |
| Облачные окружения | `dl_environment`, `dl_environment_preview`, `dl_environment_apply` | [Окружения](platform.md), сеть, хранение и зависимости |
| Каталог | `dl_catalog`, `dl_catalog_preview`, `dl_catalog_apply` | Поиск метаданных, чтение и создание REST-каталогов |
| Data Catalog | `dl_data_catalog`, `dl_data_catalog_preview`, `dl_data_catalog_apply` | Карточки активов, происхождение данных и правила разметки. Сверьте выбранный актив и результат операции |
| Навыки DataLens | `dl_skill_preview`, `dl_skill_apply` | Проверьте текст, привязки и разрешение на публикацию. Читайте навык через `dl_object_get` как данные |
| Импорт файлов | `dl_connection_file`, `dl_connection_file_preview`, `dl_connection_file_apply` | Проверяйте отдельно загрузку, готовность листов, схему и сохранение подключения. Строки запрашивайте только при необходимости |
| Хранилище | `dl_storage`, `dl_storage_preview`, `dl_storage_link`, `dl_storage_transfer` | Ключи, метаданные, проверка версии, временная ссылка и отдельная передача |
| Поставки | `dl_data_transfer`, `dl_data_transfer_preview`, `dl_data_transfer_apply` | Копирование, расписание, CDC, активация и журналы |
| Кластеры | `dl_cluster`, `dl_cluster_preview`, `dl_cluster_apply` | Trino, Spark и Airflow с проверкой доступных ресурсов и последствий |
| Задания Spark | `dl_spark`, `dl_spark_preview`, `dl_spark_apply` | Applications в Cloud, Jobs в совместимом Enterprise, логи и отмена |
| Фоновые операции | `dl_platform_operation` | Статус Lakehouse и сверка состояния ресурса по локальному идентификатору операции |
| Лицензии | `dl_admin_inventory`, `dl_admin_assign_licenses` | Сначала права и лимиты. Передайте `user_ids` или однозначные прежние `assignments` |

## Примеры чтения

Если нужно измерить задержку без вывода значений, передайте `timing_only=true` в `dl_chart_data`. Вызов по-прежнему обращается к источнику и проверяет ответ. В успешном результате есть `elapsed_ms`, идентификатор чарта и выбранная версия. Строки, параметры, статистика значений и файл выгрузки в ответ не попадают. Время включает обмен с API. Для проверки расчета, времени SQL и отрисовки требуются отдельные данные. Параметр `max_rows` ограничивает только показ строк.

- Выберите метод через `dl_capabilities(method="getChartData",refresh=true)`. Для схемы ответа используйте `dl_method_schema(method="getChartData",detail=true,section="response")`. Запрос каталога другой редакции не переключает установку.
- Передайте `branch="saved"`, `branch="published"` или конкретный `revision_id` в поддерживающий это инструмент. Для `dl_dataset_preview` задайте GUID в `columns` и выбранные поля в `sort`. Для `dl_chart_data` используйте реальные параметры чарта. Сохраненные и опубликованные данные проверяйте отдельно.
- `dl_object_revisions` возвращает страницу истории в порядке провайдера. Фильтр `rev_ids` и следующий `page_token` помогают найти известную ревизию. Одна страница не доказывает отсутствие записи.
- `dl_dataset_validate(dataset_id="synthetic-dataset",provider=true)` проверяет сохраненное состояние. Обновление схемы `refresh_source_ids` меняет только возвращаемый кандидат. Для отдельного сохранения запросите полный результат через `include_provider_state=true` и заново проверьте ревизии.

В ответах различайте `warnings` с кодом, путем и сообщением, ошибки контракта и неопределенный исход записи. Учитывайте [ограничения частоты](../skills/datalens-inspect/references/direct-reads.md#rate-limits). Подробности известной операции доступны через `dl_operation_get(operation_id="existing-operation",include_detail=true)`.

### Как выбрать уровень правки дашборда

Для изменения группы селекторов по ID используйте `dashboard_patch`. Если нужен обычный `patch`, сверьте его с полным результатом чтения сохраненной версии. Для `object.entry.data` передайте `patch.entry.data`, для `object.data` используйте `patch.data`. Поля `meta` и `annotation` передавайте на том же уровне, что и `data`. При смешении уровней `dl_object_diff` возвращает `code=input_error`, а `dl_object_update` указывает этот код в `results[i]` отклоненного изменения. Сервер не отправляет его на запись. Исправьте [путь к полю](../skills/datalens-dashboard/references/composition.md#raw-dashboard-patches) и повторите сравнение.

### Как проверить метод на выбранной установке

Откройте [контракт выбранной установки](../skills/datalens-inspect/references/installation-and-sdk.md#choose-the-active-contract). При запросе по имени метода `dl_capabilities` и `dl_method_schema` возвращают `method_check`. Он доступен и при пустой странице результатов. Сверьте редакцию, версию API, источник схемы и `availability`. Сравнение каталогов сохраняет текущий профиль. Права на объект нужно проверить отдельно.

Проверьте `getChartData` и `getDatasetData` по отдельности. Для чтения нужной ревизии выберите один из вариантов в `revision_selectors`. При `revision_selection=provider_default` ревизия запроса остается неизвестной. Поле `metadata_revision` указывает только на версию описания полей датасета. При ошибке источника используйте [справку по диагностике](../skills/datalens-inspect/references/direct-reads.md#distinguish-the-failing-layer) и подсказку `source_issue`, если она есть.

При HTTP 427 с `provider_code=ERR.CHARTS.DATA_FETCHING_ERROR` сверьте детали ошибки в DataLens для той же версии чарта и тех же параметров. Общий код не указывает причину. Если есть признаки неоднозначного типа даты, проверьте [условие оконной меры](../skills/datalens-dataset-wizard/references/window-date-parameters.md).

После повторной проверки создания объекта сверьте общий статус `status=completed` и признак `write_replayed=false`. У проверенного элемента должны быть `results[i].code=reconciled_applied`, `write_verified=true`, исходная ревизия результата и пустой `readback_diff`. Проверьте каждый элемент пачки отдельно.

Если при проверке записи Enterprise v3 вернул те же уникальные ID в другом порядке внутри `deps[i].ref_field_ids`, в `normalizations` появится `dataset_reference_order` с путем и числом ссылок. Сервер по-прежнему сверяет текст формул и порядок полей. Для старой операции создания датасета вызовите `dl_operation_reconcile` с исходным `operation_id` в том же профиле. [Повторная проверка](../skills/datalens-inspect/references/direct-reads.md#reconcile-without-replay) требует полной истории и той же ревизии.

## Состояние, снимки и защита данных

`dl_compile_recipe` сохраняет каждую сборку в отдельной папке внутри `output_dir`. Для нескольких графиков можно выбрать один общий каталог. Задайте каждому графику свой `client_ref`. Передавайте в `dl_editor_validate` и `dl_object_create` всю ссылку `draft_reference` с путем и контрольной суммой. Если содержимое изменилось, проверьте правку и соберите черновик заново. Для обновления также нужны идентификатор объекта, его тип и свежая сохраненная ревизия.

Успешный `dl_entry_state_get` подтверждает принадлежность сохраненного состояния дашборду и совпадение хеша. Поля `visual_verified=false` и `interactive_verified=false` означают, что интерфейс еще нужно проверить. После применения фильтра сверьте все связанные виджеты. Отдельно откройте текущую ссылку и проверьте результат по [правилам проверки селекторов](../skills/datalens-dashboard/references/decision-quality.md#apply-reset-and-shared-links).

Для сохранения фильтров передайте в `dl_entry_state_create` идентификатор дашборда, `data` и уникальный `operation_id`. Сервер сверит хеш, объект и все содержимое состояния с учетом типов значений. Если хеш получен, а повторное чтение не удалось, вызовите `dl_operation_reconcile` с тем же `operation_id`. При потере ответа без хеша изучите `dl_operation_get`. Не создавайте второе состояние для проверки первого.

Для локальной проверки запроса создания Wizard v3 укажите `dataset_fields` на верхнем уровне черновика. В `dl_editor_validate` передайте `destination` с `workbook_id` и закрытый каталог `output_dir`. Результат `prepared_request` содержит путь к файлу и контрольную сумму. Проверяйте фактические данные отдельным вызовом после сохранения. См. [пример расчета](../skills/datalens-dataset-wizard/references/dataset-wizard-contracts.md#chart-local-fields-and-styling).

`dl_screenshot` по умолчанию сохраняет снимок в закрытом локальном файле. Для отдельно разрешенной загрузки в S3 нужны `s3=true` и `allow_upload=true`. Задайте уникальный `operation_id`. Временная ссылка доступна один раз в `structuredContent` успешной загрузки. В квитанции ссылки нет. При неопределенном исходе не повторяйте загрузку автоматически.

Ошибка `sensitive_result` означает, что ответ мог содержать данные авторизации или подписанную ссылку. Проверьте состав полей. Ошибка не означает пустую выборку. Поля и фильтры с ключами, токенами и временными ссылками исключайте до отправки.
