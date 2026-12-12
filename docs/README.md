# Документация datalens-dev-mcp

**Русский** · [English](README_en.md) · [Главная](../README.md)

## Подключение

[Установка](installation.md) · [Codex](codex_setup.md) · [Cloud и Enterprise](configuration.md) · [Диагностика](access.md) · [Безопасность](local-only-safety-model.md)

Проверьте активную версию через `dl_server_info`. Схемы инструментов определяет `tools/list` текущего процесса. Метод провайдера, возможности установки, доступ пользователя и подтверждённое выполнение проверяются отдельно.

## Работа с DataLens

- [Справочник инструментов](tools.md) и [примеры аргументов](datalens/api_examples.md)
- [Подпроект дашборда](project_workflow.md), [технология чарта](route-policy.md), [рецепты](datalens/implemented_charts.md) и [применение настроек](authoring-property-consumers.md)
- [JavaScript и Wizard](editor-authoring.md), [данные и расчёты](datalens/data_evidence_workflow.md), [визуальная проверка](datalens/template_quality_gate.md)
- [Сохранение и публикация](safe-apply.md), [отчёты и перенос воркбуков](workbook-transfer.md)
- [Права и администрирование](administration.md), [SQL](sql.md), [DataLens Platform](platform.md)

## Доменные инструкции

| Область | Инструкция | Область | Инструкция |
|---|---|---|---|
| Чтение | [Inspect](../skills/datalens-inspect/SKILL.md) | Дашборды | [Dashboard](../skills/datalens-dashboard/SKILL.md) |
| Датасеты | [Dataset и Wizard](../skills/datalens-dataset-wizard/SKILL.md) | JavaScript | [Editor](../skills/datalens-editor/SKILL.md) |
| Администрирование | [Access](../skills/datalens-access-admin/SKILL.md) | Запросы | [SQL](../skills/datalens-sql/SKILL.md) |
| Инфраструктура | [Platform](../skills/datalens-platform/SKILL.md) | Сопровождение | [Maintenance](../skills/datalens-maintenance/SKILL.md) |

## Сопровождение

[Архитектура](architecture.md) · [Покрытие API](datalens/api_contract_coverage.md) · [Реестр методов](../src/datalens_dev_mcp/schemas/supported-operations.json) · [Официальные источники](sources.md) · [Обновление контрактов](contract-updates.md) · [Проверки](testing.md) · [Галерея Editor](testing/golden_runtime_gallery.md) · [Выпуск](testing/stable-releases.md)
