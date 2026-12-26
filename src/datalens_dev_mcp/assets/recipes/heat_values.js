const precision = Number.isInteger(presentation.labels.precision) ?
  presentation.labels.precision : 0;
const format = data.format || presentation.labels.value_scale || (presentation
  .labels.unit === '%' ? 'percent' :
  'decimal' + precision);
const missing = settings.missing_label || (en ? 'No observations' :
  'Нет наблюдений');
// Пропуски объясняем в подсказке, нули подписываем в ячейке.
const text = value => value === null ? missing : displayNumber(value, presentation,
  format);
const unit = ['from_field', 'count', '%'].includes(presentation.labels.unit) ?
  '' : presentation.labels.unit;
const measure = metricLabel || presentation.visible_title?.text || (en ? 'Value' :
  'Значение');
