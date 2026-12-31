// Нативная таблица объединяет соседние подписи на экране, сохраняя все исходные строки.
module.exports = function editorTable(data, config) {
  // @include displayNumber
  // @include themeInk
  // @include comparisonFormat
  const columns = config.table.columns;
  const facts = data.rows || [];
  // Неполные строки не попадают в сортировку, итоги и выгрузку.
  if (data.state === 'incomplete' && data.coverage?.complete === false &&
    data.coverage.reason === 'source_row_limit') {
    const en = config.locale === 'en';
    const name = en ? 'Row limit reached' : 'Лимит строк достигнут';
    const value = en ? 'Narrow the filters to see all matching rows.' :
      'Сузьте отбор, чтобы увидеть все подходящие строки.';
    const css = {
      'text-align': 'left',
      'white-space': 'normal'
    };
    return {
      head: [{
        id: 'notice',
        name,
        type: 'text',
        css
      }],
      rows: [{
        cells: [{
          type: 'text',
          value,
          css
        }]
      }],
      footer: []
    };
  }
  if (data.state && !['ready', 'no_data'].includes(data.state)) {
    throw new Error('Table data unavailable: ' + data.state);
  }
  const dimension = column => !column.kind || ['text', 'status'].includes(column.kind);
  const first = columns[0];
  // Шкалу задаем на всю колонку. Пропуски и итоговая строка в расчет не входят.
  function scale(column) {
    if (!column.data_bar) return {};
    let min = 0;
    let max = column.kind === 'fraction' ? 1 : column.kind === 'percent' ? 100 : 0;
    for (const row of facts) {
      const value = row[column.key];
      if (value == null || String(value).trim() === '') continue;
      min = Math.min(min, Number(value));
      max = Math.max(max, Number(value));
    }
    if (max === min) return {};
    return {
      type: 'bar',
      ...(min < 0 ? {
        min
      } : {}),
      ...(max > 0 ? {
        max
      } : {}),
      showLabel: true,
      barHeight: '100%'
    };
  }
  // Адрес и домен задает автор. Из записи берем только ключ для перехода.
  function destination(column, row) {
    const link = column.link;
    if (!link || row[column.key] == null) return {};
    const id = row[link.field || column.key];
    if (!['string', 'number'].includes(typeof id)) return {};
    const value = String(id).trim();
    if (!value || value === '.' || value === '..') return {};
    return {
      link: {
        href: link.template.replace('{value}', encodeURIComponent(value)),
        newWindow: true
      }
    };
  }
  // В повторяющемся разрезе с дочерними строками группируем первую колонку.
  const grouped = dimension(first) && columns.length > 1 && dimension(columns[1]) &&
    facts.some((row, i) => i > 0 && row[first.key] != null && row[first.key] === facts[i - 1][
      first.key
    ]);
  // Для трех колонок с коротким статусом оставляем место под число и отступы таблицы.
  const compactStatus = columns.length === 3 && columns.some(column => column.kind === 'status');
  const head = columns.map((column, i) => ({
    id: column.key,
    name: column.label,
    ...(column.header_link ? {
      markup: {
        type: 'url',
        url: column.header_link.url,
        content: {
          type: 'text',
          content: column.header_link.text || column.label
        },
        ...(column.header_link.target ? {
          target: column.header_link.target
        } : {})
      }
    } : {}),
    type: dimension(column) ? 'text' : 'number',
    pinned: i === 0,
    group: column.group ?? (i === 0 && grouped && !column.link),
    ...scale(column),
    width: column.width || (dimension(column) && !compactStatus ? 160 : 120),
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
  function cell(row, column, index, footer) {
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
        if (tone) css.color = themeInk('var(--g-color-text-' + tone + ',currentColor)');
      }
      return {
        value,
        type: 'text',
        ...(!footer ? destination(column, row) : {}),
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
        percent_precision: column.precision ?? 1,
        small_percent: false,
        adaptive_percent: column.precision == null
      }
    } : config;
    let formattedValue = displayNumber(number, opts, format, column.unit || '');
    if (column.kind === 'delta') {
      const direction = {
        higher_is_better: 1,
        lower_is_better: -1
      } [column.direction] || 0;
      const effect = direction * number;
      if (effect) css.color = themeInk(effect > 0 ? 'var(--g-color-text-positive,#137854)' :
        'var(--g-color-text-danger,#B72C43)');
      formattedValue = displayChange(number, config, format, column.unit || '').replace(/^-/,
        '−');
    }
    return {
      value: number,
      formattedValue,
      type: footer ? 'number' : head[index].type,
      ...(!footer && head[index].type === 'bar' ? {
        barColor: 'rgba(72, 130, 196, 0.20)'
      } : {}),
      css
    };
  }
  const build = (row, footer = false) => ({
    cells: columns.map((column, index) => cell(row, column, index, footer))
  });
  return {
    head,
    rows: facts.map(row => build(row)),
    footer: data.total ? [build(data.total, true)] : []
  };
};
