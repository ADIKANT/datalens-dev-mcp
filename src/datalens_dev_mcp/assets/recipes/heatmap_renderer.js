// Тепловая карта сохраняет зерно входных данных. Пустая ячейка не участвует в шкале.
module.exports = function renderHeatmap(data, presentation, metricLabel) {
  return {
    render: Editor.wrapFn({
      args: [data, presentation, metricLabel || ''],
      fn: function(options, data, presentation, metricLabel) {
        // @include displayNumber
        // @include isoWeek
        // Названия категорий могут содержать символы разметки.
        const esc = value => String(value ?? '').replace(/&/g, '&amp;').replace(/</g,
            '&lt;')
          .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
        const en = presentation.locale === 'en';
        const settings = presentation.heatmap;
        const rows = data.row_labels || [];
        const columns = data.column_labels || [];
        const values = data.values || [];
        // @include dataMessages
        const messages = dataMessages(en, data?.coverage);
        // Сообщение об ошибке или пустой выборке выводится вместо таблицы.
        const status = key => Editor.generateHtml(
          `<div role="status">${messages[key]}</div>`);
        if (messages[data.state]) return status(data.state);
        if (!Array.isArray(rows) || !Array.isArray(columns) || !Array.isArray(values) ||
          values.length !== rows.length ||
          values.some(row => !Array.isArray(row) || row.length !== columns.length)) {
          return status('invalid');
        }
        if (!rows.length) return status('no_data');

        // Для почасовой шкалы показываем все часы по порядку, не подставляя нули в пропуски.
        const hourly = data.grain === 'hour' || data.hourly === true;
        const keys = columns.map(value => String(value).replace(/:00$/, ''));
        const hours = keys.map(value => /^\d{1,2}$/.test(value) ? Number(value) : -1);
        if (hourly && (hours.some(hour => hour < 0 || hour > 23) ||
            new Set(hours).size !== columns.length)) return status('invalid');
        const labels = hourly ?
          Array.from({
            length: 24
          }, (_, hour) => String(hour).padStart(2, '0') + ':00') :
          columns.map((label, index) => data.grain === 'week' ?
            shortRange(data.column_ranges?.[index] || weekBounds(label)) : label);
        if (!labels.length) return status('no_data');
        if (rows.length * labels.length > 10000) return status('invalid');
        const indices = labels.map((_, i) => hourly ? hours.indexOf(i) : i);

        // Границы интенсивности едины для всей матрицы. Измеренные нули имеют светлую заливку.
        function number(value) {
          if (value == null || String(value).trim() === '') return null;
          return Number.isFinite(Number(value)) ? Number(value) : null;
        }
        // @include heatValues
        const observed = values.flat().map(number).filter(value => value !== null);
        const peak = Math.max(0, ...observed.map(Math.abs));
        const signed = observed.some(value => value < 0);
        const ceiling = format === 'fraction' ? 1 : format === 'percent' ? 100 : 0;
        const max = !signed && peak <= ceiling ? ceiling : peak;
        // Для отрицательных значений интенсивность отражает модуль, а знак остается в ячейке.
        const note = signed ?
          (en ? 'Color intensity shows magnitude' :
            'Насыщенность цвета показывает модуль') :
          (en ? 'Stronger color means higher' : 'Чем насыщеннее цвет, тем выше значение');
        const size = 11;
        const characters = Math.max(1, ...labels.map(x => String(x).length),
          ...observed.map(x => text(x).length));
        const cellWidth = characters * size * 0.6 + 8;
        const maxRowWidth = Math.max(52, Math.floor((options.width || 420) * 0.38));
        const rowWidth = Math.min(maxRowWidth, Math.max(...rows.map(x =>
          String(x).length), 1) * size * 0.65 + 8);
        const minimum = rowWidth + labels.length * cellWidth + (labels.length + 2) * 3;
        const width = Math.max(Number(presentation.geometry.minimum_width) || 0, minimum);
        const color = /^#[0-9a-f]{6}$/i.test(settings.color) ? settings.color :
          '__ACTUAL_MARK__';
        const channels = [1, 3, 5].map(i => parseInt(color.slice(i, i + 2), 16));
        const rgb = channels.join(',');
        // У шкалы и ячеек одна функция насыщенности. Знак остается в числовой подписи.
        const fill = value => 'rgba(' + rgb + ',' +
          (0.12 + 0.58 * Math.sqrt(Math.abs(value) / (max || 1))) + ')';
        const range = text(0) + '–' + text(max) + (unit ? ' ' + unit : '');
        const title = observed.length ? measure + ', ' + range + '. ' + note : missing;
        const gradient = [0, 0.0625, 0.25, 0.5625, 1].map(n =>
          fill(max * n) + ' ' + n * 100 + '%').join(',');
        const bar = 'display:inline-block;width:92px;height:9px;border-radius:2px;' +
          'background:linear-gradient(to right,' + gradient + ')';
        const key = observed.length && max ?
          '<span style="display:inline-flex;align-items:center;gap:6px">' +
          esc(text(0)) + '<span style="' + bar + '"></span>' + esc(text(max)) + '</span>' :
          esc(observed.length ? text(0) : missing);
        const scale = '<div title="' + esc(title) + '" style="display:flex;gap:5px 10px;' +
          'align-items:center;flex-wrap:wrap;font-size:12px;padding:5px 12px 7px;' +
          'overflow-wrap:anywhere"><strong>' + esc(measure + (unit ? ', ' + unit : '')) +
          '</strong>' + key + (signed ? '<span>' + esc(note) + '</span>' : '') + '</div>';
        const ink = 'var(--g-color-text-primary,#111827)';
        const base = 'var(--g-color-base-background,#FFFFFF)';
        const head = 'position:sticky;top:0;z-index:2;font-weight:500;background:' + base;
        const side = 'position:sticky;left:0;z-index:1;font-weight:500;text-align:left;' +
          'overflow-wrap:anywhere;background:' + base;
        const corner = 'position:sticky;top:0;left:0;z-index:3;background:' + base;
        const header = labels.map(label =>
          `<th scope="col" style="${head}">${esc(label)}</th>`);

        // Размеры и подписи считаем по фактическому тексту. Узкая область прокручивается.
        function renderRow(label, row) {
          const cells = indices.map((source, column) => {
            const value = number(values[row][source]);
            const color = value === null ? 'transparent' : fill(value);
            const prefix = metricLabel || presentation.visible_title?.text ? measure +
              ' ' : '';
            const title = esc(label + ', ' + labels[column] + '\n' + prefix + text(
                value) +
              (value != null && unit ? ' ' + unit : ''));
            const style = 'border-radius:4px;text-align:center;white-space:nowrap;' +
              `height:calc((100% - 22px)/${rows.length});background:${color};` +
              'color:' + ink;
            const shown = compactAmount(value, presentation, format, unit, '', text(
              value));
            // Подложка за цифрами сохраняет шкалу цвета вокруг подписи.
            const plate =
              'border-radius:2px;padding:0 2px;background:color-mix(in srgb,' +
              base + ' 78%,transparent)';
            const body = presentation.labels.visible && value !== null ?
              '<span style="' + 'pointer-events:none;' + plate + '">' + esc(shown) +
              '</span>' : '';
            const key = `heat-${row}-${column}`;
            return `<td data-id="${key}" aria-label="${title}" style="${style}">${body}</td>`;
          });
          return `<tr><th scope="row" style="${side}">${esc(label)}</th>${cells.join('')}</tr>`;
        }
        const outer =
          `font:11px Inter,Arial,sans-serif;overflow:auto;isolation:isolate;color:${ink};` +
          'height:100%;box-sizing:border-box';
        const table =
          `width:100%;min-width:${width}px;height:100%;` +
          'border-spacing:3px;table-layout:fixed';
        return Editor.generateHtml(
          `<div style="${outer};display:flex;flex-direction:column">${scale}` +
          `<div style="min-height:0;flex:auto;overflow:auto"><table style="${table}">` +
          `<thead><tr><th style="${corner};width:${rowWidth}px"></th>` +
          `${header.join('')}</tr></thead>` +
          `<tbody>${rows.map(renderRow).join('')}</tbody></table></div></div>`);
      }
    }),
    tooltip: {
      renderer: Editor.wrapFn({
        args: [data, presentation, metricLabel || ''],
        fn: function(event, data, presentation, metricLabel) {
          const hit = /^heat-(\d+)-(\d+)$/.exec(event.target?.getAttribute('data-id'));
          if (!hit) return null;
          // @include displayNumber
          // @include isoWeek
          const en = presentation.locale === 'en';
          const settings = presentation.heatmap;
          // @include heatValues
          const row = Number(hit[1]),
            col = Number(hit[2]);
          const hourly = data.grain === 'hour' || data.hourly === true;
          if (row >= data.row_labels.length || col >= (hourly ? 24 : data.column_labels
              .length))
            return null;
          const source = hourly ? data.column_labels.findIndex(v =>
            Number(String(v).replace(/:00$/, '')) === col) : col;
          const raw = data.values[row][source];
          const value = raw == null || String(raw).trim() === '' || !Number.isFinite(Number(
              raw)) ?
            null : Number(raw);
          const label = data.column_labels[col];
          const period = hourly ? String(col).padStart(2, '0') + ':00' : data.grain ===
            'week' ?
            shortRange(data.column_ranges?.[col] || weekBounds(label)) : label;
          // Подписи из источника выводим только как текст.
          const escape = v => String(v).replace(/&/g, '&amp;').replace(/</g, '&lt;')
            .replace(/>/g, '&gt;');
          const shown = text(value) + (value !== null && unit ? ' ' + unit : '');
          const muted = '__SECONDARY_INK__';
          const tipStyle = '__TIP_STYLE__';
          const box = tipStyle + ';font:13px/18px Inter,Arial,sans-serif;max-width:320px;' +
            'overflow-wrap:anywhere;font-variant-numeric:tabular-nums';
          const line =
            'display:flex;justify-content:space-between;gap:16px;margin-top:7px;' +
            'padding-top:7px;border-top:1px solid var(--g-color-line-generic,#E5E7EB)';
          return Editor.generateHtml(
            `<div style="${box}"><b>${escape(data.row_labels[row])}</b>` +
            `<div style="color:${muted}">${escape(period)}</div>` +
            `<div style="${line}"><span>${escape(measure)}</span>` +
            `<strong>${escape(shown)}</strong>` +
            '</div></div>');
        }
      })
    }
  };
};
