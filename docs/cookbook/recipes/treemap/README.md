# Иерархическая карта

**Русский** · [English](README_en.md)

[← Cookbook](../../README.md) · [Web](https://adikant.github.io/datalens-dev-mcp/recipes/treemap/?lang=ru)

![Иерархическая карта](preview.svg)

Чем больше площадь прямоугольника, тем больше вклад категории в итог. Мелкие категории могут остаться без подписи.

## Когда использовать

Оценить, какая часть общего объема приходится на несколько крупных категорий.

## Особенности поведения

При нехватке места скрывается подпись, а прямоугольник остается видимым.

## Контракт Sources

| Alias | Назначение | Тип / формат | Поведение null | Пример |
| --- | --- | --- | --- | --- |
| `label` | Отображаемая категория | `string` / display label | Строка отбрасывается | `"Категория A"` |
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
