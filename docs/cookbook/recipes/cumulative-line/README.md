# Накопительная линия

**Русский** · [English](README_en.md)

[← Cookbook](../../README.md) · [Web](https://adikant.github.io/datalens-dev-mcp/recipes/cumulative-line/?lang=ru)

![Накопительная линия](preview.svg)

Крутой подъем означает большой прирост за интервал. Горизонтальный участок показывает, что накопленный итог не изменился.

## Когда использовать

Проследить, как с начала периода накапливались поступления или рос объем выполненной работы.

## Особенности поведения

В increment передавайте изменение за каждый интервал. Prepare сортирует даты и складывает изменения по порядку.

## Контракт Sources

| Alias | Назначение | Тип / формат | Поведение null | Пример |
| --- | --- | --- | --- | --- |
| `bucket` | Начало отображаемого временного интервала после группировки — например дня, недели или месяца. Значения должны сортироваться по времени. | `string` / ISO date or interval key | Строка отбрасывается | `"2026-01-01"` |
| `increment` | Изменение за временной интервал, которое Prepare прибавляет к накопительному итогу | `number` / finite non-zero number | Строка отбрасывается; нулевые изменения допускаются только после осознанного изменения контракта | `12` |

## Что менять

Внешний источник не нужен. Оставьте Sources пустым и сверьте имена параметров в Controls и Params.

## Файлы

- [`meta.json`](code/ru/meta.json)
- [`params.js`](code/ru/params.js)
- [`sources.js`](code/ru/sources.js)
- [`controls.js`](code/ru/controls.js)
- [`prepare.js`](code/ru/prepare.js)
- [`schema.json`](code/ru/schema.json)
- [`example_input.json`](code/ru/example_input.json)
