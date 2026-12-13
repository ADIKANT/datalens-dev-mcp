# Широкая детальная таблица

**Русский** · [English](README_en.md)

[← Cookbook](../../README.md) · [Web](https://adikant.github.io/datalens-dev-mcp/recipes/detail-table/?lang=ru)

![Широкая детальная таблица](preview.svg)

Найдите нужный объект по ключу и прокрутите строку вправо. Закрепленные колонки помогают сверить значения с тем же объектом.

## Когда использовать

Проверить подробности по конкретной записи.

## Особенности поведения

Заголовки содержат подсказки. Прокрутка открывает остальные столбцы, переключение страниц открывает следующие записи.

## Контракт Sources

| Alias | Назначение | Тип / формат | Поведение null | Пример |
| --- | --- | --- | --- | --- |
| `entity_id` | Стабильный идентификатор строки | `string` / stable identifier | Строка отбрасывается | `"OBJ-1042"` |
| `entity_name` | Название объекта | `string` / display text | Показывается entity_id | `"Объект 1042"` |
| `status` | Технический ключ состояния | `string` / status key | Используется нейтральное оформление | `"ready"` |
| `owner` | Ответственный владелец | `string` / display text | Показывается тире | `"Команда A"` |
| `updated_at` | Время последнего изменения | `string` / ISO-8601 datetime | Показывается «нет данных» | `"2026-01-05T12:30:00Z"` |
| `amount` | Числовая сумма для форматирования | `number` / finite number | Показывается тире | `1250.5` |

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
