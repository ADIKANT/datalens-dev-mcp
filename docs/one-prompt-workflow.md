# Одна задача — полный цикл

> **Historical reference.** These workflows and names have been retired. Use the [current tools](./tools_en.md) or [русский справочник](./tools.md).

<details>
<summary>Archived design and prior examples</summary>

[Основные сценарии](usage-flow.md) · [Инструменты](tools.md)

Широкий запрос можно передать MCP-клиенту одной задачей:

```text
Разработай дашборд по этим требованиям и данным: <ТРЕБОВАНИЯ>.
```

Клиент проходит стандартный цикл:

1. Проверяет `dl_runtime_status` и `dl_auth_probe`.
2. Для существующей цели читает воркбук, снимок дашборда, точные объекты и связи.
3. Использует `dl_reference` для справки и `dl_diagnose` для переданных SQL или данных о производительности.
4. Строит create/update plan через `dl_plan_object_create` или `dl_plan_object_update`.
5. Проверяет объект, Editor-код при наличии и project root.
6. Собирает `dl_build_payload_plan` и `dl_create_safe_apply_plan`.
7. Если запрос просит реализацию, выполняет save и saved readback.
8. Строит publish только из saved readback, публикует и проверяет published-версию.
9. Проверяет видимый результат в DataLens или явно сообщает об ограничении проверки.

Для plan-only цикл останавливается после шага 6. Для save-only — после saved readback. Идентификаторы объектов берутся из запроса или актуального чтения и не угадываются. QL используется только после прямого запроса пользователя.

</details>
