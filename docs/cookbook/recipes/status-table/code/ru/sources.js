/**
 * Укажите датасет в Meta и свяжите поля с именами из примера.
 * Route: editor_table. Имена полей и параметров совпадают с кодом примера.
 */
const {buildSource} = require('libs/dataset/v2');

module.exports = {
  rows: buildSource({
    datasetId: Editor.getId('dataset'),
    columns: ["entity_id", "item", "status", "updated_at", "details_url"],
  }),
};
