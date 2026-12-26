// Календарная сетка в UTC сохраняет наблюдаемые нули и разрывы временного ряда.
// Итоговые значения KPI приходят из источника и здесь не пересчитываются.
function prepareTime(data, date, recipe) {
  if (!data || typeof data !== 'object') return data;
  if (data.state === 'incomplete' && data.coverage?.complete === false &&
    data.coverage.reason === 'source_row_limit') return data;
  const kpi = recipe === 'kpi_sparkline';
  // Обычный датасет возвращает строки. Каждой паре даты и серии соответствует одно значение.
  if (!kpi && Array.isArray(data.rows)) {
    const labels = new Set();
    const series = new Map();

    // Различаем пропуск и измеренный ноль.
    function number(value) {
      if (value == null || String(value).trim() === '') return null;
      if (typeof value === 'boolean' || !Number.isFinite(Number(value))) {
        throw new Error('Expected a numeric observation');
      }
      return Number(value);
    }
    for (const row of data.rows) {
      if (row.date == null || !('value' in row)) throw new Error('Expected date and value');
      const name = String(row.series ?? date.series_label ?? '');
      const label = String(row.date);
      labels.add(label);
      if (!series.has(name)) series.set(name, new Map());
      const bucket = series.get(name);
      if (bucket.has(label)) throw new Error('Expected one observation per date and series');
      bucket.set(label, row);
    }
    const categories = Array.from(labels);
    const paired = data.rows.some(row => 'target' in row);
    if (paired && (date.series_type !== 'combo' || series.size !== 1)) {
      throw new Error('Expected one actual series and one paired target');
    }
    if (categories.length * series.size > 100000) throw new Error('Too many series points');
    data = {
      state: data.state,
      currentRanges: data.currentRanges,
      comparisonRanges: data.comparisonRanges,
      comparisonCategories: data.comparisonCategories,
      grain: data.grain,
      categories,
      series: Array.from(series, ([name, items]) => {
        const spec = date.series?.[name] || {};
        const rows = categories.map(label => items.get(label));
        const previous = rows.some(row => row && 'previous' in row);
        return {
          name,
          ...(paired && date.actual_guid ? {
            guid: date.actual_guid
          } : {}),
          type: spec.type || (paired ? 'bar' : 'line'),
          role: paired ? 'actual' : spec.role,
          area: spec.area === true,
          values: rows.map(row => number(row?.value)),
          ...(previous ? {
            comparisonValues: rows.map(row => number(row?.previous))
          } : {})
        };
      })
    };
    if (paired) {
      const first = series.values().next().value;
      data.series.push({
        name: date.target_label || (date.locale === 'en' ? 'Plan' : 'План'),
        ...(date.target_guid ? {
          guid: date.target_guid
        } : {}),
        type: 'line',
        role: 'target',
        values: categories.map(label => number(first.get(label)?.target))
      });
    }
  }
  if (!kpi && date.annual_columns && data.series?.length === 2) {
    const year = /^(\d{4})(?:-01-01)?$/.exec(String(data.categories?.[0]));
    const single = year && data.categories.length === 1 && data.grain === 'year';
    data = {
      ...data,
      metricLabel: data.metricLabel || data.series[0].name || date.series_label,
      periodLabels: single ? [year[1], String(Number(year[1]) - 1)] : data.periodLabels
    };
  }
  // Форма ряда принадлежит шаблону. Источник выбирает меры и их роли.
  if (!kpi && date.series_type && data.series?.length) {
    const combo = date.series_type === 'combo';
    // Источник задает данные и смысл показателя. Отображение задают шаблон и профиль.
    function fields(record, keys) {
      if (!date.template) return record;
      const copy = {};
      for (const key of keys) {
        if (Object.prototype.hasOwnProperty.call(record, key)) copy[key] = record[key];
      }
      return copy;
    }
    let bars = 0;
    const items = data.series.map(item => {
      // Линия плана может появиться только после переключения показателя.
      const target = item.role === 'target' && item.type === 'line';
      const bar = combo ? item.role === 'actual' || (!item.role && item.type === 'bar') :
        date.series_type === 'bar' && !target;
      if (bar) bars++;
      return {
        ...fields(item, ['name', 'guid', 'role', 'values', 'comparisonValues', 'direction',
          'comparisonLegendName', 'unit', 'labelUnit', 'format', 'counts'
        ]),
        type: bar ? 'bar' : 'line',
        area: date.series_type === 'area'
      };
    });
    if (date.aggregation === 'sum' && items.some(item =>
        item.unit === '%' || ['fraction', 'percent'].includes(item.format))) {
      throw new Error('Do not add rates or shares. Compute the total at the source');
    }
    if (combo && (!bars || bars === items.length)) {
      throw new Error('Combo chart requires bar and line series. Map actual and target roles');
    }
    data = {
      ...fields(data, ['categories', 'comparisonCategories', 'currentRanges',
        'comparisonRanges',
        'state', 'grain', 'primaryFormat', 'hasCurrentData', 'metricLabel', 'periodLabels',
        'normalized', 'countLabel'
      ]),
      series: items
    };
  }
  // Одна мера за несколько периодов. Преобразуем только явно сопоставленные столбцы.
  // Подсказка и экспорт используют ту же пару периода и значения, что и ось.
  if (!kpi && data.periodLabels && data.categories?.length === 1) {
    const labels = data.periodLabels;
    const first = data.series?.[0];
    if (!Array.isArray(labels) || !first || labels.length !== data.series.length ||
      new Set(labels).size !== labels.length || !data.metricLabel ||
      !labels.every(text => typeof text === 'string' && text.trim()) ||
      data.normalized || data.stacked || !data.series.every(item =>
        item.type === 'bar' && item.unit === first.unit && item.axis === first.axis &&
        item.format === first.format && !item.comparisonValues && item.values?.length === 1)) {
      throw new Error('Expected comparable columns and one distinct period label per column');
    }
    return {
      time_mode: 'ordinal',
      state: data.state,
      hasCurrentData: data.hasCurrentData,
      metricLabel: data.metricLabel,
      primaryFormat: data.primaryFormat,
      categories: labels,
      series: [{
        ...first,
        name: data.metricLabel,
        values: data.series.map(item => item.values[0])
      }]
    };
  }
  const sourceDates = kpi ? (data.points || []).map(point => point.date) : (data.categories || []);
  if (!kpi && data.normalized && data.series?.some(item => item.counts != null)) {
    if (!data.series.every(item => Array.isArray(item.counts) &&
        item.counts.length === sourceDates.length && item.counts.every(n =>
          n == null || (Number.isFinite(n) && n >= 0)))) {
      throw new Error('Expected aligned counts for each share series');
    }
  }
  const mode = date.mode || 'auto';
  if (!['auto', 'calendar', 'temporal', 'ordinal'].includes(mode)) {
    throw new Error('date.mode must be auto, calendar, temporal or ordinal');
  }
  const grains = ['day', 'week', 'month', 'quarter', 'year'];
  // Шаг наблюдений задает источник. Первое число само по себе не означает итог месяца.
  const sourceGrain = !kpi && date.source_grain;
  const periods = sourceGrain && sourceGrain !== 'day';
  let granularity = date.granularity || sourceGrain ||
    (grains.includes(data.grain) ? data.grain : null);
  // Общий параметр меняет только серии, которым разрешена календарная агрегация.
  const shared = !kpi && Boolean(date.step_parameter);
  if (shared) {
    const selected = Editor.getParams?.()?.[date.step_parameter];
    granularity = (Array.isArray(selected) ? selected[0] : selected) || date.default_step ||
      'auto';
  }
  if (granularity && granularity !== 'auto' && !grains.includes(granularity)) {
    throw new Error('date.granularity must be auto, day, week, month, quarter or year');
  }
  if (mode === 'ordinal' && date.cumulative) throw new Error('Cumulative series needs dates');
  if (mode === 'ordinal' || !sourceDates.length) return {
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
  // Один момент может попадать в разные дни календаря проекта и UTC.
  const auto = granularity === 'auto';
  const regroup = auto || shared || Boolean(sourceGrain);
  const localDay = date.time_zone && (regroup || mode !== 'temporal') ?
    projectDay(date.time_zone) : null;
  const labels = localDay ? sourceDates.map(localDay) : sourceDates;
  const timestamps = labels.map(timestampOf);
  const chronological = localDay && regroup ? sourceDates.map(timestampOf) : timestamps;
  if (timestamps.some(value => !Number.isFinite(value))) {
    if (mode !== 'auto' || date.granularity || shared || sourceGrain || date.cumulative) {
      throw new Error('calendar dates must be ISO dates or timestamps');
    }
    return {
      ...data,
      time_mode: 'ordinal'
    };
  }
  if (new Set(chronological).size !== chronological.length) {
    throw new Error('calendar series requires one observation per timestamp');
  }

  const indices = timestamps.map((_, i) => i).sort((a, b) => chronological[a] - chronological[b]);
  const dayMs = 86400000;
  if (auto) {
    const first = timestamps[indices[0]];
    const last = timestamps[indices[indices.length - 1]];
    const days = Math.floor(last / dayMs) - Math.floor(first / dayMs) + 1;
    granularity = periods ? sourceGrain : days <= 14 ? 'day' : days <= 60 ? 'week' : 'month';
  }
  if (sourceGrain && !date.source_steps.includes(granularity)) {
    throw new Error('Selected calendar step splits source periods');
  }

  // В автоматическом режиме границы недель идут по понедельникам, месяцев по первому дню.
  function bucketStart(time) {
    if (!regroup) return time;
    const d = new Date(time);
    d.setUTCHours(0, 0, 0, 0);
    if (granularity === 'week') d.setUTCDate(d.getUTCDate() - (d.getUTCDay() + 6) % 7);
    if (granularity === 'month') d.setUTCDate(1);
    if (granularity === 'quarter') d.setUTCMonth(3 * Math.floor(d.getUTCMonth() / 3), 1);
    if (granularity === 'year') d.setUTCMonth(0, 1);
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
  function next(time, grain = granularity) {
    if (grain === 'day') return time + dayMs;
    if (grain === 'week') return time + 7 * dayMs;
    const d = new Date(time);
    const step = {
      month: 1,
      quarter: 3,
      year: 12
    } [grain];
    if (d.getUTCDate() !== 1 || d.getUTCMonth() % step) {
      throw new Error('Calendar grid requires dates at the start of the selected period');
    }
    d.setUTCMonth(d.getUTCMonth() + step);
    return d.getTime();
  }
  const calendar = granularity && (mode !== 'temporal' || regroup);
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
      if (date.cumulative && numbers.length < hits.length) return null;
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
    if (!regroup && groups.has(time)) return labels[groups.get(time)[0]];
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
        ...(regroup && hits.length ? {
          period: [...new Set([labels[hits[0]], labels[hits[hits.length - 1]]])].join(' — ')
        } : {}),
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

  // Готовые подписи периода сохраняем. Для меток времени нужен календарь проекта.
  const edge = value => localDay && /^\d{4}-\d{2}-\d{2}T/.test(value) ? localDay(value) : value;
  // Дата месячного итога обозначает весь месяц. Явные границы имеют приоритет.
  function coverage(source, explicit) {
    if (!periods || !Array.isArray(source)) return explicit || source;
    return source.map((label, i) => {
      if (label == null || String(label).includes(' — ')) return explicit?.[i] || label;
      const start = String(edge(label)).slice(0, 10);
      const time = timestampOf(start);
      if (!Number.isFinite(time) || (sourceGrain === 'week' && new Date(time).getUTCDay() !==
          1)) {
        throw new Error('Expected the first calendar day of a source period');
      }
      const end = new Date(next(time, sourceGrain) - dayMs).toISOString().slice(0, 10);
      return explicit?.[i] || start + ' — ' + end;
    });
  }
  // Сдвигаем текущий и сопоставимый ряды вместе с их подписями.
  function ranges(source) {
    return grid.map(time => {
      const hits = groups.get(time) || [];
      if (!hits.length) return null;
      const start = edge(String(source[hits[0]] ?? '').split(' — ')[0]);
      const end = edge(String(source[hits[hits.length - 1]] ?? '').split(' — ').pop());
      if (!start && !end) return null;
      return start === end ? start : [start, end].filter(Boolean).join(' — ');
    });
  }
  // Для накопительного графика пропуск не равен нулю, последующий итог неизвестен.
  function seriesValues(series, aggregation) {
    const values = aligned(series, aggregation);
    if (!date.cumulative) return values;
    let total = 0;
    return values.map(value => {
      if (!Number.isFinite(value) || total === null) return total = null;
      total += value;
      return total;
    });
  }
  const series = (data.series || []).map(item => {
    const values = seriesValues(item.values, item.aggregation);
    if (data.normalized && item.counts) {
      if (date.cumulative || grid.some(time => groups.get(time)?.length > 1)) {
        throw new Error('Compute grouped counts and shares at the source');
      }
      item = {
        ...item,
        counts: aligned(item.counts)
      };
    }
    if (!item.comparisonValues) return {
      ...item,
      values
    };
    const comparisonValues = seriesValues(item.comparisonValues, item.aggregation);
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
  const current = coverage(regroup ? labels : null, data.currentRanges);
  const previous = coverage(regroup ? data.comparisonCategories : null, data.comparisonRanges);
  if (Array.isArray(current)) result.currentRanges = ranges(current);
  if (Array.isArray(previous)) result.comparisonRanges = ranges(previous);
  if (Array.isArray(data.comparisonCategories)) {
    result.comparisonCategories = ranges(data.comparisonCategories);
  }
  return result;
}
