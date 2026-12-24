# Линейный тренд

**Русский** · [English](README_en.md)

[← Cookbook](../../README.md) · [Web](https://adikant.github.io/datalens-dev-mcp/recipes/line-chart/?lang=ru)

![Линейный тренд](preview.svg)

Сравните соседние точки и найдите смену направления. Разрыв означает, что за часть периода нет наблюдений.

## Когда использовать

Проследить изменение показателя по дням, неделям или месяцам.

## Особенности поведения

Отсортируйте даты в Sources и оставьте null в периодах без наблюдений.

## Контракт Sources

| Alias | Назначение | Тип / формат | Поведение null | Пример |
| --- | --- | --- | --- | --- |
| `bucket` | Начало отображаемого временного интервала после группировки — например дня, недели или месяца. Значения должны сортироваться по времени. | `string` / ISO date or interval key | Строка отбрасывается | `"2026-01-01"` |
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
