# Показатель: значение и тренд

**Русский** · [English](README_en.md)

[← Cookbook](../../README.md) · [Web](https://adikant.github.io/datalens-dev-mcp/recipes/kpi-value-sparkline/?lang=ru)

![Показатель: значение и тренд](preview.svg)

Сопоставьте текущее значение с ходом линии. Так видно, возник ли скачок в конце периода или показатель менялся постепенно.

## Когда использовать

Показать текущий результат и его динамику в одной карточке.

## Особенности поведения

Передавайте точки sparkline по времени. Пропуски не заменяются нулями.

## Контракт Sources

| Alias | Назначение | Тип / формат | Поведение null | Пример |
| --- | --- | --- | --- | --- |
| `current_value` | Текущее значение показателя | `number` / finite number | Показывается состояние без данных | `128` |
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
