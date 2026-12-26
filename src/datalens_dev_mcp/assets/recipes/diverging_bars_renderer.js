// Столбцы по обе стороны нуля используют одну шкалу на всех страницах.
module.exports = function divergingBars(data, presentation) {
  // @include displayNumber
  // @include hintText
  // @include dataMessages
  // @include seriesColors
  const en = presentation.locale === 'en';
  const columns = data.columns || [];
  const rows = data.rows || [];
  const bands = data.bands ?? columns.length;
  const messages = dataMessages(en, data.coverage);
  const notice = messages[data.state] || (!rows.length ? messages.no_data : '');
  if (!notice && (!Number.isInteger(bands) || bands < 1 || bands > columns.length ||
      columns.some(column => !column.label) ||
      rows.some(row => row.label == null || !Array.isArray(row.values) ||
        row.values.length !== columns.length ||
        row.values.some(n => n != null && !Number.isFinite(n))))) {
    throw new Error('Expected a category and one number per column');
  }
  const items = columns.slice(0, bands);
  const color = seriesColors(presentation.color_plan || {}, items.map(item => item.label), []);
  const names = items.map(item => item.label);
  const colors = items.map(item => /^#[0-9a-f]{6}$/i.test(item.color) ? item.color : color(item
    .label));

  // В подсказке сохраняем сотые доли процента и единицы сопутствующих мер.
  function amount(value, i, detail) {
    if (!Number.isFinite(value)) return '—';
    const column = columns[i];
    const percent = column.unit === '%';
    const sign = column.signed || i < bands;
    const digits = column.precision ?? (percent ? 1 : 0);
    const places = percent && (detail || Math.abs(value) < .1 && value !== 0) ?
      Math.max(2, digits) : digits;
    const text = displayNumber(value, presentation, percent ? 'percent' : 'decimal0',
      detail && !percent ? column.unit : '', places);
    return (sign && value > 0 ? '+' : '') + text.replace(/^-/, '−');
  }
  const max = rows.reduce((limit, row) => row.values.slice(0, bands).reduce((m, n) =>
    Math.max(m, Math.abs(n || 0)), limit), 0) || 1;
  const list = rows.map(row => ({
    label: row.label,
    values: row.values.slice(0, bands),
    marks: row.values.slice(0, bands).map((n, i) => amount(n, i, false))
  }));
  const detail = rows.map(row => row.values.map((n, i) => amount(n, i, true)));
  const token = JSON.stringify([Editor.getParams?.(), names, rows.length, rows[0]?.label, rows.at(
    -1)?.label]);
  const count = rows.length;
  const size = presentation.table.pagination ? presentation.table.page_size : Math.max(count, 1);
  const model = {
    en,
    token,
    names,
    colors,
    list,
    max,
    size,
    notice,
    label: presentation.labels.visible,
    note: hintText(data.note || '')
  };
  return {
    render: Editor.wrapFn({
      args: [model],
      fn: function(options, model) {
        // @include pageView
        // @include themeInk
        // Передаем подписи в HTML как текст.
        const esc = text => String(text ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
          .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
        const ink = 'var(--g-color-text-primary,#18283C)';
        const muted = '__SECONDARY_INK__';
        const bg = 'var(--g-color-base-generic,#EAF0F6)';
        // Выделяем место под кнопки до отрисовки прокручиваемого списка.
        const root = content => Editor.generateHtml(
          '<div style="height:100%;display:flex;' +
          'flex-direction:column;box-sizing:border-box;overflow:hidden;padding:4px 10px;' +
          'font:13px/1.4 Inter,Arial,sans-serif;font-variant-numeric:tabular-nums;color:' +
          ink + '">' + content + '</div>');
        if (model.notice) return root('<div role="status">' + esc(model.notice) + '</div>');
        const {
          list,
          size,
          token,
          names,
          colors,
          en
        } = model;
        const page = pageView(list.length, size, token, en);
        const state = typeof Chart === 'undefined' ? {} : Chart.getState?.() || {};
        const focus = state.focusToken === token ? state.band : -1;
        const visible = names.map((_, i) => i).filter(i => !(focus >= 0 && focus < names
          .length) || focus === i);
        const legend = names.map((label, i) => {
          // Оцениваем только отклонения с известным полезным направлением.
          const tone = visible.includes(i) ? colors[i] : muted;
          return '<div data-id="band-' + i +
            '" style="cursor:pointer;display:flex;gap:6px;' +
            'align-items:center;font-weight:600"><span style="pointer-events:none;' +
            'height:10px;width:12px;border-radius:2px;background:' + tone +
            '"></span>' +
            esc(label) + '</div>';
        }).join('');
        const head =
          '<div style="flex:none;display:flex;flex-wrap:wrap;align-items:center;' +
          'gap:5px 14px;margin:0 0 8px">' + legend + '<span style="color:' + muted +
          ';font-size:12px">' + esc(model.note) + '</span></div>';
        const active = list.slice(page.start, page.end);
        const labelSize = Math.min((options.width || 500) * .32, Math.max(35,
          ...active.map(row => String(row.label).length * 8 + 5)));
        const valueSize = model.label ? Math.max(40,
          ...active.flatMap(row => row.marks.map(mark => mark.length * 8 + 4))) : 0;
        const rows = active.map((row, offset) => {
          const lines = visible.map(i => {
            const n = row.values[i];
            const width = n == null ? 0 : 50 * Math.abs(n) / model.max;
            const bar = '<div style="position:relative;height:11px;background:' +
              bg +
              ';border-radius:3px"><div style="position:absolute;top:0;bottom:0;left:' +
              (n < 0 ? 50 - width : 50) + '%;width:' + width +
              '%;border-radius:2px;background:' +
              colors[i] +
              '"></div><div style="position:absolute;left:50%;height:100%;' +
              'border-left:1px solid ' + muted + '"></div></div>';
            const value = model.label ? '<b style="text-align:right;color:' +
              themeInk(colors[i], ink, 65) + '">' + esc(row.marks[i]) + '</b>' : '';
            return '<div style="display:grid;grid-template-columns:minmax(40px,1fr) ' +
              valueSize + 'px;gap:8px;align-items:center">' + bar + value +
              '</div>';
          }).join('');
          return '<div data-id="rank-' + (page.start + offset) +
            '" style="display:grid;' +
            'grid-template-columns:' + labelSize +
            'px minmax(0,1fr);gap:6px;align-items:center;' +
            'padding:3px 0;border-bottom:1px solid ' + bg +
            '"><span style="pointer-events:none;' +
            'overflow-wrap:anywhere">' + esc(row.label) +
            '</span><div style="pointer-events:none">' + lines + '</div></div>';
        }).join('');
        return root(page.html + head + '<div style="overflow:auto;min-height:0;flex:1">' +
          rows + '</div>');
      }
    }),
    events: {
      click: Editor.wrapFn({
        args: [count, size, token, bands],
        fn: function(event, count, size, token, bands) {
          // @include pageView
          const id = event.target?.getAttribute('data-id') || '';
          if (id.startsWith('page-')) return pageView(count, size, token, false, id);
          const hit = /^band-(\d+)$/.exec(id);
          if (!hit || Number(hit[1]) >= bands || typeof Chart === 'undefined') return;
          const state = Chart.getState?.() || {};
          const band = Number(hit[1]);
          Chart.setState({
            ...state,
            focusToken: token,
            band: state.focusToken === token && state.band === band ? -1 : band
          });
        }
      })
    },
    tooltip: {
      renderer: Editor.wrapFn({
        args: [rows.map(row => row.label), columns.map(c => c.label), detail, data.dimension],
        fn: function(event, labels, headers, values, dimension) {
          // @include detailTip
          const hit = /^rank-(\d+)$/.exec(event.target?.getAttribute('data-id'));
          const i = hit ? Number(hit[1]) : -1;
          if (!values[i]) return null;
          return detailTip(labels[i], dimension, values[i].map((v, j) => [headers[j], v]));
        }
      })
    }
  };
};
