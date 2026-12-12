// В выгрузку включаем только показанные измерения и исходные числовые значения.
// Служебные поля, HTML, цвета и вычисленные итоги не попадают в строки фактов.
function publishChartData(data, config, recipe) {
  if (!data || typeof Editor === 'undefined' || typeof Editor.setRawData !== 'function') {
    return;
  }
  // Состояние ошибки, загрузки или пустого периода не является строкой измерения.
  if (data.state && data.state !== 'ready') return;
  const en = config.locale === 'en';
  const period = en ? 'Period' : 'Период';
  const measure = en ? 'Measure' : 'Показатель';
  const value = en ? 'Value' : 'Значение';
  const previous = en ? 'Previous' : 'Предыдущее значение';
  const previousDate = en ? 'Previous period' : 'Предыдущий период';
  const compare = config.comparison.enabled !== false &&
    !['none', 'disabled'].includes(config.comparison.method);
  let rows = [];

  // Сопоставление интервалов выполняется при подготовке ряда, до форматирования чисел.
  if (recipe === 'period_series') {
    const series = data.series || [];
    const paired = compare && series.some(item =>
      item.comparisonEnabled !== false && item.comparisonValues?.length);
    rows.push(paired ? [period, measure, value, previousDate, previous] : [period, measure, value]);
    for (const item of series) {
      (data.categories || []).forEach((label, i) => {
        const current = data.hasCurrentData === false ? null : item.values?.[i] ?? null;
        const row = [label, item.name ?? measure, current];
        if (paired) {
          const prior = item.comparisonEnabled === false ? null : item.comparisonValues?.[i];
          row.push(data.comparisonCategories?.[i] ?? null, prior ?? null);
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
      const label = point?.date ?? point?.period ?? data.current_period ?? null;
      const row = [label, typeof point === 'number' ? point : point?.value ?? null];
      if (paired) row.push(point?.previous ?? null);
      rows.push(row);
    }
  } else if (recipe === 'heatmap') {
    rows.push([measure, ...(data.column_labels || [])]);
    (data.row_labels || []).forEach((label, i) => {
      rows.push([label, ...(data.values?.[i] || [])]);
    });
  } else if (recipe === 'weekly_totals_table') {
    // Разворачиваем недели в хронологическом порядке вместе с их значениями.
    const weeks = data.weeks || [];
    const order = weeks.map((week, i) => i);
    order.sort((a, b) => Date.parse(weeks[a].date_from) - Date.parse(weeks[b].date_from));
    rows.push([measure, ...order.map(i => weeks[i].label)]);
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
  }
  if (rows.length > 1) Editor.setRawData(rows);
}
