// Календарная дата уже относится к нужному дню. Часовой пояс применяем только к моменту.
function projectDay(timeZone) {
  if (typeof Intl === 'undefined' || !Intl.DateTimeFormat) {
    throw new Error('This runtime needs calendar dates converted at the source');
  }
  const format = new Intl.DateTimeFormat('en-US', {
    timeZone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit'
  });
  // Сначала проверяем исходный день, чтобы 31 февраля не превратилось в дату марта.
  return value => {
    const raw = String(value);
    const day = raw.slice(0, 10);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(day) || !Number.isFinite(Date.parse(raw)) ||
      new Date(day).toISOString().slice(0, 10) !== day) {
      throw new Error('Invalid calendar day');
    }
    if (raw === day) return raw;
    if (!/^T\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:\d\d)$/.test(raw.slice(10))) {
      throw new Error('Use a date or an ISO timestamp with an explicit UTC offset');
    }
    const parts = {};
    for (const part of format.formatToParts(new Date(raw))) parts[part.type] = part.value;
    return parts.year + '-' + parts.month + '-' + parts.day;
  };
}
