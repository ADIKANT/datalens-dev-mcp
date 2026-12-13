# Несколько временных рядов

**Русский** · [English](README_en.md)

[← Cookbook](../../README.md) · [Web](https://adikant.github.io/datalens-dev-mcp/recipes/multiline-chart/?lang=ru)

![Несколько временных рядов](preview.svg)

Найдите участки, где линии расходятся. Сопоставьте значения на одну дату и проверьте, какой ряд изменился сильнее.

## Когда использовать

Сравнить несколько показателей в одних единицах за одинаковые периоды.

## Особенности поведения

Имена в легенде берутся из metric. Пропуски учитываются отдельно для каждого ряда.

## Контракт Sources

| Alias | Назначение | Тип / формат | Поведение null | Пример |
| --- | --- | --- | --- | --- |
| `bucket` | Начало отображаемого временного интервала после группировки — например дня, недели или месяца. Значения должны сортироваться по времени. | `string` / ISO date or interval key | Строка отбрасывается | `"2026-01-01"` |
| `metric` | Имя серии или показателя | `string` / label | Используется заголовок чарта | `"Объем"` |
| `value` | Числовое значение отметки | `number` / finite number | Разрыв линии или пропуск отметки | `42` |

## Что менять

В Meta укажите свой датасет. В Sources сопоставьте поля с именами из примера. Оформление можно изменить в блоке CUSTOMIZE.

## Файлы

- [`meta.json`](code/ru/meta.json)
- [`params.js`](code/ru/params.js)
- [`sources.js`](code/ru/sources.js)
- [`controls.js`](code/ru/controls.js)
- [`prepare.js`](code/ru/prepare.js)
- [`schema.json`](code/ru/schema.json)
- [`example_input.json`](code/ru/example_input.json)
