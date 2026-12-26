// Сортируем по исходным значениям. У раскрытой строки тот же формат и смысл знака, что в таблице.
module.exports = function interactiveTable(data, presentation) {
  // @include hintText
  // @include dataMessages
  const en = presentation.locale === 'en';
  const rows = data.rows || [];
  const columns = (data.columns || []).map(column => ({
    ...column,
    description: hintText(column.description || '')
  }));
  const keys = data.dimensions ?? 1;
  const count = rows.filter(row => !row.total).length;
  const size = presentation.table.pagination ? presentation.table.page_size : Math.max(1, count);
  const notice = dataMessages(en, data.coverage)[data.state] ||
    (!rows.length ? dataMessages(en).no_data : '');
  if (!notice && (!Number.isInteger(keys) || keys < 1 || keys >= columns.length ||
      columns.some(c => !c.label) || rows.some(row =>
        !Array.isArray(row.values) || row.values.length !== columns.length ||
        row.text && (!Array.isArray(row.text) || row.text.length !== columns.length)))) {
    throw new Error('Expected dimensions followed by aligned table measures');
  }
  const token = JSON.stringify([Editor.getParams?.(), columns.map(c => c.label), rows.length,
    rows[0]?.values.slice(0, keys), rows.at(-1)?.values.slice(0, keys)
  ]);
  const records = rows.map((row, i) => ({
    ...row,
    i,
    text: row.text || row.values.map(v => String(v ?? '—')),
    path: row.values.slice(0, keys).filter(v => v !== null && v !== '').join(' / ')
  }));
  const limits = columns.map((column, i) => column.scaled ? 100 :
    rows.reduce((limit, row) => row.total || row.subtotal || !Number.isFinite(row.values[i]) ?
      limit : Math.max(limit, Math.abs(row.values[i])), 0));
  const widths = columns.map((column, i) => {
    const content = records.reduce((n, row) => Math.max(n, String(row.text[i]).length), 0);
    const heading = Math.min(180, Math.ceil(String(column.label).length * 4 + 30));
    return Math.max(88, heading, Math.min(i < keys ? 204 : 154, content * 8 + 23));
  });
  const model = {
    en,
    columns,
    records,
    limits,
    token,
    size,
    count,
    keys,
    widths,
    notice,
    defaultSort: data.defaultSort
  };
  return {
    render: Editor.wrapFn({
      args: [model],
      fn: function(options, model) {
        // @include pageView
        const {
          records,
          columns,
          limits,
          token,
          en,
          keys,
          notice,
          widths
        } = model;
        // Передаем подписи в HTML как текст.
        const esc = v => String(v ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
          .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
        const ink = 'var(--g-color-text-primary,#172537)';
        const link = 'color-mix(in srgb,#1489EA 54%,' + ink + ')';
        const muted = '__SECONDARY_INK__';
        const base = 'var(--g-color-base-background,#FFFFFF)';
        const border = 'var(--g-color-line-generic,#E1E5EC)';
        const head = 'color-mix(in srgb,' + base + ' 94%,' + ink + ')';
        const light = 'color-mix(in srgb,' + base + ' 94%,' + link + ')';
        const positive = 'color-mix(in srgb,#06A662 55%,' + ink + ')';
        const negative = 'color-mix(in srgb,#F12C43 48%,' + ink + ')';
        // Прокручивается только таблица, панель действий и страницы остаются на месте.
        const shell = content => Editor.generateHtml(
          '<div style="display:flex;height:100%;' +
          'flex-direction:column;overflow:hidden;box-sizing:border-box;color:' + ink +
          ';font:12px/1.35 Inter,Arial,sans-serif;font-variant-numeric:tabular-nums">' +
          content + '</div>');
        if (notice) return shell('<div role="status" style="padding:12px">' + esc(notice) +
          '</div>');
        const state = typeof Chart === 'undefined' ? {} : Chart.getState?.() || {};
        const s = state.tableToken === token ? state : {};
        const sort = s.sortColumn ?? model.defaultSort ?? -1;
        const order = s.ascending ? 1 : -1;
        const page = pageView(model.count, model.size, token, en);
        const rows = records.filter(r => !r.total);
        const totals = records.filter(r => r.total);
        if (sort >= 0 && sort < columns.length) rows.sort((a, b) => {
          const x = a.values[sort],
            y = b.values[sort];
          if (x == null || y == null) return Number(x == null) - Number(y == null);
          const diff = Number.isFinite(x) && Number.isFinite(y) ? x - y :
            String(x).localeCompare(String(y), en ? 'en' : 'ru', {
              numeric: true
            });
          return order * diff;
        });
        const tools = '<div style="flex:none;display:flex;justify-content:space-between;' +
          'gap:8px;align-items:center;padding:4px 9px;min-height:19px;color:' + muted +
          '">' +
          '<span>' + (en ? 'Select a row for details' :
            'Нажмите на строку для детализации') +
          '</span><span data-id="reset-view" style="cursor:pointer;color:' + link + '">' +
          (en ? 'Reset view' : 'Сбросить вид') + '</span></div>';
        const rule = 'box-sizing:border-box;padding:5px 8px;border-right:1px solid ' +
          border +
          ';border-bottom:1px solid ' + border + ';overflow-wrap:anywhere;';
        // Editor разрешает задавать ширину в первой строке таблицы.
        const width = widths.reduce((x, y) => x + y, 0);
        const header = columns.map((column, j) => {
          const marker = sort === j ? order === 1 ? ' ↑' : ' ↓' : ' ↕';
          const info = column.description ? ' ⓘ' : '';
          const style = rule + 'width:' + (100 * widths[j] / width) + '%;' +
            'text-align:left;font-weight:600;cursor:pointer;position:sticky;' +
            'top:0;z-index:2;background:' + head;
          return '<th data-id="sort-' + j + '" style="' + style + '">' +
            esc(column.label) + '<span style="color:' + muted +
            ';pointer-events:none">' +
            info + marker + '</span></th>';
        }).join('');

        // Оцениваем только отклонения с известным полезным направлением.
        function tone(column, n) {
          const sign = column.direction === 'higher_is_better' ? 1 :
            column.direction === 'lower_is_better' ? -1 : 0;
          const effect = column.signed && Number.isFinite(n) ? sign * n : 0;
          return effect > 0 ? positive : effect < 0 ? negative : ink;
        }

        // Один знак и одна подпись для основной и раскрытой строки.
        function metric(column, row, j) {
          const n = row.values[j];
          const color = tone(column, n);
          const mark = row.text[j] || String(n ?? '—');
          const plus = column.signed && n > 0 && !/^\s*\+/.test(mark) ? '+' : '';
          return '<b style="pointer-events:none;white-space:nowrap;color:' + color +
            ';font-weight:' +
            (row.total || column.signed ? 650 : 500) + '">' + esc(plus + mark) + '</b>';
        }

        // Учитываем видимую ширину при раскрытии широкой таблицы.
        function details(row, id) {
          // Отдельные колонки и явный пробел сохраняют границу даже при переносе строки.
          const fields = columns.slice(keys).map((column, index) => {
            const j = keys + index;
            return '<div style="display:grid;grid-template-columns:minmax(0,1fr) auto;' +
              'align-items:baseline;column-gap:14px;row-gap:3px;overflow-wrap:anywhere">' +
              '<span style="color:' + muted + '">' + esc(column.label) + '</span> ' +
              metric(column, row, j) + '</div>';
          }).join('');
          const width = Math.min(options.width || 620, widths.reduce((a, b) => a + b, 0));
          const n = Math.min(5, Math.max(1, Math.floor((width - 40) / 220)));
          return '<tr><td colspan="' + columns.length + '" ' + id + ' style="' + rule +
            'background:' + light +
            '"><div style="position:sticky;left:8px;pointer-events:none;' +
            'width:' + Math.max(180, width - 42) + 'px;padding:5px 4px 8px"><b>' + esc(row
              .path) +
            '</b><div style="display:grid;grid-template-columns:repeat(' + n +
            ',minmax(0,1fr));gap:9px 26px;margin-top:10px">' + fields +
            '</div></div></td></tr>';
        }

        // Масштаб полос определяется по обычным строкам, без итогов.
        function renderRow(row) {
          const expanded = !row.total && s.expandedRow === row.i;
          const id = row.total ? '' : 'data-id="row-' + row.i + '"';
          const cells = columns.map((column, j) => {
            const value = row.values[j];
            const bg = row.total ? head : row.subtotal || expanded ? light : base;
            let style = rule + 'background:' + bg + ';text-align:' + (j < keys ?
                'left' : 'right') +
              ';font-weight:' + (row.total || row.subtotal ? 650 : 400) + ';';
            if (!row.total) style += 'cursor:pointer;';
            if (!j) style += 'position:sticky;left:0;z-index:1;color:' + (row.total ?
              ink : link) + ';';
            let bar = '';
            if (j >= keys && column.bar && !row.total && limits[j] && Number.isFinite(
                value)) {
              const zero = column.signed ? 50 : 0;
              const len = Math.min(1, Math.abs(value) / limits[j]) * (100 - zero);
              const x = value < 0 ? zero - len : zero;
              const accent = tone(column, value);
              const mark = accent === ink ? link : accent;
              const tint = 'color-mix(in srgb,' + mark + ' 13%,' + bg + ')';
              style += 'background:linear-gradient(to right,' + bg + ' ' + x + '%,' +
                tint +
                ' ' + x + '%,' + tint + ' ' + (x + len) + '%,' + bg + ' ' + (x + len) +
                '%);';
              if (zero) bar =
                '<span style="pointer-events:none;position:absolute;left:50%;' +
                'top:0;height:100%;border-left:1px solid ' + border + '"></span>';
              style += 'position:relative;';
            }
            const mark = j < keys ? (!j && !row.total ? expanded ? '▾ ' : '▸ ' : '') +
              esc(row.text[j]) :
              '<span style="position:relative;pointer-events:none">' +
              metric(column, row, j) + '</span>';
            return '<td ' + id + ' style="' + style + '">' + bar + mark + '</td>';
          }).join('');
          return '<tr>' + cells + '</tr>' + (expanded ? details(row, id) : '');
        }
        const body = totals.concat(rows.slice(page.start, page.end)).map(renderRow).join(
          '');
        return shell(page.html + tools +
          '<div style="min-height:0;flex:auto;overflow:auto">' +
          '<table style="table-layout:fixed;border-spacing:0;width:100%;min-width:' +
          width +
          'px"><thead><tr>' + header +
          '</tr></thead><tbody>' + body + '</tbody></table></div>');
      }
    }),
    events: {
      click: Editor.wrapFn({
        args: [count, size, token, keys, columns.length, records.length],
        fn: function(event, count, size, token, keys, cols, length) {
          // @include pageView
          const id = event.target?.getAttribute('data-id') || '';
          if (typeof Chart === 'undefined' || !Chart.setState || !id) return;
          if (id.startsWith('page-')) return pageView(count, size, token, false, id);
          const memory = Chart.getState?.() || {};
          const state = memory.tableToken === token ? memory : {};
          const next = {
            ...state,
            tableToken: token
          };
          const hit = /^(sort|row)-(\d+)$/.exec(id);
          if (id === 'reset-view') {
            Chart.setState({
              tableToken: null,
              pageNumber: 1,
              sortColumn: null,
              expandedRow: null
            });
            return;
          }
          if (!hit) return;
          const index = Number(hit[2]);
          if (hit[1] === 'sort' && index < cols) {
            Chart.setState({
              ...next,
              sortColumn: index,
              pageNumber: 1,
              ascending: state.sortColumn === index ? !state.ascending : index < keys
            });
          } else if (hit[1] === 'row' && index < length) {
            Chart.setState({
              ...next,
              expandedRow: state.expandedRow === index ? null : index
            });
          }
        }
      })
    },
    tooltip: {
      renderer: Editor.wrapFn({
        args: [columns],
        fn: function(event, columns) {
          // @include detailTip
          const id = event.target?.getAttribute('data-id') || '';
          const match = /^sort-(\d+)$/.exec(id);
          const col = match && columns[Number(match[1])];
          return col?.description ? detailTip(col.label, col.description, []) : null;
        }
      })
    }
  };
};
