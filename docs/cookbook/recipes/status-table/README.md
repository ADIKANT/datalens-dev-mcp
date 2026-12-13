# Таблица состояний

**Русский** · [English](README_en.md)

[← Cookbook](../../README.md) · [Web](https://adikant.github.io/datalens-dev-mcp/recipes/status-table/?lang=ru)

![Таблица состояний](preview.svg)

Начните со строк, где статус требует проверки. Перейдите по ссылке к объекту и уточните причину.

## Когда использовать

Выбрать, какие объекты проверить в первую очередь.

## Особенности поведения

В details_url укажите абсолютный адрес с HTTPS. Если данных нет, таблица покажет сообщение.

## Контракт Sources

| Alias | Назначение | Тип / формат | Поведение null | Пример |
| --- | --- | --- | --- | --- |
| `entity_id` | Стабильный идентификатор строки | `string` / stable identifier | Строка отбрасывается | `"OBJ-1042"` |
| `item` | Основная подпись строки | `string` / display text | Показывается пустая подпись | `"Пример строки"` |
| `status` | Технический ключ состояния | `string` / status key | Используется нейтральное оформление | `"ready"` |
| `updated_at` | Время последнего изменения | `string` / ISO-8601 datetime | Показывается «нет данных» | `"2026-01-05T12:30:00Z"` |
| `details_url` | Безопасная ссылка на подробности | `string` / absolute https URL | Ссылка не создается | `"https://example.invalid/item/1042"` |

## Что менять

В Meta укажите свой датасет. В Sources сопоставьте поля с именами из примера. Оформление можно изменить в блоке CUSTOMIZE.

## Файлы

- [`meta.json`](code/ru/meta.json)
- [`params.js`](code/ru/params.js)
- [`sources.js`](code/ru/sources.js)
- [`prepare.js`](code/ru/prepare.js)
- [`config.js`](code/ru/config.js)
- [`schema.json`](code/ru/schema.json)
- [`example_input.json`](code/ru/example_input.json)
