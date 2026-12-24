// Раскладываем записи по координатам. Ноль остается наблюдением, пропуск остается пустым.
function prepareMatrix(data) {
  if (!Array.isArray(data?.rows)) return data;
  const rows = new Map();
  const columns = new Set();
  for (const item of data.rows) {
    if (item.row == null || item.column == null || !('value' in item)) {
      throw new Error('Heatmap requires row, column and value');
    }
    const row = String(item.row);
    const column = String(item.column);
    if (!rows.has(row)) rows.set(row, new Map());
    const values = rows.get(row);
    if (values.has(column)) throw new Error('Expected one observation per cell');
    const raw = item.value;
    const number = raw == null || String(raw).trim() === '' ? null : Number(raw);
    if (number !== null && (!Number.isFinite(number) || typeof raw === 'boolean')) {
      throw new Error('Expected numeric cell');
    }
    values.set(column, number);
    columns.add(column);
    if (rows.size * columns.size > 10000) throw new Error('Too many heatmap cells');
  }
  const labels = Array.from(columns);
  return {
    state: data.state,
    coverage: data.coverage,
    grain: data.grain,
    column_ranges: data.column_ranges,
    format: data.format,
    row_labels: Array.from(rows.keys()),
    column_labels: labels,
    values: Array.from(rows.values(), values => labels.map(key => values.get(key) ?? null))
  };
}
