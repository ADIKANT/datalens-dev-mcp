// Нативная таблица объединяет соседние подписи на экране, сохраняя все исходные строки.
module.exports = function editorTable(data, config) {
  // @include displayNumber
  // @include comparisonFormat
  const columns = config.table.columns;
  const facts = data.rows || [];
  if (data.state && !['ready', 'no_data'].includes(data.state)) {
    throw new Error('Table data unavailable: ' + data.state);
  }
  const dimension = column => !column.kind || ['text', 'status'].includes(column.kind);
  const first = columns[0];
  // В повторяющемся разрезе с дочерними строками группируем первую колонку.
  const grouped = dimension(first) && columns.length > 1 && dimension(columns[1]) &&
    facts.some((row, i) => i > 0 && row[first.key] != null && row[first.key] === facts[i - 1][
      first.key
    ]);
  const head = columns.map((column, i) => ({
    id: column.key,
    name: column.label,
    type: dimension(column) ? 'text' : 'number',
    pinned: i === 0,
    group: column.group ?? (i === 0 && grouped),
    width: column.width || (dimension(column) ? 160 : 120),
    css: {
      'text-align': dimension(column) ? 'left' : 'right',
      'white-space': 'normal',
      'font-weight': '600'
    },
    ...(column.hint ? {
      hint: column.hint
    } : {})
  }));
  // Сортировка использует число до форматирования. Знак дельты не заменяется цветом.
  function cell(row, column) {
    const raw = row[column.key];
    if (dimension(column)) {
      const value = raw == null ? '–' : String(raw);
      const css = {
        'text-align': 'left',
        'white-space': 'normal'
      };
      if (column.kind === 'status' && raw != null) {
        const role = column.signals?.[value];
        const tone = {
          positive: 'positive',
          negative: 'danger',
          warning: 'warning'
        } [role];
        css['font-weight'] = '600';
        if (tone) css.color = 'var(--g-color-text-' + tone + ')';
      }
      return {
        value,
        type: 'text',
        css
      };
    }
    const css = {
      'text-align': 'right',
      'white-space': 'nowrap'
    };
    const number = raw == null || String(raw).trim() === '' ? null : Number(raw);
    if (number == null) return {
      value: null,
      formattedValue: '–',
      type: 'number',
      css
    };
    if (!Number.isFinite(number) || typeof raw === 'boolean') throw new Error(
      'Expected numeric cell');
    const percent = ['percent', 'fraction'].includes(column.kind);
    const format = percent ? column.kind : 'decimal' + (column.precision ?? (column.kind ===
      'delta' ? 1 : 0));
    const opts = percent ? {
      ...config,
      labels: {
        ...config.labels,
        percent_precision: column.precision ?? 1
      }
    } : config;
    let formattedValue = displayNumber(number, opts, format, column.unit || '');
    if (column.kind === 'delta') {
      const direction = {
        higher_is_better: 1,
        lower_is_better: -1
      } [column.direction] || 0;
      const effect = direction * number;
      if (effect) css.color = effect > 0 ? 'var(--g-color-text-positive)' :
        'var(--g-color-text-danger)';
      formattedValue = displayChange(number, config, format, column.unit || '').replace(/^-/,
        '−');
    }
    return {
      value: number,
      formattedValue,
      type: 'number',
      css
    };
  }
  const build = row => ({
    cells: columns.map(column => cell(row, column))
  });
  return {
    head,
    rows: facts.map(build),
    footer: data.total ? [build(data.total)] : []
  };
};
