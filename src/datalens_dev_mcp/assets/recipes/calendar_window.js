// Для календарной карточки нужны дневные суммы и полная история обоих интервалов.
// День без операций источник передает нулем. Пропуск нельзя подменять нулем.
function calendarWindow(data, windowSpec, locale, timeZone) {
  // @include isoWeek
  const empty = {
    value: null,
    previous: null,
    points: [],
    state: 'no_data'
  };
  if (data?.state && data.state !== 'ready') return {
    ...empty,
    state: data.state,
    coverage: data.coverage
  };
  if (!Array.isArray(data?.rows)) throw new Error('Expected daily rows');
  if (!data.rows.length) return empty;
  const oneDay = 86400000;
  const localDay = timeZone ? projectDay(timeZone) : null;
  const iso = timestamp => new Date(timestamp).toISOString().slice(0, 10);

  // Сравнение с исходной датой отсекает несуществующие дни.
  function timestamp(date) {
    const day = localDay ? localDay(date) : String(date).slice(0, 10);
    const t = Date.parse(day);
    if (!Number.isFinite(t) || iso(t) !== day) throw new Error('Invalid daily date');
    return t;
  }
  const byDay = new Map();
  let latest = -Infinity;
  for (const row of data.rows) {
    const t = timestamp(row.date);
    if (byDay.has(t)) throw new Error('Expected one total per calendar day');
    const v = row.value;
    const n = v == null || String(v).trim() === '' ? null : Number(v);
    if (n !== null && (!Number.isFinite(n) || typeof v === 'boolean')) {
      throw new Error('Expected numeric daily amounts');
    }
    byDay.set(t, n);
    latest = Math.max(latest, t);
  }
  const selected = Editor.getParams?.()?.[windowSpec.parameter || 'as_of'];
  let asOf = (Array.isArray(selected) ? selected[selected.length - 1] : selected) ||
    windowSpec.as_of;
  if (String(asOf).startsWith('__interval_')) asOf = Editor.resolveInterval(asOf).to;
  if (String(asOf).startsWith('__relative_')) asOf = Editor.resolveRelative(asOf);
  const end = asOf ? Math.min(timestamp(asOf), latest) : latest;
  const date = new Date(end);
  const year = date.getUTCFullYear();
  const month = date.getUTCMonth();
  const monday = end - (date.getUTCDay() + 6) % 7 * oneDay;
  const monthStart = offset => Date.UTC(year, month + offset, 1);
  const kind = windowSpec.window;
  let from, to, previousFrom, previousTo;
  if (kind === 'day') {
    from = to = end;
    previousFrom = previousTo = end - oneDay;
  } else if (kind === 'last_week' || kind === 'wtd') {
    from = kind === 'wtd' ? monday : monday - 7 * oneDay;
    to = kind === 'wtd' ? end : monday - oneDay;
    previousFrom = from - 7 * oneDay;
    previousTo = to - 7 * oneDay;
  } else if (kind === 'last_month') {
    from = monthStart(-1);
    to = monthStart(0) - oneDay;
    previousFrom = monthStart(-2);
    previousTo = from - oneDay;
  } else {
    // Закрытый месяц сопоставляем с полным предыдущим. При неполном срезе
    // берем тот же день с поправкой на февраль и разную длину месяцев.
    const span = {
      mtd: 1,
      qtd: 3,
      ytd: 12
    } [kind];
    const offset = -(month % span);
    from = monthStart(offset);
    to = end;
    previousFrom = monthStart(offset - span);
    const priorMonthEnd = monthStart(1 - span) - oneDay;
    previousTo = end + oneDay === monthStart(offset + span) ? from - oneDay :
      Math.min(priorMonthEnd, monthStart(-span) + (date.getUTCDate() - 1) * oneDay);
  }

  // Если хотя бы один день неизвестен, итог за период неполный.
  function points(start, finish) {
    const rows = [];
    for (let t = start; t <= finish; t += oneDay) {
      if (!Number.isFinite(byDay.get(t))) return null;
      rows.push({
        date: iso(t),
        value: byDay.get(t)
      });
    }
    return rows;
  }
  const current = points(from, to);
  if (!current) return {
    ...empty,
    state: 'incomplete'
  };
  const prior = points(previousFrom, previousTo);
  // У пустой базы нет суммы для сравнения.
  const total = series => series ? series.reduce((sum, row) => sum + row.value, 0) : null;

  // Для недели показываем ее год, даже если начало приходится на декабрь.
  function caption(start, finish) {
    const a = iso(start),
      b = iso(finish);
    const short = d => d.slice(8) + '.' + d.slice(5, 7);
    const week = kind === 'last_week' || kind === 'wtd' ? isoWeek(a, locale === 'en') + '  ' : '';
    const bounds = a === b ? short(a) : short(a) + '–' + short(b);
    return week + bounds + (week ? '' : '.' + b.slice(0, 4));
  }
  return {
    state: 'ready',
    calendar: true,
    points: current,
    value: total(current),
    previous: total(prior),
    current_period: caption(from, to),
    previous_period: caption(previousFrom, previousTo)
  };
}
