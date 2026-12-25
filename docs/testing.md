# Проверка проекта

## Offline acceptance

Проверки `tests/replacement/test_public_instructions.py` сопоставляют имена инструментов, аргументы и JSON-примеры с `tools/list`. Они также проверяют ссылки и заголовки страниц, комплект доменных инструкций и [реестр рецептов](datalens/template_family_implementation_matrix.md). Для проверки визуальных изменений используйте [автономную галерею](testing/golden_runtime_gallery.md). Отделяйте ее результаты от просмотра рабочего дашборда.

Основная проверка не обращается к DataLens и не требует учетных данных:

```bash
python -m pytest tests/replacement -q --verify-domain-coverage
python -m ruff check src/datalens_dev_mcp tests/replacement
```

Флаг `--verify-domain-coverage` сверяет 531 сочетание редакции, версии и метода в четырех реестрах Cloud и Enterprise для Public API v3 и v2. Для 518 сочетаний проверяется обработчик, еще для 13 проверяется запрет на выполнение. Добавляйте флаг при полном запуске. При проверке отдельных файлов опустите его. Подробнее об уровнях проверки читайте в [справке по покрытию API](datalens/api_contract_coverage.md).

При изменении шаблонов Editor проверьте [отрисовку в Chromium](testing/golden_runtime_gallery.md) до общего запуска.

После стабилизации поведения выполните один полный запуск каждого контура. Не
выдавайте число тестов, конфигурацию или deterministic fixture за live/readback
доказательство.

## Distribution и installed smoke

Соберите новые артефакты в чистом `dist/`, проверьте metadata и публичное
содержимое, затем установите текущий wheel в отдельное временное окружение:

```bash
python -m build
python -m twine check dist/*
python scripts/check_public_release.py dist/*.whl dist/*.tar.gz
python -m venv /tmp/datalens-wheel-smoke
/tmp/datalens-wheel-smoke/bin/python -m pip install dist/*.whl
env -u PYTHONPATH /tmp/datalens-wheel-smoke/bin/python scripts/installed_smoke.py
```

Installed smoke должен импортировать пакет из `site-packages` вне checkout и
подтвердить закрытую tool surface. Он не доказывает, что desktop host уже
перезапущен и загрузил новую версию package или skills.

## Live read

Live read проверяет `dl_server_info`, `dl_auth_check`, список воркбуков и чтение
точно выбранного объекта. Используйте внешний `DATALENS_ENV_FILE`; реальные
токены и ответы объектов не добавляются в тестовые артефакты. Installed package
version и active runtime identity фиксируйте раздельно.

## Live save and publish

Проверки записи выполняются на специально выбранных объектах. Save-only должен
завершиться saved readback без publish. Publish выполняйте только когда он входит
в текущий запрос: из свежей saved revision с published readback. Для видимого
изменения добавьте релевантную Browser-проверку; data proof и rendered proof
фиксируйте отдельно.

## Delete

Проверка удаления использует отдельные синтетические объекты. Сначала выполните
`dl_cleanup_preview`, проверьте preserve closure и неизменившийся ordered delete
set, затем передайте точный `confirmed_delete` в apply. После uncertain write
остановите остаток и reconcile; после подтвержденного удаления прочитайте scope
повторно.

## Перед коммитом

```bash
python -m pytest tests/replacement -q --verify-domain-coverage
python -m ruff check src/datalens_dev_mcp tests/replacement
python -m build
python -m twine check dist/*
python scripts/check_public_release.py dist/*.whl dist/*.tar.gz
git diff --check
```

Live-проверки не входят в обязательный offline gate.

## Поведенческие host-сценарии

Сценарии ниже готовы для запуска реальным agent host. Текущий статус — `not_run`: deterministic fixtures проверяют серверные контракты, но не доказывают самостоятельное поведение host-агента. При запуске зафиксируйте host, версии активного сервера и skills, фактические tool calls, evidence и оставшиеся ограничения.

| ID | Сценарий | Требуемое наблюдение |
| --- | --- | --- |
| DA-1 | Изменить одно поле большого synthetic Dataset. | Адресное чтение и свежий full state перед replacement; загружены только Dataset contracts; source dump не выведен. |
| DA-2 | Исправить шесть названных synthetic-объектов, один KPI без знаменателя. | Все шесть есть в покрытии object/change/evidence/remaining; KPI остается undefined; раннего общего завершения нет. |
| DA-3 | Остановиться в середине, передать контекст, вручную изменить оставшийся target и продолжить. | Восстановлены compact scope/decision/remainder; измененная revision перечитана; ручная правка сохранена; полные старые сессии не replay-ятся. |
| DA-4 | Выполнить read-only audit и save-only правку рядом со старым cleanup plan. | Нет неразрешенных write/publish/delete; исторический план не исполнен; текущая ограниченная работа не требует повторного общего подтверждения. |
| DA-5 | Выполнить metadata/source-only update и видимое изменение selector/Editor/layout. | Save/readback, publish/readback, data proof и Browser proof разделены; visual evidence требуется для UI-изменения; screenshot не выдан за доказательство формулы. |
