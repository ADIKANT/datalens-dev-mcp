# Диапазон дат

**Русский** · [English](README_en.md)

[← Cookbook](../../README.md) · [Web](https://adikant.github.io/datalens-dev-mcp/recipes/date-range-selector/?lang=ru)

![Диапазон дат](preview.svg)

Задайте обе границы периода. Пока введена только одна дата, графики сохраняют прежний диапазон.

## Когда использовать

Выбрать общий период для нескольких графиков.

## Особенности поведения

Свяжите начало с dateFrom, конец с dateTo. Проверьте обе даты в запросах связанных чартов.

## Контракт Sources

Внешний источник не требуется.

## Что менять

Оставьте Sources пустым и сверьте имена параметров в Controls и Params.

## Файлы

- [`meta.json`](code/ru/meta.json)
- [`params.js`](code/ru/params.js)
- [`sources.js`](code/ru/sources.js)
- [`controls.js`](code/ru/controls.js)
- [`schema.json`](code/ru/schema.json)
- [`example_input.json`](code/ru/example_input.json)
