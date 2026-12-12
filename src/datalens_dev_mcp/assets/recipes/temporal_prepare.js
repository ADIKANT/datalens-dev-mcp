// Календарная сетка в UTC сохраняет наблюдаемые нули и разрывы временного ряда.
// Итоговые значения KPI приходят из источника и здесь не пересчитываются.
module.exports = function prepareTime(data, date, recipe) {
  if (!data || typeof data !== 'object') return data;
  const kpi = recipe === 'kpi_sparkline';
  const labels = kpi ? (data.points || []).map(point => point.date) : (data.categories || []);
  const mode = date.mode || 'auto';
  if (!['auto', 'calendar', 'temporal', 'ordinal'].includes(mode)) {
    throw new Error('date.mode must be auto, calendar, temporal or ordinal');
  }
  const grains = ['day', 'week', 'month', 'quarter', 'year'];
  let granularity = date.granularity || (grains.includes(data.grain) ? data.grain : null);
  if (granularity && granularity !== 'auto' && !grains.includes(granularity)) {
    throw new Error('date.granularity must be auto, day, week, month, quarter or year');
  }
  if (mode === 'ordinal' || !labels.length) return {
    ...data,
    time_mode: 'ordinal'
  };

  // Проверяем календарные даты до сортировки. JS иногда переносит 31 февраля в март.
  function timestampOf(label) {
    if (typeof label !== 'string' || !/^\d{4}-\d{2}-\d{2}(?:T.*)?$/.test(label)) return NaN;
    const day = label.slice(0, 10);
    const time = Date.parse(day);
    if (!Number.isFinite(time) || new Date(time).toISOString().slice(0, 10) !== day) {
      throw new Error('Invalid calendar date');
    }
    return Date.parse(label);
  }
  const timestamps = labels.map(timestampOf);
  if (timestamps.some(value => !Number.isFinite(value))) {
    if (mode !== 'auto' || date.granularity) {
      throw new Error('calendar dates must be ISO dates or timestamps');
    }
    return {
      ...data,
      time_mode: 'ordinal'
    };
  }
  if (new Set(timestamps).size !== timestamps.length) {
    throw new Error('calendar series requires one observation per timestamp');
  }

  const indices = timestamps.map((_, i) => i).sort((a, b) => timestamps[a] - timestamps[b]);
  const dayMs = 86400000;
  const auto = granularity === 'auto';
  if (auto) {
    const first = timestamps[indices[0]];
    const last = timestamps[indices[indices.length - 1]];
    const days = Math.floor(last / dayMs) - Math.floor(first / dayMs) + 1;
    granularity = days <= 14 ? 'day' : days <= 60 ? 'week' : 'month';
  }

  // В автоматическом режиме границы недель идут по понедельникам, месяцев по первому дню.
  function bucketStart(time) {
    if (!auto) return time;
    const d = new Date(time);
    d.setUTCHours(0, 0, 0, 0);
    if (granularity === 'week') d.setUTCDate(d.getUTCDate() - (d.getUTCDay() + 6) % 7);
    if (granularity === 'month') d.setUTCDate(1);
    return d.getTime();
  }
  const groups = new Map();
  for (const i of indices) {
    const bucket = bucketStart(timestamps[i]);
    if (!groups.has(bucket)) groups.set(bucket, []);
    groups.get(bucket).push(i);
  }
  let grid = Array.from(groups.keys());

  // Добавляем месяцы, а не фиксированное число дней. Это учитывает високосные годы.
  function next(time) {
    if (granularity === 'day') return time + dayMs;
    if (granularity === 'week') return time + 7 * dayMs;
    const d = new Date(time);
    const step = {
      month: 1,
      quarter: 3,
      year: 12
    } [granularity];
    if (d.getUTCDate() !== 1 || d.getUTCMonth() % step) {
      throw new Error('Calendar grid requires dates at the start of the selected period');
    }
    d.setUTCMonth(d.getUTCMonth() + step);
    return d.getTime();
  }
  const calendar = granularity && (mode !== 'temporal' || auto);
  if (calendar) {
    const start = grid[0],
      end = grid[grid.length - 1];
    grid = [];
    for (let time = start; time <= end; time = next(time)) {
      if (grid.length >= 10000) throw new Error('calendar grid exceeds 10000 periods');
      grid.push(time);
    }
    const expected = new Set(grid);
    if (Array.from(groups.keys()).some(time => !expected.has(time))) {
      throw new Error('observations do not align with date.granularity');
    }
  }

  // Объединяем точки только по явно указанному правилу. Не суммируем доли по умолчанию.
  function aligned(values, aggregation = date.aggregation) {
    return grid.map(time => {
      const hits = groups.get(time) || [];
      if (!hits.length) return null;
      if (hits.length === 1) return values[hits[0]];
      const numbers = hits.map(i => values[i]).filter(value => value != null);
      if (!numbers.length) return null;
      if (!numbers.every(Number.isFinite)) throw new Error('Expected numeric observations');
      if (aggregation === 'sum') return numbers.reduce((total, value) => total + value, 0);
      if (aggregation === 'min') return Math.min(...numbers);
      if (aggregation === 'max') return Math.max(...numbers);
      if (aggregation === 'last') return numbers[numbers.length - 1];
      if (aggregation === 'first') return numbers[0];
      throw new Error(
        'Auto grouping requires an explicit aggregation or source-computed totals');
    });
  }
  const outputMode = calendar ? 'ordinal' : 'temporal';
  const metadata = {
    time_mode: outputMode,
    ...(granularity ? {
      grain: granularity
    } : {})
  };
  const dates = grid.map(time => {
    if (!auto && groups.has(time)) return labels[groups.get(time)[0]];
    return new Date(time).toISOString().slice(0, 10);
  });
  if (kpi) {
    const values = aligned(data.points.map(point => point.value));
    const points = grid.map((timestamp, i) => {
      const hits = groups.get(timestamp) || [];
      const source = hits.length === 1 ? data.points[hits[0]] : {};
      return {
        ...source,
        date: dates[i],
        value: values[i],
        timestamp
      };
    });
    return {
      ...data,
      ...metadata,
      points
    };
  }

  // Сдвигаем текущий и сопоставимый ряды вместе с их подписями.
  function ranges(source) {
    return grid.map(time => {
      const hits = groups.get(time) || [];
      if (!hits.length) return null;
      const start = source[hits[0]];
      const end = source[hits[hits.length - 1]];
      return start === end ? start : [start, end].filter(Boolean).join(' — ');
    });
  }
  const series = (data.series || []).map(item => {
    const values = aligned(item.values, item.aggregation);
    if (!item.comparisonValues) return {
      ...item,
      values
    };
    const comparisonValues = aligned(item.comparisonValues, item.aggregation);
    return {
      ...item,
      values,
      comparisonValues
    };
  });
  const result = {
    ...data,
    ...metadata,
    timestamps: grid,
    categories: dates,
    series
  };
  if (auto) result.currentRanges = ranges(labels);
  for (const key of ['comparisonCategories', 'currentRanges', 'comparisonRanges']) {
    if (Array.isArray(data[key])) result[key] = ranges(data[key]);
  }
  return result;
};
