// Округляем только подпись. Расчёты и сортировка используют исходное значение.
// У доли единица означает 100%, у готового процента она означает 1%.
function displayNumber(value, options, format, unit = '') {
  if (value == null || value === '' || typeof value === 'boolean') return '—';
  if (typeof value === 'string' && value.trim() === '') return '—';
  const fraction = format === 'fraction';
  const percent = fraction || format === 'percent' || unit === '%';
  const numeric = Number(value) * (fraction ? 100 : 1);
  if (!Number.isFinite(numeric)) return '—';

  const labels = options.labels || {};
  const custom = /^decimal(\d|10)$/.exec(format);
  let places = custom ? Number(custom[1]) : 0;
  if (percent) {
    if (labels.small_percent !== false && numeric > 0 && numeric < 1) return '<1%';
    places = labels.percent_precision ?? 0;
  }

  // Небольшая ненулевая стоимость или задержка не должна стать визуальным нулём.
  const magnitude = Math.abs(numeric);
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
