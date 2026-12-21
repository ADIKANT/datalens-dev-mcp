// Подписи сравниваемых величин должны объяснять знак и размер изменения.
function comparisonValues(current, previous, options, format, unit = '') {
  const pair = [current, previous];
  const show = digits => pair.map(value => Number.isFinite(value) ?
    displayNumber(value, options, format, unit, digits) : '—');
  const normal = show();
  if (!pair.every(Number.isFinite) || current === previous) return normal;

  // По разные стороны границы округления малый сдвиг выглядит как целая единица.
  const gap = Math.abs(current - previous) * (format === 'fraction' ? 100 : 1);
  const base = displayPrecision(options, format, unit);
  if (gap >= 10 ** -base && normal[0] !== normal[1]) return normal;
  // Устраняем погрешность вычитания около степеней десяти.
  const distance = Number(gap.toPrecision(12));
  const digits = Math.min(15, Math.max(base, Math.ceil(-Math.log10(distance))));
  return show(digits);
}

// Для изменения показываем знак и число. Обозначение «меньше 1%» оставляем для доли.
function displayChange(value, options, format = 'percent', unit = '') {
  if (!Number.isFinite(value)) return '—';
  const sign = value > 0 ? '+' : '';
  const size = Math.abs(value);
  if (options.labels?.adaptive_percent && (format === 'percent' || unit === 'п. п.' ||
      unit === 'pp')) {
    const distance = Number(size.toPrecision(12));
    const places = distance > 0 && distance < 0.1 ?
      Math.min(15, Math.max(2, Math.ceil(-Math.log10(distance)))) : 1;
    return sign + displayNumber(value, options, format, unit, places);
  }
  if (!size || size >= 1) return sign + displayNumber(value, options, format, unit);

  // Два значащих разряда сохраняют малые изменения и направление у порога.
  const base = displayPrecision(options, format, unit);
  const digits = Math.min(15, Math.max(base, 1 - Math.floor(Math.log10(size))));
  const text = displayNumber(value, options, format, '', digits);
  const compact = base || text.includes('e') || !/[.,]/.test(text) ? text :
    text.replace(/0+(?=%?$)/, '').replace(/[.,](?=%?$)/, '');
  return sign + compact + (unit ? ' ' + unit : '');
}
