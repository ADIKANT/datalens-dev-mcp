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
