# Гистограмма

**Русский** · [English](README_en.md)

[← Cookbook](../../README.md) · [Web](https://adikant.github.io/datalens-dev-mcp/recipes/histogram/?lang=ru)

![Гистограмма](preview.svg)

Самый высокий столбец указывает на самый частый диапазон. Посмотрите, в какую сторону тянется ряд редких значений.

## Когда использовать

Оценить распределение наблюдений по равным интервалам.

## Особенности поведения

Заранее задайте границы интервалов. В label передайте подпись, в value число наблюдений.

## Контракт Sources

| Alias | Назначение | Тип / формат | Поведение null | Пример |
| --- | --- | --- | --- | --- |
| `label` | Отображаемая категория | `string` / display label | Строка отбрасывается | `"Категория A"` |
| `value` | Числовое значение отметки | `number` / finite number | Разрыв линии или пропуск отметки | `42` |
| `x` | Координата по горизонтальной оси | `number` / finite number | Точка отбрасывается | `24` |
| `y` | Координата по вертикальной оси | `number` / finite number | Точка отбрасывается | `68` |
| `size` | Относительная площадь пузырька | `number` / positive finite number | Точка отбрасывается | `34` |
| `min` | Минимум распределения | `number` / finite number | Группа отбрасывается | `10` |
| `q1` | Первый квартиль | `number` / finite number | Группа отбрасывается | `22` |
| `median` | Медиана | `number` / finite number | Группа отбрасывается | `31` |
| `q3` | Третий квартиль | `number` / finite number | Группа отбрасывается | `44` |
| `max` | Максимум распределения | `number` / finite number | Группа отбрасывается | `63` |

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
