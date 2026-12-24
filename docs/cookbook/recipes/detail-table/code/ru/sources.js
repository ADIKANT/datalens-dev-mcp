/**
 * Укажите датасет в Meta и свяжите поля с именами из примера.
 * Route: editor_table. Имена полей и параметров совпадают с кодом примера.
 */
const {buildSource} = require('libs/dataset/v2');

module.exports = {
  rows: buildSource({
    datasetId: Editor.getId('dataset'),
    columns: ["entity_id", "entity_name", "status", "owner", "updated_at", "amount"],
  }),
};
