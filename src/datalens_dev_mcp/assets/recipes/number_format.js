// Сохраняем заданную точность, если она уже позволяет различить величины.
function displayPrecision(options, format, unit) {
  if (format === 'fraction' || format === 'percent' || unit === '%') {
    return options.labels?.percent_precision ?? 0;
  }
  const custom = /^decimal(\d|10)$/.exec(format);
  return custom ? Number(custom[1]) : 0;
}

// Округляем только подпись. Расчеты и сортировка используют исходное значение.
// У доли единица означает 100%, у готового процента она означает 1%.
function displayNumber(value, options, format, unit = '', digits) {
  if (value == null || value === '' || typeof value === 'boolean') return '—';
  if (typeof value === 'string' && value.trim() === '') return '—';
  const fraction = format === 'fraction';
  const percent = fraction || format === 'percent' || unit === '%';
  const numeric = Number(value) * (fraction ? 100 : 1);
  if (!Number.isFinite(numeric)) return '—';

  if (digits == null && percent && options.labels?.small_percent !== false &&
    numeric > 0 && numeric < 1) return '<1%';
  let places = digits ?? displayPrecision(options, format, unit);

  // Небольшая ненулевая стоимость или задержка не должна стать визуальным нулем.
  const magnitude = Math.abs(numeric);
  if (percent && options.labels?.adaptive_percent && digits == null && magnitude > 0 &&
    magnitude < 0.1) places = Math.max(places, 2);
  if (magnitude > 0 && Number(magnitude.toFixed(places)) === 0) {
    places = Math.min(15, Math.ceil(-Math.log10(magnitude)) + 1);
  }
  const rounded = magnitude.toFixed(places);
  const exact = magnitude && Number(rounded) === 0 ? magnitude.toExponential(1) : rounded;
  const [whole, decimals] = exact.split('.');
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
  const separator = options.locale === 'en' ? '.' : ',';
  const sign = numeric < 0 ? '-' : '';
  const suffix = percent ? '%' : unit ? ' ' + unit : '';
  return sign + grouped + (decimals ? separator + decimals : '') + suffix;
}

// Единица уже задана в миллионах. Для крупных сумм округляем только видимую подпись.
// Сохраняем точность малых сумм, пороговых сравнений, процентов и немонетарных величин.
function compactAmount(value, options, format, unit, suffix, original) {
  if (options.labels?.compact_volume && Number.isFinite(value) &&
    format !== 'fraction' && format !== 'percent') {
    const digits = Math.abs(value) >= 100 || Number.isInteger(value) ? 0 : 1;
    return displayNumber(value, options, format, suffix, digits);
  }
  if (!options.labels?.compact_millions || !Number.isFinite(value) ||
    format === 'fraction' || format === 'percent' || (value !== 0 && Math.abs(value) < 100)) {
    return original;
  }
  const millions = /^(млн\s*(?:₽|руб\.?|рублей|RUB|USD|EUR|\$|€)|(?:USD|EUR|RUB)\s+million)$/i;
  return millions.test(String(unit).trim()) ?
    displayNumber(value, options, format, suffix, 0) : original;
}
