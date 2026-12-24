# Показатель: дельта и тренд

**Русский** · [English](README_en.md)

[← Cookbook](../../README.md) · [Web](https://adikant.github.io/datalens-dev-mcp/recipes/kpi-value-delta-sparkline/?lang=ru)

![Показатель: дельта и тренд](preview.svg)

Сначала оцените отклонение от базы. По линии проверьте, сохранялось ли направление изменения весь период.

## Когда использовать

Проверить, насколько устойчив рост или спад показателя.

## Особенности поведения

Подсказка раскрывает значения по времени. Базу сравнения задает comparator_value.

## Контракт Sources

| Alias | Назначение | Тип / формат | Поведение null | Пример |
| --- | --- | --- | --- | --- |
| `current_value` | Текущее значение показателя | `number` / finite number | Показывается состояние без данных | `128` |
| `comparator_value` | Явное значение для сравнения | `number` / finite number | Дельта не рассчитывается | `120` |
| `sparkline` | Последовательность значений мини-графика | `string` / JSON number array | Мини-график скрывается | `"[82,91,97,104,128]"` |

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
