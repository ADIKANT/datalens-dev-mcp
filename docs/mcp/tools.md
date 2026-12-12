# Технический каталог MCP

> **Historical reference.** These workflows and names have been retired. Use the [current tools](../tools_en.md) or [русский справочник](../tools.md).

<details>
<summary>Archived design and prior examples</summary>

[Пользовательский справочник на русском](../tools.md) · [User guide in English](../tools_en.md) · [Контракты ответов](response_contracts.md)

Источник точной схемы установленной версии — ответ MCP `tools/list`. Профиль по умолчанию `autonomous-v2` содержит восемь task-level инструментов. `legacy-v1` сохраняет прежние 39 lifecycle-инструментов, а `expert` включает полный внутренний registry только по локальной настройке процесса. Все аргументы передаются как JSON-объект; неизвестные поля отклоняются схемой инструмента.

## Autonomous task tools

### `dl_task_start`

- Required: `request`
- Optional: `project_root`, `context`, `run_until`. Structured `context` supports
  target IDs/URL, `semantic_changes`, `acceptance`, `scope`, `portfolio_root`,
  `max_discovery_objects`, and a project-relative `create_manifest` for a
  workbook-scoped typed create workflow.
- Компилирует неизменяемый task contract, создаёт restart-safe journal и выполняет переходы до `plan_ready`, `blocked` или `completed`. Значение по умолчанию — `plan_ready`; запись до явного исполнения hash-bound плана не выполняется.

### `dl_task_resume`

- Required: `task_id`
- Optional: `project_root`, `expected_state`, `expected_hash`, `expected_contract_revision`, `follow_up`, `user_turn`, `run_until`, `transition_budget`
- Восстанавливает state из hash-chained events и продолжает server-owned workflow. Для обычной поправки достаточно `follow_up`: relation и текущую contract revision определяет сервер. `user_turn` остаётся расширенным typed вариантом и допускает relation только как debugging override. Сервер сохраняет тот же task ID, создаёт следующую immutable contract revision и выборочно инвалидирует зависимые artifacts. Новая независимая задача требует `dl_task_start`.

### `dl_task_status`

- Required: `task_id`
- Optional: `project_root`
- Возвращает компактные state, revision, etag, blocker, next action и `datalens://tasks/<TASK_ID>` без исполнения переходов.

### `dl_inspect`

- Required: —
- Optional: `project_root`, `task_id`, `target_url`, `max_nodes`
- Возвращает bounded project-validation summary и не более указанного числа artifact nodes. Самостоятельную запись не выполняет.

### `dl_plan`

- Required: `task_id`
- Optional: `project_root`
- Доводит workflow до `PLAN_VALIDATED` и возвращает task-bound `plan_hash` и resource URI. Полный Safe Apply plan остаётся artifact.

### `dl_execute`

`stop_after=saved|completed` is the canonical execution boundary. For older
clients, `mode=save|saved|publish|completed` is accepted as a compatibility
alias only; it maps to the same boundary and cannot add authorization, bypass a
target lock, or force an editor lock.

- Required: `task_id`, `plan_hash`
- Optional: `project_root`, `destructive_token`
- Исполняет только сохранённый план с точным hash. Произвольный payload не принимается. Для destructive scope требуется точный task-bound token; whole-object delete по-прежнему ограничен manifest-контрактом.

Все восемь task-level tools возвращают одинаковые JSON text и
`structuredContent`. `execution_brief` содержит task kind, точную цель,
reference, technology, ожидаемый результат, preservation rules, delivery,
confirmation, missing fields и полностью заполненный `next_call`.

### `dl_verify`

- Required: `task_id`
- Optional: `proof_target`, `project_root`
- Проверяет replay, blockers, применимость project validation, recorded saved/published readbacks и browser policy.

### `dl_evidence`

- Required: `task_id`
- Optional: `project_root`, `resource_uri`, `section`, `offset`, `limit`
- Читает один artifact только из разрешённых task-подкаталогов. `limit` ограничен 20 000 символов; ответ сообщает total, offset и truncation.

## Legacy lifecycle catalog

Следующий каталог описывает совместимую поверхность `legacy-v1`. В `autonomous-v2` эти вызовы остаются внутренними и не публикуются модели.

## Общие правила

- `project_root` — абсолютный путь к рабочей папке или путь, разрешённый конфигурацией сервера.
- Полные ответы API можно сохранить в project root и вернуть как компактную сводку с `artifact_path`.
- Учётные данные загружаются из `DATALENS_ENV_FILE` и не принимаются как аргументы инструментов.
- Формулировка задачи передаётся в `delivery_intent_text`, когда инструмент должен выбрать read-only, plan-only, save-only или save-and-publish.
- Обычное save/publish не использует отдельные поля подтверждения. Только
  manifest action `retire_legacy_objects` применяет `confirm_delete`;
  произвольное удаление целого объекта недоступно.
- Методы записи проверяют write/save/publish непосредственно перед запросом к DataLens.
- `tools/list` публикует MCP effect annotations для всех восьми task-level инструментов. Они описывают read-only/destructive/idempotent/open-world свойства поверхности и не заменяют runtime write gates.

## Состояние и доступ

### `dl_get_local_config`

- Required: —
- Optional: `config_path`, `project_root`
- Возвращает объединённую local config и источник настроек. Поля с секретами очищаются.

### `dl_runtime_status`

- Required: —
- Optional: `project_root`, `local_config_path`
- Возвращает project root, API-настройки, наличие учётных данных, write/save/publish, `refresh_available` и сведения о загруженной конфигурации. `request_scheduler` содержит только агрегированные настройки и счётчики: эффективную частоту, concurrency, queue/network time, HTTP 429, transient retries и cache hits без object IDs, payload или секретов.

### `dl_auth_probe`

- Required: —
- Optional: —
- Выполняет `getWorkbooksList(page=1,pageSize=1)`. При настроенном refresh может получить начальный токен или обновить истёкший и повторить запрос один раз.

## Чтение DataLens

### `dl_list_workbooks`

- Required: —
- Optional: `page`, `page_size`
- Возвращает доступные воркбуки в компактном виде.

### `dl_get_workbook_entries`

- Required: ровно один из `workbook_id` или `workbook_ids`
- Optional: `scope`, `response_mode`, `inline_char_budget`, `project_root`, `run_id`
- Читает один воркбук как раньше или до 100 воркбуков одним MCP-вызовом. Batch сохраняет исходный порядок, возвращает частичный результат при item-level 404/ошибке и пишет отдельный полный artifact для каждого успешного воркбука. `scope="all"` и `"*"` означают отсутствие scope-фильтра; остальные некорректные формы блокируются до HTTP.

### `dl_get_entries_relations`

- Required: `entry_ids`
- Optional: —
- Возвращает связи для указанных entry IDs.

### `dl_read_object`

- Required: `object_type`, `object_id`
- Optional: `branch`, `response_mode`, `inline_char_budget` (не менее 800), `project_root`, `run_id`, `workbook_id`
- Выбирает официальный get-метод для dashboard, chart, HTML Page, dataset или connection и возвращает нормализованный результат.

### `dl_snapshot_dashboard`

- Required: `dashboard_id`
- Optional: `project_root`, `workbook_id`, `snapshot_branch`, `include_dormant_summary`, `artifact_retention`
- Читает дашборд и связанные объекты, затем сохраняет manifest и файлы снимка. Повторный вызов может пропустить полную гидратацию только после свежего чтения дашборда, полного revision-вектора inventory и проверки SHA-256 предыдущих артефактов.
- Возвращает одинаковые блоки `completion`, `coverage` и `api_contract` в
  manifest и inline-ответе. `completion.status` принимает `complete`, `partial`
  или `unsafe`; область покрытия ограничена графом зависимостей дашборда.

## Справка и диагностика

### `dl_validate_editor_runtime_contract`

- Required: ровно один из `entry`, `sections` или `artifact_paths`
- Optional: `source`, `allow_unknown_warnings`, `project_root`, `include_references`
- Проверяет структуру Editor, JavaScript и вызовы `Editor.*`.
  `artifact_paths` также автоматически распознаёт standalone `.html`: для него
  проверяются UTF-8/full-document shape, sandbox, CSP origins, blocked browser
  APIs, theme/lang и parent message protocols. Editor-файл ограничен 2 MiB,
  HTML — 10 MiB, все входы суммарно — 10 MiB. Идентичный Editor payload и
  версия правил используют validation cache. Findings `severity=warning`
  advisory по умолчанию; блокируют только ошибки и warning rules, явно
  перечисленные в `blocking_warning_rules` runtime-контракта. Подробности:
  [HTML generation](../datalens/html_pages.md).

### `dl_classify_source_error`

- Required: `error_payload`
- Optional: —
- Возвращает категорию, этап и рекомендации для очищенной ошибки источника.

### `dl_diagnose`

- Required: `mode`
- Optional: `payload`, `project_root`, `max_items`
- Анализирует переданные SQL, grain, связи, производительность или оптимизацию. Самостоятельные запросы к источникам данных не выполняет.

### `dl_reference`

- Required: зависит от `mode`
- Optional: `mode`, `query`, `name`, `limit`, `max_chars`, `project_root`
- Возвращает ограниченный набор справочных записей с исходными URL и рекомендацией следующего инструмента.

## Проверка и планирование

### `dl_generate_editor_bundle`

- Required: —
- Optional: `project_root`, `widget_id`, `route`, `authoring_profile`, `dataset_alias`, `columns`, `selector_contract`, `dataset_readbacks`, `chart_specs`, `render_overrides`, `title_mode`, `dashboard_composition`, `html_page`, `context_ref`, `evidence_refs`
- Компилирует Wizard plan или Editor tabs по выбранному маршруту. Для
  `editor_js_control` production-вызов передаёт полный `selector_contract`;
  неполный контракт блокируется без выдуманных параметров или значений.
  `dataset_readbacks`, если они переданы, проверяют Wizard field GUID и роли;
  отсутствие аргумента не подменяется пустым readback.
  Для create/full redesign без явного профиля применяется
  `standard_dashboard`; `strict_dashboard` — его alias. Сначала сохраняется
  канонический Wizard-first route, затем защищённый renderer того же профиля
  применяется только к выбранным Editor-объектам. Исторические имена профилей
  являются aliases и сразу нормализуются в `standard_dashboard`; старые
  assets и поведение не исполняются даже при update существующего dashboard.
- `chart_specs` выполняет до 100 виджетов одним batch-вызовом и возвращает
  компактные статусы и artifact paths вместо содержимого tabs. Strict
  comparison-batch начинается с `date_range_selector` и содержит ровно один
  `md_methodology_block` с `comparison_context.method`, `selected_range` и
  `comparison_range`.
- Результат содержит role-based `title_mode`, render contract и hash-bound
  `dashboard_composition.version=2`. `dl_validate_project` выпускает
  `final_payload_attestation`; Safe Apply требует совпадающий payload для
  save/publish/readback, а final Browser `qa_attestation` — после published
  readback и до статуса `done`, но не как precondition для publish.
- `html_page` взаимоисключающий с chart/selector inputs. Он создаёт полный
  self-contained HTML artifact, проводит строгую sandbox/privacy-проверку и
  возвращает только путь, размер и SHA-256. Генератор не пишет live сам;
  проверенный content можно передать в `object_type=html_page`, где
  create/save/readback/publish выполняются обычным Safe Apply.

### `dl_validate_project`

- Required: —
- Optional: `project_root`, `context_ref`, `evidence_refs`
- Проверяет проектные файлы, маршруты, payload, SQL, связи и секреты. В одном процессе неизменившееся дерево файлов возвращает тот же проверенный отчёт по metadata-fingerprint; любое изменение дерева запускает полную проверку.

### `dl_update_user_decision`

- Required: `decision_text`
- Optional: `project_root`, `decision_id`, `decision_patch`
- Записывает читаемую коррекцию в `requirements/user_decisions.md`.
  `decision_patch` дополнительно создаёт hash-bound ledger со scope
  `project`, `family` или `object`, metric/Visual Spec overlay, semantic roles
  и `supersedes`. Поле `acceptance_criteria` сохраняет проверяемые коррекции
  из пользовательского или browser review и привязывает их к последующей
  генерации и Safe Apply. Неизвестные поля, роли и ссылки на отсутствующие
  решения отклоняются до записи.

### `dl_build_payload_plan`

- Required: —
- Optional: `project_root`, `workbook_id`, `delivery_intent_text`, `target_known`, `target_dashboard_id`, `target_chart_id`, `target_url`, `context_ref`, `evidence_refs`
- Компилирует проверенные материалы в список DataLens methods, targets и payload без выполнения записи.

### `dl_build_validation_evidence_report`

- Required: —
- Optional: `project_root`
- Собирает результаты проверок и контрольных чтений в единый отчёт.

### `dl_validate_object`

- Required: `object_type`, `payload`
- Optional: `operation`, `source_adapter`, `execute_validation`
- Проверяет объект по скомпилированной схеме метода и правилам маршрута.

### `dl_plan_object_create`

- Required: `object_type`, `payload`
- Optional: `source_adapter`, `delivery_intent_text`
- Выбирает create-метод, нормализует payload и возвращает план или блокировки.

### `dl_plan_object_update`

- Required: `object_type`, `payload`
- Optional: `mode`, `source_adapter`, `lifecycle_operation`, `delivery_intent_text`
- Строит update поверх актуальной saved-версии с сохранением ID, ревизии, технологии и остальных полей.

### `dl_plan_guarded_dataset_update`

- Required: `dataset_id`, `current_dataset`, `proposed_dataset`
- Optional: `workbook_id`, `affected_chart_payloads`, `validate_only`, `allow_guid_changes`, `execute_validation`, `delivery_intent_text`, `project_root`
- Планирует `getDataset`, `validateDataset`, update и saved readback с проверкой GUID и связанных чартов.

### `dl_plan_dashboard_tab_update`

- Required: `current_dashboard`, `tab`
- Optional: `tab_operation`, `tab_id`
- Возвращает минимальный overlay для добавления или замены одной вкладки.

### `dl_reconcile_partial_creates`

- Required: `workbook_id`, `planned_objects`
- Optional: `entries_payload`
- Сопоставляет план создания с текущими entries и предотвращает дубли после прерванной операции.

## Safe Apply

### `dl_create_safe_apply_plan`

- Required: —
- Optional: `project_root`, `readback_mode`, `entries_payload`, `existing_update_actions`, `maintenance_contract`, `delivery_intent_text`, `target_known`, `target_workbook_id`, `target_dashboard_id`, `target_chart_id`, `target_url`, `context_ref`, `evidence_refs`, `response_mode`, `inline_char_budget`
- Создаёт plan с режимом задачи, SHA-256 пользовательского запроса, target lock, действиями и блокировками. По умолчанию inline возвращается `summary` до типичного бюджета 15 КБ, а канонический полный результат сохраняется с SHA-256.
- `existing_update_actions` принимает прежний полный payload либо `readback_path` + `desired_overlay`. `maintenance_contract.kind=date_range_selector_merge` компилирует связанные selector/dashboard updates и обязательный runtime smoke.

### `dl_execute_safe_apply`

- Required: plan, заданный через `plan_path` или найденный в project root по контракту текущей версии
- Optional: `project_root`, `plan_path`, `delivery_intent_text`
- Перечитывает цель, проверяет revision и выполняет save или publish, записанные в plan.

### `dl_create_publish_from_saved_plan`

- Required: `project_root`, `target`, `object_type`
- Optional: `object_id`, `object_ids`, `saved_readback_path`, `readback_mode`, `delivery_intent_text`, `target_workbook_id`, `target_dashboard_id`, `target_chart_id`, `target_url`, `response_mode`, `inline_char_budget`
- Создаёт явный resume publish-plan только из saved readback и фиксирует ожидаемые `revId` и `savedId`. Обычный update публикуется тем же executor без отдельного вызова.

### `dl_readback_and_report`

- Required: цель, достаточная для выбранного object type
- Optional: `project_root`, `target`, `dashboard_id`, `chart_ids`, `dataset_id`, `connection_id`, `branch`, `readback_mode`, `delivery_intent_text`, `target_workbook_id`, `target_url`, `context_ref`, `evidence_refs`
- Читает saved или published состояние и создаёт deployment report. Для dashboard full/debug readback используется уже проверенный snapshot manifest и его object artifacts без повторного чтения тех же charts.

## Проектный manifest

### `dl_detect_project_live_workflows`

- Required: —
- Optional: `project_root`
- Ищет поддерживаемый manifest и перечисляет объявленные процессы.

### `dl_plan_project_manifest`

- Required: `project_root`
- Optional: `write_manifest`, `overwrite_existing`, `target_workbook_id`, `dashboard_id`, `authoring_profile`
- Возвращает предлагаемый manifest; при `write_manifest=true` записывает его в project root.

### `dl_plan_project_live_workflow`

- Required: `project_root`
- Optional: `workflow_name`, `action`, `publish`, `delivery_intent_text`, `response_mode`, `inline_char_budget`
- Разбирает действие и возвращает команду, цели, окружение, ожидаемые файлы и блокировки.

### `dl_run_project_live_dry_run`

- Required: `project_root`
- Optional: `workflow_name`, `execute_now`, `timeout_sec`, `wait_for_completion_sec`, `execution_id`, `response_mode`, `inline_char_budget`
- Запускает объявленную dry-run-команду через durable worker и очищает
  stdout/stderr. `wait_for_completion_sec=0..30` задаёт время ожидания ответа;
  незавершённый процесс возвращает `execution_id`. Повторный вызов с этим ID
  или тем же execution key только проверяет исходный процесс.

### `dl_run_project_live_apply`

- Required: `project_root`
- Optional: `workflow_name`, `execute_now`, `publish`, `action`, `timeout_sec`, `wait_for_completion_sec`, `execution_id`, `delivery_intent_text`, `confirm_delete`, `response_mode`, `inline_char_budget`
- Запускает объявленное apply-действие. `confirm_delete` используется только
  для `retire_legacy_objects` по совпадающему plan. Все действия имеют
  heartbeat/deadline и атомарный result; polling после перезапуска MCP
  продолжается без повторного запуска.

### `dl_read_project_live_summary`

- Required: `project_root`
- Optional: `workflow_name`, `action`, `publish`, `summary_path`, `response_mode`, `inline_char_budget`
- Проверяет JSON summary, цели, количество изменений и полноту результатов.

## Обслуживание и источники

### `dl_run_live_maintenance_update`

- Required: цель и данные, необходимые выбранному режиму
- Optional: project/target IDs, `intent`, `maintenance_mode`, `publish`, типизированный пакет `maintenance_evidence` с baseline, changed objects, source evidence, safe-apply results, saved/published readbacks и UI evidence, а также target URL
- Координирует точечное изменение и возвращает достигнутый этап. Фактические записи выполняются через Safe Apply.

### `dl_build_dashboard_source_availability_matrix`

- Required: данные хотя бы одного поддерживаемого источника evidence
- Optional: `dashboard_snapshot_path`, inventory/readback/catalog paths, `environments`, `dashboard_object_ids`, `strict_publish_gate`
- Формирует единую матрицу доступности источников.

### `dl_validate_source_availability_consumers`

- Required: данные matrix и consumers
- Optional: `matrix`, `consumers`, `strict_publish_gate`
- Проверяет, что потребители согласованы с состоянием источников.

### `dl_plan_source_availability_patch`

- Required: matrix, достаточная для построения исправления
- Optional: `matrix`, `strict_publish_gate`
- Возвращает план точечной корректировки без обращения к источникам данных.

## Каталог API

### `dl_list_api_methods`

- Required: —
- Optional: `include_guarded_writes`, `limit`
- Возвращает компактный каталог методов и статус поддержки. `source_trace`
  содержит SHA-256 скомпилированного OpenAPI, требуемую версию заголовка и
  счётчики операций/закрытых схем.

### `dl_get_api_method_schema`

- Required: `method`
- Optional: —
- Возвращает ограниченную схему request/response, ограничения операции и ссылку на API Reference.

## Выполнение операций

Обычная команда create/fix/update/enhance/redesign проходит
`dl_create_safe_apply_plan` → один `dl_execute_safe_apply`, который выполняет
save, saved readbacks, общий publish preflight, publish и published readbacks.
`dl_create_publish_from_saved_plan` используется только для явного resume.

Plan-only не вызывает executor. Save-only останавливается после saved readback.
Произвольное удаление целого объекта недоступно; manifest action
`retire_legacy_objects` требует `confirm_delete=true` для неизменившегося plan
с точными IDs.

</details>
