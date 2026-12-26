// В выгрузку включаем только показанные измерения и исходные числовые значения.
// Служебные поля, HTML, цвета и вычисленные итоги не попадают в строки фактов.
function publishChartData(data, config, recipe) {
  if (!data || typeof Editor === 'undefined' || typeof Editor.setRawData !== 'function') {
    return;
  }
  const en = config.locale === 'en';
  const period = en ? 'Period' : 'Период';
  const measure = en ? 'Measure' : 'Показатель';
  const value = en ? 'Value' : 'Значение';
  const previous = en ? 'Previous' : 'Предыдущее значение';
  const previousDate = en ? 'Previous period' : 'Предыдущий период';
  const compare = config.comparison.enabled !== false &&
    !['none', 'disabled'].includes(config.comparison.method);
  // В пустом срезе у показателя есть схема, но нет строки со значением.
  // При ошибке, загрузке или неполной выборке выгрузку не подтверждаем.
  if (recipe === 'kpi_sparkline' && (data.state === 'no_data' ||
      (!data.state && data.value == null && data.previous == null && !data.points?.length))) {
    const paired = compare && config.kpi.sparkline === false;
    Editor.setRawData([paired ? [period, value, previous] : [period, value]]);
    return;
  }
  if (data.state && data.state !== 'ready') return;
  let rows = [];
  // @include isoWeek
  // Календарная метка не заменяет фактические границы неполной недели.
  const interval = label => data.grain === 'week' ? weekBounds(label) : label;

  // Сопоставление интервалов выполняется при подготовке ряда, до форматирования чисел.
  if (recipe === 'period_series') {
    const series = data.series || [];
    const paired = compare && series.some(item =>
      item.comparisonEnabled !== false && item.comparisonValues?.length);
    const parts = data.normalized && series.length && series.every(item => item.counts);
    const header = [period, measure, parts && data.countLabel || value];
    if (parts) header.push(en ? 'Share' : 'Доля');
    if (paired) header.push(previousDate, previous);
    rows.push(header);
    for (const item of series) {
      (data.categories || []).forEach((label, i) => {
        const current = data.hasCurrentData === false ? null : item.values?.[i] ?? null;
        const row = [data.currentRanges?.[i] || interval(label), item.name ?? measure, current];
        if (parts) row.splice(2, 0, data.hasCurrentData === false ? null : item.counts[i] ??
          null);
        if (paired) {
          const prior = item.comparisonEnabled === false ? null : item.comparisonValues?.[i];
          const base = data.comparisonRanges?.[i] || interval(data.comparisonCategories?.[i]);
          row.push(base ?? null, prior ?? null);
        }
        rows.push(row);
      });
    }
  } else if (recipe === 'kpi_sparkline') {
    // Агрегат карточки и точки ряда имеют разную гранулярность.
    const trend = config.kpi.sparkline !== false && data.points?.length;
    const points = trend ? data.points : [data];
    const paired = compare && points.some(point => point?.previous != null);
    rows.push(paired ? [period, value, previous] : [period, value]);
    for (const point of points) {
      const label = point?.period ?? interval(point?.date) ?? data.current_period ?? null;
      const row = [label, typeof point === 'number' ? point : point?.value ?? null];
      if (paired) row.push(point?.previous ?? null);
      rows.push(row);
    }
  } else if (recipe === 'heatmap') {
    const headers = (data.column_labels || []).map((item, i) =>
      data.column_ranges?.[i] || interval(item));
    rows.push([measure, ...headers]);
    (data.row_labels || []).forEach((label, i) => {
      rows.push([label, ...(data.values?.[i] || [])]);
    });
  } else if (recipe === 'weekly_totals_table') {
    // Разворачиваем недели в хронологическом порядке вместе с их значениями.
    const weeks = data.weeks || [];
    const order = weeks.map((week, i) => i);
    order.sort((a, b) => Date.parse(weeks[a].date_from) - Date.parse(weeks[b].date_from));
    const caption = week => weekDates(week).join(' – ') || week.label || week.key;
    rows.push([measure, ...order.map(i => caption(weeks[i]))]);
    for (const row of data.rows || []) {
      rows.push([row.label, ...order.map(i => row.values?.[i] ?? null)]);
    }
  } else if (recipe === 'comparison_matrix') {
    const columns = data.columns || [];
    const labels = columns.map(column => (column.headers || []).join(' / '));
    rows.push(columns.length ? [measure, ...labels] : [measure, value, previous]);
    for (const row of data.rows || []) {
      const cells = columns.length ? columns.map((column, i) => row.cells?.[i]?.value ?? null) : [
        row.current ?? null, row.previous ?? null
      ];
      rows.push([row.label, ...cells]);
    }
  } else if (recipe === 'interactive_table' || recipe === 'diverging_bars') {
    const header = (data.columns || []).map(column => column.label);
    const ranked = recipe === 'diverging_bars';
    if (ranked) header.unshift(data.dimension || (en ? 'Category' : 'Категория'));
    rows.push(header);
    for (const row of data.rows || []) rows.push(ranked ? [row.label, ...row.values] : row.values);
  } else if (recipe === 'geo_bubbles') {
    rows.push([data.dimension, data.metric, data.sizeLabel, en ? 'Latitude' : 'Широта',
      en ? 'Longitude' : 'Долгота'
    ]);
    for (const row of data.rows || []) rows.push([row.label, row.value, row.size, row.lat, row
      .lon
    ]);
  } else if (recipe === 'editor_table') {
    const columns = config.table.columns;
    rows.push(columns.map(column => column.label));
    for (const row of data.rows || []) rows.push(columns.map(column => row[column.key] ?? null));
  } else if (Array.isArray(data.rows)) {
    // Каждая строка остается самостоятельной, даже если соседние подписи объединены.
    const columns = recipe === 'source_status' ? ['source', 'through', 'updated_at',
      'kind', 'zone'
    ] : recipe === 'sankey' ? ['source', 'target', 'value'] : [
      'label', 'series', 'value', 'target', 'previous', 'from', 'to', 'low', 'q1', 'median',
      'q3', 'high', 'x', 'y', 'size'
    ];
    if (recipe === 'part_to_whole') columns.push('total');
    const keys = columns.filter(key => data.rows.some(row => Object.prototype.hasOwnProperty.call(
      row, key)));
    if (!keys.length) return;
    rows.push(keys);
    for (const row of data.rows) rows.push(keys.map(key => row[key] ?? null));
  }
  if (rows.length > 1) Editor.setRawData(rows);
}
