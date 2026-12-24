/**
 * Укажите датасет в Meta и свяжите поля с именами из примера.
 * Route: editor_advanced. Имена полей и параметров совпадают с кодом примера.
 */
const {buildSource} = require('libs/dataset/v2');

module.exports = {
  rows: buildSource({
    datasetId: Editor.getId('dataset'),
    columns: ["current_value", "comparator_value", "sparkline"],
  }),
};
