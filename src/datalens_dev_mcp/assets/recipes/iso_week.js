// Год недели определяет четверг. Граница года может пройти в декабре.
function isoWeek(date, en) {
  const day = String(date).slice(0, 10);
  const d = new Date(day);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day) || !Number.isFinite(+d) ||
    d.toISOString().slice(0, 10) !== day) return '';
  d.setUTCDate(d.getUTCDate() + 3 - (d.getUTCDay() + 6) % 7);
  const year = d.getUTCFullYear();
  const number = 1 + Math.floor((+d - Date.UTC(year, 0, 1)) / 604800000);
  const week = String(number).padStart(2, '0');
  return en ? year + '-W' + week : '№' + week + ' ' + year;
}

// У недельного итога дата понедельника обозначает начало интервала.
// Для неполной недели источник передает фактические границы, даже если это один день.
function weekBounds(value) {
  const start = String(value || '');
  if (!/^\d{4}-\d{2}-\d{2}$/.test(start)) return value;
  const date = new Date(start);
  if (date.getUTCDay() !== 1 || date.toISOString().slice(0, 10) !== start) return value;
  date.setUTCDate(date.getUTCDate() + 6);
  return start + ' — ' + date.toISOString().slice(0, 10);
}

// Короткое название интервала не теряет год на границе декабря и января.
function shortRange(value) {
  const days = String(value || '').split(' — ');
  if (!days.every(day => /^\d{4}-\d{2}-\d{2}$/.test(day))) return value;
  return [...new Set(days)].map(day => day.slice(8, 10) + '.' + day.slice(5, 7) +
    '.' + day.slice(2, 4)).join('–');
}

// Фактические даты важнее границ полной недели.
function weekDates(week) {
  const start = week.observed_from || week.date_from;
  let end = week.observed_to || week.date_to;
  if (!end && !week.observed_from && !week.label) {
    end = String(weekBounds(start) || '').split(' — ')[1];
  }
  return [...new Set([start, end].filter(Boolean))];
}
