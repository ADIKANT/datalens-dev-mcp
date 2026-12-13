# Динамический селектор

**Русский** · [English](README_en.md)

[← Cookbook](../../README.md) · [Web](https://adikant.github.io/datalens-dev-mcp/recipes/dynamic-selector/?lang=ru)

![Динамический селектор](preview.svg)

Выберите сегмент из справочника. Если нужного варианта нет, проверьте, возвращает ли источник его ключ.

## Когда использовать

Обновлять список вариантов вместе с данными.

## Особенности поведения

Повторяющиеся значения value удаляются. Поле title может быть пустым.

## Контракт Sources

| Alias | Назначение | Тип / формат | Поведение null | Пример |
| --- | --- | --- | --- | --- |
| `value` | Стабильное значение варианта, записываемое в Params | `string` / stable option key | Вариант отбрасывается | `"segment_a"` |
| `title` | Отображаемая подпись варианта | `string` / display label | Используется value | `"Сегмент A"` |

## Что менять

В Meta укажите датасет со списком значений. Сверьте имена полей в Sources и параметры в Controls.

## Файлы

- [`meta.json`](code/ru/meta.json)
- [`params.js`](code/ru/params.js)
- [`sources.js`](code/ru/sources.js)
- [`controls.js`](code/ru/controls.js)
- [`schema.json`](code/ru/schema.json)
- [`example_input.json`](code/ru/example_input.json)
