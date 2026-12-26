const precision = data.precision ?? presentation.labels.precision;
const units = data.unit ?? presentation.labels.unit;
const format = data.format || (data.unit == null && presentation.labels.value_scale) ||
  (units === '%' ? 'percent' : 'decimal' + (Number.isInteger(precision) ? precision : 0));
const missing = settings.missing_label || (en ? 'No observations' :
  'Нет наблюдений');
// Пропуски объясняем в подсказке, нули подписываем в ячейке.
const text = value => {
  if (value === null) return missing;
  const digits = Number.isInteger(data.precision) ? data.precision : undefined;
  const shown = displayNumber(value, presentation, format, '', digits);
  if (!data.signed) return shown;
  return (value > 0 ? '+' : '') + shown.replace(/^-/, '−');
};
const unit = ['from_field', 'count', '%'].includes(units) ? '' : units;
const measure = data.metricLabel || metricLabel || presentation.visible_title?.text || (en ?
  'Value' :
  'Значение');
