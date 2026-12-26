// Версии и статусы передаются текстом. Округляем только числовые меры сравнения.
module.exports = function renderVersionMatrix(data, config) {
  // @include displayNumber
  // @include comparisonFormat
  const en = config.locale === 'en';
  const labels = config.labels;
  const precision = Number.isInteger(labels.precision) ? labels.precision : 0;
  const format = labels.value_scale || (labels.unit === '%' ? 'percent' : 'decimal' + precision);
  const missing = en ? 'Missing comparison' : 'Нет базы сравнения';
  const zero = en ? 'Undefined: previous = 0' : 'База равна нулю';
  const columns = [{
    key: 'current',
    headers: [en ? 'Current' : 'Текущий'],
    hint: en ? 'Value for the selected period' : 'Значение за выбранный период'
  }, {
    key: 'previous',
    headers: [en ? 'Previous' : 'Предыдущий'],
    hint: en ? 'Value for the comparison period' : 'Значение за период сравнения'
  }, {
    key: 'delta',
    headers: ['Δ'],
    hint: en ? 'Current minus previous' : 'Текущее значение минус предыдущее'
  }, {
    key: 'relative',
    headers: ['Δ %'],
    hint: en ?
      'Change divided by the absolute previous value, in percent. Undefined for zero' :
      'Разница в процентах от модуля предыдущего значения. При нулевой базе процент не определен'
  }];

  // Модуль предыдущего значения сохраняет направление изменения при отрицательной базе.
  // Отдельные строки представления нужны для одинаковых значений в таблице и подсказке.
  function comparison(row) {
    const valid = Number.isFinite(row.current) && Number.isFinite(row.previous);
    const delta = valid ? row.current - row.previous : null;
    const [current, previous] = comparisonValues(row.current, row.previous, config, format);
    const gap = valid && labels.value_scale ?
      displayChange(format === 'fraction' ? 100 * delta : delta, config,
        'decimal1', en ? 'pp' : 'п. п.') : displayNumber(delta, config, format);
    const relative = !valid ? missing : row.previous === 0 ? zero :
      displayNumber(delta / Math.abs(row.previous) * 100, config, 'percent');
    const status = delta === null ? 'missing' :
      delta > 0 ? 'increase' : delta < 0 ? 'decrease' : 'unchanged';
    return {
      label: row.label,
      cells: [{
        value: current,
        status: 'unchanged'
      }, {
        value: previous,
        status: 'unchanged'
      }, {
        value: gap,
        status
      }, {
        value: relative,
        status
      }]
    };
  }
  const numeric = !data?.columns?.length;
  const model = numeric ? {
    columns,
    rows: (data?.rows || []).map(comparison)
  } : data;
  const descriptions = {
    noChange: en ? 'No change' : 'Без изменений',
    hwChange: en ? 'Hardware change' : 'Изменение оборудования',
    swChange: en ? 'Software change' : 'Изменение ПО',
    blChange: en ? 'Bootloader change' : 'Изменение загрузчика',
    missing: en ? 'Missing' : 'Нет значения',
    manual_not_applicable: en ? 'Not applicable' : 'Неприменимо',
    config_error: en ? 'Configuration error' : 'Ошибка настройки',
    unknown: en ? 'Unknown' : 'Неизвестный статус',
    increase: en ? 'Increase' : 'Рост',
    unchanged: en ? 'Unchanged' : 'Без изменений',
    decrease: en ? 'Decrease' : 'Снижение'
  };
  for (const item of config.legend.items || []) {
    if (item?.status && item?.label) descriptions[item.status] = item.label;
  }
  return {
    render: Editor.wrapFn({
      fn: function(options, prepared, presentation, model, numericComparison, descriptions) {
        const en = presentation.locale === 'en';
        // Экранируем текст из источника до вставки в разметку.
        const escape = value => String(value == null ? '' : value)
          .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
          .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
        const table = presentation.table || {};
        const theme = presentation.states_theme.theme;
        const palette = theme === 'dark' ? {
            surface: '#202124',
            header: '#303134',
            line: '#55595e',
            text: '#f1f3f5',
            muted: '#b0b5bc'
          } :
          theme === 'light' ? {
            surface: '#ffffff',
            header: '#f4f7fb',
            line: '#C9D3E0',
            text: '#102A56',
            muted: '#505A6A'
          } : {
            surface: 'var(--g-color-base-background,#ffffff)',
            header: 'var(--g-color-base-generic,#f4f7fb)',
            line: 'var(--g-color-line-generic,#C9D3E0)',
            text: 'var(--g-color-text-primary,#102A56)',
            muted: '__SECONDARY_INK__'
          };
        const statusPalette = {
          noChange: 'var(--g-color-base-positive-light,#B8F6D6)',
          hwChange: 'var(--g-color-base-warning-light,#FFF2B8)',
          swChange: 'var(--g-color-base-info-light,var(--g-color-base-generic,#BBD8FF))',
          blChange: 'var(--g-color-base-danger-light,#FFE1D6)',
          config_error: 'var(--g-color-base-danger-light,#FFE1D6)',
          increase: 'var(--g-color-base-positive-light,#d9f2e6)',
          unchanged: 'var(--g-color-base-generic,#eef2f6)',
          decrease: 'var(--g-color-base-danger-light,#fde3e1)',
          missing: 'transparent',
          manual_not_applicable: 'var(--g-color-base-neutral-light,' +
            'var(--g-color-base-generic-ultralight,#f8fafc))'
        };
        const floating = theme === 'auto' ? 'var(--g-color-base-float,#ffffff)' : palette
          .surface;
        // @include themeInk
        const statusText = {
          noChange: themeInk('var(--g-color-text-positive,#237A57)', palette.text),
          hwChange: themeInk(
            'var(--g-color-text-warning,var(--g-color-text-primary,#8A5A00))', palette
            .text),
          swChange: themeInk(
            'var(--g-color-text-info,var(--g-color-text-primary,#0054B8))', palette.text
          ),
          blChange: themeInk('var(--g-color-text-danger,#B42318)', palette.text),
          config_error: themeInk('var(--g-color-text-danger,#B42318)', palette.text),
          missing: palette.muted,
          manual_not_applicable: palette.muted
        };
        // Оттенок статуса перекрывает непрозрачную основу закрепленной ячейки.
        const tinted = (color, content) =>
          '<span aria-hidden="true" style="position:absolute;inset:0;background:' +
          color +
          ';pointer-events:none"></span>' +
          '<span style="position:relative;z-index:1;pointer-events:none">' +
          content + '</span>';
        const {
          columns,
          rows
        } = model;
        const state = prepared && prepared.state ? prepared.state : rows.length ? 'ready' :
          'no_data';
        // @include dataMessages
        const messages = dataMessages(en, prepared?.coverage);
        const title = presentation.visible_title || {};
        const spacing = Number.isFinite(Number(presentation.geometry.spacing)) ?
          Math.max(0, Number(presentation.geometry.spacing)) : 8;
        let outer = title.visible && title.owner === 'body' ?
          '<div style="font-size:14px;font-weight:700;margin-bottom:' + spacing + 'px">' +
          escape(title.text) + '</div>' : '';
        if (messages[state]) {
          return Editor.generateHtml(
            '<div role="status" style="box-sizing:border-box;height:100%;padding:' +
            spacing +
            'px;background:' + palette.surface + ';color:' + palette.muted + '">' +
            outer + messages[state] + '</div>');
        }
        // Размер шапки задают фактические уровни. Сохраняем заданные имена.
        const levels = columns.reduce((n, col) => Math.max(n, col.headers?.length || 1), 1);
        const headerLabels = numericComparison ? [en ? 'Metric' : 'Показатель'] :
          Array.from({
              length: Math.max(levels, table.header_rows?.length || 0)
            }, (_, i) =>
            table.header_rows?.[i] || (i === levels - 1 ?
              table.first_column_label || (en ? 'Item' : 'Объект') :
              (en ? 'Level ' : 'Уровень ') + (i + 1)));
        const headerHeights = Array.isArray(table.header_heights) && table.header_heights
          .length === headerLabels.length ?
          table.header_heights : headerLabels.map(() => Number(table.header_height) > 0 ?
            Number(table.header_height) : 32);
        const pinned = headerHeights.reduce((a, b) => a + b, 0) + 112 < options.height;
        const headerTops = headerHeights.map((_, level) => headerHeights.slice(0, level)
          .reduce((a, b) => a + b, 0));
        const firstWidth = Number(table.first_column_width) > 0 ? Number(table
          .first_column_width) : 150;
        const valueWidth = Number(table.value_column_width) > 0 ? Number(table
          .value_column_width) : 112;
        const gridColumns = firstWidth + 'px repeat(' + columns.length + ', ' + valueWidth +
          'px)';
        // В низком виджете шапка прокручивается вместе со строками, освобождая место данным.
        const pinnedTop = level => pinned ? 'top:' + headerTops[level] + 'px;' : '';
        // Склеиваем заголовки только при совпадении всех вышестоящих уровней.
        const headerRows = [];
        for (let level = 0; level < headerLabels.length; level += 1) {
          const headerHeight = headerHeights[level];
          let start = 0;
          while (start < columns.length) {
            const value = String(columns[start].headers?.[level] ?? '—');
            let end = start + 1;
            const ancestors = Array.from({
              length: level + 1
            }, (_, index) => index);
            while (end < columns.length && ancestors.every(ancestor => {
                const parent = columns[start].headers?.[ancestor] ?? '—';
                return String(columns[end].headers?.[ancestor] ?? '—') === String(parent);
              })) end += 1;
            const tint = numericComparison || level % 2 ? palette.header :
              statusPalette.manual_not_applicable;
            const hasHint = level === levels - 1 && end === start + 1 && columns[start]
              .hint;
            const info = hasHint ? 'data-id="matrix-head-' + level + '-' + start + '"' :
              'title="' + escape(value) + '"';
            const content = tinted(tint, escape(value) + (hasHint ? ' ⓘ' : ''));
            headerRows.push('<div role="columnheader" ' + info +
              ' style="position:sticky;' + (hasHint ? 'cursor:help;' : '') + pinnedTop(
                level) +
              'z-index:' + (20 - level) + ';grid-column:' + (start + 2) + ' / span ' +
              (end - start) +
              ';grid-row:' + (level + 1) + ';box-sizing:border-box;height:' +
              headerHeight +
              'px;padding:6px 10px;background-color:' + floating +
              ';border-right:1px solid ' + palette.line +
              ';border-bottom:1px solid ' + palette.line + ';color:' + palette.text +
              ';font-size:12px;line-height:16px;font-weight:700;overflow-wrap:anywhere;' +
              'overflow:hidden;display:flex;align-items:center' +
              '">' + content + '</div>');
            start = end;
          }
        }
        const firstHeader = headerLabels.map((label, level) =>
          '<div role="rowheader" title="' + escape(label) +
          '" style="position:sticky;left:0;' + pinnedTop(level) +
          'z-index:30;grid-column:1;grid-row:' + (level + 1) +
          ';box-sizing:border-box;padding:7px 12px;background:' + floating +
          ';border-right:1px solid ' + palette.line + ';border-bottom:1px solid ' +
          palette.line +
          ';color:' + palette.text +
          ';font-size:12px;line-height:16px;font-weight:800;overflow:hidden;white-space:nowrap">' +
          escape(label) + '</div>').join('');
        const used = new Set();
        const body = rows.map((row, rowIndex) => {
          const rowNumber = headerLabels.length + rowIndex + 1;
          const label =
            '<div style="position:sticky;left:0;z-index:5;grid-column:1;grid-row:' +
            rowNumber +
            ';box-sizing:border-box;padding:8px 12px;background:' + palette.surface +
            ';border-right:1px solid ' +
            palette.line + ';border-bottom:1px solid ' + palette.line + ';color:' +
            palette.text +
            ';font-size:12px;line-height:16px;font-weight:700;' +
            'overflow-wrap:anywhere">' + escape(row.label) + '</div>';
          const cells = columns.map((column, columnIndex) => {
            const cell = (row.cells || [])[columnIndex] || {};
            // Ручная классификация не перезаписывает найденное автоматически состояние.
            const status = cell.manual_status || cell.status ||
              (cell.value == null ? 'missing' : 'unknown');
            used.add(Object.hasOwn(descriptions, status) ? status : 'unknown');
            const display = status === 'manual_not_applicable' ? 'NA' :
              status === 'config_error' ? 'CONFIG ERROR' :
              status === 'missing' && !numericComparison ? '-' : String(cell
                .value ?? '—');
            return '<div title="' + escape(display) + '" data-id="matrix-cell-' +
              rowIndex + '-' + columnIndex +
              '" style="grid-column:' +
              (columnIndex + 2) + ';grid-row:' + rowNumber +
              ';box-sizing:border-box;min-width:0;padding:7px 10px;background:' +
              (statusPalette[status] || statusPalette.missing) +
              ';border-right:1px solid ' + palette.line +
              ';border-bottom:1px solid ' + palette.line + ';color:' + (statusText[
                status] || palette.text) +
              ';font-size:12px;line-height:16px;' +
              (numericComparison ? 'text-align:right;' :
                'font-family:ui-monospace,SFMono-Regular,monospace;') +
              (numericComparison ? 'overflow-wrap:anywhere;' :
                'text-overflow:ellipsis;white-space:nowrap;overflow:hidden;') +
              'cursor:help">' + escape(
                display) + '</div>';
          }).join('');
          return label + cells;
        }).join('');
        // В стандартной легенде остаются только состояния из видимой выборки.
        const legendItems = presentation.legend.items?.length ? presentation.legend.items :
          Object.keys(descriptions).filter(status => used.has(status)).map(status => ({
            status,
            label: descriptions[status]
          }));
        const legendStyle = 'flex:0 0 auto;display:flex;gap:6px;flex-wrap:wrap;' +
          'font-size:12px;line-height:16px;color:' + palette.text;
        const legend = presentation.legend.mode === 'hidden' ? '' :
          '<div style="' + legendStyle + '">' + legendItems.map(item => {
            const status = typeof item === 'object' && item ? String(item.status || '') :
              String(item);
            const label = typeof item === 'object' && item ? String(item.label ||
              status) : String(item);
            return '<span style="display:inline-flex;padding:2px 6px;' +
              'border-radius:3px;font-weight:700;color:' + (statusText[status] || palette
                .text) + ';background:' +
              (statusPalette[status] || palette.header) + '">' + escape(label) +
              '</span>';
          }).join('') + '</div>';
        outer += legend +
          '<div style="flex:1 1 auto;min-height:0;min-width:0;overflow:auto;border:1px solid ' +
          palette.line + '"><div role="table" style="display:grid;grid-template-columns:' +
          gridColumns +
          ';grid-template-rows:' + headerHeights.map(h => h + 'px').join(' ') + ' repeat(' +
          rows.length + ', minmax(34px,auto));min-width:' + (firstWidth + columns.length *
            valueWidth) +
          'px;background:' + palette.surface + '">' + firstHeader + headerRows.join('') +
          body + '</div></div>';
        return Editor.generateHtml(
          '<div style="box-sizing:border-box;height:100%;min-height:0;' +
          'display:flex;flex-direction:column;gap:7px;font-family:Inter,Arial,sans-serif;padding:' +
          spacing +
          'px;color:' + palette.text +
          ';overflow:hidden">' + outer + '</div>');
      },
      args: [data, config, model, numeric, descriptions]
    }),
    tooltip: {
      renderer: Editor.wrapFn({
        fn: function(event, prepared, numeric, descriptions) {
          // @include hintText
          const tipStyle = '__TIP_STYLE__';
          // Экранируем текст из источника до вставки в разметку.
          const escape = value => String(value ?? '').replace(/&/g, '&amp;')
            .replace(/</g, '&lt;').replace(/>/g, '&gt;');
          const id = event && event.target && event.target.getAttribute ?
            String(event.target.getAttribute('data-id') || '') : '';
          const head = id.match(/^matrix-head-(\d+)-(\d+)$/);
          if (head) {
            const column = prepared.columns?.[Number(head[2])];
            if (!column?.hint) return '';
            return Editor.generateHtml(
              '<div style="' + tipStyle +
              ';max-width:320px;overflow-wrap:anywhere"><strong>' +
              (column.headers || []).map(escape).join('<br>') + '</strong><div>' +
              escape(hintText(column.hint)) + '</div></div>');
          }
          const match = id.match(/^matrix-cell-(\d+)-(\d+)$/);
          if (!match) return '';
          const row = (prepared.rows || [])[Number(match[1])] || {};
          const column = (prepared.columns || [])[Number(match[2])] || {};
          const cell = (row.cells || [])[Number(match[2])] || {};
          const status = cell.manual_status || cell.status ||
            (cell.value == null ? 'missing' : 'unknown');
          const text = status === 'manual_not_applicable' ? 'NA' :
            status === 'config_error' ? 'CONFIG ERROR' :
            status === 'missing' && !numeric ? '-' : String(cell.value ?? '—');
          const description = Object.hasOwn(descriptions, status) ?
            descriptions[status] : descriptions.unknown;
          const context = hintText(cell.tooltip) || cell.provenance || '';
          return Editor.generateHtml('<div style="' + tipStyle + '"><strong>' + escape(row
              .label) +
            '</strong><div>' + (column.headers || []).map(escape).join('<br>') +
            '</div><div>' +
            escape(text) + '</div><div>' + escape(description) +
            '</div><div>' + escape(context) + '</div></div>');
        },
        args: [model, numeric, descriptions]
      })
    }
  };
};
