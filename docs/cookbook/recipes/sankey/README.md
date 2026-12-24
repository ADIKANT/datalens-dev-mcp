# Диаграмма потоков

**Русский** · [English](README_en.md)

[← Cookbook](../../README.md) · [Web](https://adikant.github.io/datalens-dev-mcp/recipes/sankey/?lang=ru)

![Диаграмма потоков](preview.svg)

Проследите, куда уходит основной поток из выбранного узла. Чем шире связь, тем больше объем переходов.

## Когда использовать

Увидеть, как объекты распределяются между следующими этапами.

## Особенности поведения

Каждая связь идет от source к target. Для циклических переходов разделите узлы по шагам в Sources.

## Контракт Sources

| Alias | Назначение | Тип / формат | Поведение null | Пример |
| --- | --- | --- | --- | --- |
| `source` | Исходный узел потока | `string` / node label | Поток считается некорректным | `"Новый"` |
| `target` | Целевой узел потока | `string` / node label | Поток считается некорректным | `"В работе"` |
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
