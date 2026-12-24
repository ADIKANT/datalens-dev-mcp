# Сгруппированная сводная таблица

**Русский** · [English](README_en.md)

[← Cookbook](../../README.md) · [Web](https://adikant.github.io/datalens-dev-mcp/recipes/grouped-summary-table/?lang=ru)

![Сгруппированная сводная таблица](preview.svg)

Сравните долю выполнения и число оставшихся задач. При одинаковом проценте объем работы может заметно отличаться.

## Когда использовать

Сопоставить прогресс групп с разным общим числом задач.

## Особенности поведения

В группе «Выполнение» рядом отображаются completed, total и progress. Заголовки объединяет head.sub.

## Контракт Sources

| Alias | Назначение | Тип / формат | Поведение null | Пример |
| --- | --- | --- | --- | --- |
| `category` | Категория верхнего уровня | `string` / display label | Строка отбрасывается | `"Группа A"` |
| `completed` | Выполненная часть | `number` / non-negative number | Используется 0 | `72` |
| `total` | Общий объем для progress | `number` / positive number | Progress не рассчитывается | `100` |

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
