// Сортируем только недели с известными датами. Позиции значений и итогов сдвигаем вместе.
module.exports = function renderWeeklyTotals(data, config) {
  const weeks = Array.isArray(data?.weeks) ? data.weeks : [];
  const rows = Array.isArray(data?.rows) ? data.rows : [];
  const indices = weeks.map((_, index) => index);
  const times = weeks.map(week => Date.parse(week.date_from));
  if (times.every(Number.isFinite)) indices.sort((a, b) => times[a] - times[b]);

  // Итог по пустой выборке остается пропуском. У неаддитивных мер берем итог из источника.
  function total(values) {
    if (config.table.totals_additive === false) return undefined;
    const observed = values.filter(value => value != null && String(value).trim() !== '');
    return observed.length ? observed.reduce((sum, value) => sum + Number(value), 0) : null;
  }
  const sums = Array.isArray(data?.total_values) ? data.total_values :
    weeks.map((_, i) => total(rows.map(row => row.values?.[i])));
  const prepared = {
    ...data,
    weeks: indices.map(i => weeks[i]),
    rows: rows.map(row => ({
      ...row,
      values: indices.map(i => row.values?.[i]),
      total: row.total === undefined ? total(row.values || []) : row.total
    })),
    total_values: indices.map(i => sums[i]),
    grand_total: data?.grand_total === undefined ? total(sums) : data.grand_total
  };
  const en = config.locale === 'en';
  const incomplete = rows.some(row => !Array.isArray(row.values) || row.values.length !== weeks
      .length) ||
    sums.length !== weeks.length;
  const unavailable = config.table.totals_additive === false && (!Array.isArray(data
      ?.total_values) ||
    data?.grand_total === undefined || rows.some(row => row.total === undefined));
  // @include dataMessages
  const messages = dataMessages(en, data?.coverage);
  const state = data?.state || (!rows.length ? 'no_data' : '');
  const message = messages[state] || (incomplete ? messages.incomplete :
    unavailable ? messages.totals : '');

  return {
    render: Editor.wrapFn({
      args: [prepared, config, message],
      fn: function(options, prepared, presentation, message) {
        // @include displayNumber

        // Экранируем текст из источника до вставки в разметку.
        const escape = value => String(value ?? '')
          .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
          .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
        if (message) return Editor.generateHtml(
          `<div role="status">${escape(message)}</div>`);
        const table = presentation.table;
        const widths = table.widths || {};
        const first = Number(widths.first) > 0 ? Number(widths.first) : 132;
        const period = Number(widths.period) > 0 ? Number(widths.period) : 82;
        const last = Number(widths.total) > 0 ? Number(widths.total) : 96;
        const labels = presentation.labels;
        const format = labels.value_scale || (labels.unit === '%' ? 'percent' :
          'decimal' + (labels.precision || 0));
        const number = value => displayNumber(value, presentation, format);
        const en = presentation.locale === 'en';
        const totalLabel = en ? 'TOTAL' : 'ИТОГО';
        const {
          weeks,
          rows
        } = prepared;
        const minWidth = first + weeks.length * period + last;
        const theme = presentation.states_theme.theme;
        const dark = theme === 'dark';
        const surface = dark ? '#202124' : theme === 'light' ? '#ffffff' :
          'var(--g-color-base-background,#ffffff)';
        const ink = dark ? '#f1f3f5' : theme === 'light' ? '#101828' :
          'var(--g-color-text-primary,#101828)';
        const line = 'var(--g-color-line-generic,#d0d5dd)';
        const header = dark ? '#303134' : theme === 'light' ? '#f8fafc' :
          'var(--g-color-base-generic,#f8fafc)';
        const total = dark ? '#26364f' : theme === 'light' ? '#e8effb' :
          'var(--g-color-base-info-light,rgba(60,120,214,.12))';
        const alternate = dark ? '#292a2d' : theme === 'light' ? '#f7f8fa' :
          'var(--g-color-base-generic-ultralight,rgba(124,136,160,.06))';

        // Непрозрачная подложка защищает закрепленные ячейки при горизонтальной прокрутке.
        // Правую колонку освобождаем на узком экране, если она перекроет поле периода.
        function cell(value, role, tint, id = '', heading = false) {
          const key = role === 'key';
          const edge = role === 'total';
          const width = key ? first : edge ? last : period;
          const sticky = key && options.width > first + period ?
            'position:sticky;left:0;z-index:2;' :
            edge && options.width >= first + last + period + 10 ?
            'position:sticky;right:0;z-index:2;' : '';
          const alignment = heading || key ? 'flex-start' : 'flex-end';
          const weight = heading || key || edge ? 700 : 400;
          const fill = `linear-gradient(${tint},${tint}),${surface}`;
          const whiteSpace = heading || key ? 'normal' : 'nowrap';
          const style =
            'box-sizing:border-box;display:flex;align-items:center;min-width:0;' +
            `${sticky}flex:0 0 ${width}px;justify-content:${alignment};padding:6px 10px;` +
            `background:${fill};border-bottom:1px solid ${line};border-right:1px solid ${line};` +
            `color:${ink};font-weight:${weight};font-size:${heading ? 12 : 13}px;` +
            'font-variant-numeric:tabular-nums;overflow:hidden;text-overflow:ellipsis;' +
            `white-space:${whiteSpace};cursor:help;line-height:16px;overflow-wrap:anywhere`;
          const text = escape(value);
          const keyAttr = id ? ` data-id="${id}"` : '';
          const info = `title="${text}" aria-label="${text}"`;
          const hover = heading && id ? ';cursor:help' : '';
          return `<div${keyAttr} ${info} style="${style}${hover}">${text}</div>`;
        }

        // Весь ряд, включая закрепленные края, имеет общую высоту и ширину.
        function rowHtml(cells, sticky = '') {
          const style =
            `display:flex;width:${minWidth}px;min-width:${minWidth}px;min-height:40px;` +
            (sticky ? `position:sticky;${sticky}:0;z-index:4;` : '');
          return `<div style="${style}">${cells.join('')}</div>`;
        }
        // @include isoWeek
        // Утвержденный производственный календарь имеет приоритет перед ISO.
        function weekHeading(week) {
          if (week.label && week.label !== week.key) return week.label;
          const number = isoWeek(week.date_from, en) || week.label || week.key;
          const bounds = weekDates(week);
          if (bounds.length === 2 && bounds[0].slice(0, 4) !== bounds[1].slice(0, 4)) {
            return number + ' ' + shortRange(bounds.join(' — '));
          }
          const days = bounds.map(day =>
            String(day).slice(8, 10) + '.' + String(day).slice(5, 7));
          return [number, days.join('–')].filter(Boolean).join(' ');
        }
        const group = table.first_column_label || (en ? 'Group' : 'Группа');
        const head = rowHtml([
          cell(group, 'key', header, '', true),
          ...weeks.map((week, j) => cell(weekHeading(week), 'period', header,
            'weekly-head-' + j, true)),
          cell(totalLabel, 'total', total, 'weekly-head-total', true)
        ], 'top');
        const body = rows.map((row, i) => {
          const fill = i % 2 ? alternate : surface;
          const values = row.values.map((value, j) =>
            cell(number(value), 'period', fill, `weekly-cell-${i}-${j}`));
          return rowHtml([
            cell(row.label, 'key', fill, `weekly-row-label-${i}`),
            ...values,
            cell(number(row.total), 'total', total, `weekly-row-total-${i}`)
          ]);
        }).join('');
        const bottom = rowHtml([
          cell(totalLabel, 'key', header),
          ...prepared.total_values.map(value => cell(number(value), 'period', header)),
          cell(number(prepared.grand_total), 'total', total)
        ], options.height >= 130 ? 'bottom' : '');
        const title = presentation.visible_title;
        const heading = title.visible && title.owner === 'body' ?
          `<div style="font-weight:700">${escape(title.text)}</div>` : '';
        const spacing = presentation.geometry.spacing;
        const style =
          'box-sizing:border-box;width:100%;height:100%;min-height:0;display:flex;' +
          `flex-direction:column;padding:${spacing}px;color:${ink};` +
          'font-family:Inter,Arial,sans-serif;overflow:hidden';
        const scroll =
          'min-height:0;width:100%;overflow:auto;border-radius:8px;flex:1 1 auto';
        return Editor.generateHtml(
          `<div style="${style}">${heading}<div style="${scroll}">` +
          head + body + bottom + '</div></div>');
      }
    }),
    tooltip: {
      renderer: Editor.wrapFn({
        args: [prepared, config, rows.some(row => row.total !== undefined)],
        fn: function(event, prepared, presentation, sourceTotals) {
          // @include hintText
          // @include displayNumber
          // @include isoWeek
          const tipStyle = '__TIP_STYLE__';
          // Экранируем текст из источника до вставки в разметку.
          const escape = value => String(value ?? '').replace(/&/g, '&amp;')
            .replace(/</g, '&lt;').replace(/>/g, '&gt;');
          const id = event.target?.getAttribute('data-id') || '';
          const head = id.match(/^weekly-head-(total|\d+)$/);
          if (head) {
            const en = presentation.locale === 'en';
            const week = prepared.weeks[Number(head[1])];
            const unit = presentation.labels.unit;
            const lines = [];
            if (head[1] === 'total') {
              const provided = presentation.table.totals_additive === false || sourceTotals;
              lines.push(provided ? (en ?
                  'Total for the selected weeks. Source totals take precedence' :
                  'Итог за выбранные недели. Если источник передает итог, показано его значение'
                ) :
                (en ? 'Sum of the available weekly values' :
                  'Сумма значений за недели с данными'));
            } else if (week) {
              const range = weekDates(week).join(' – ');
              const label = hintText(week.hint) || week.label || week.key || (en ? 'Week' :
                'Неделя');
              lines.push(label, range);
            } else return '';
            if (unit && !['from_field', 'count'].includes(unit)) lines.push(unit);
            return Editor.generateHtml(
              '<div style="' + tipStyle + ';max-width:320px;overflow-wrap:anywhere">' +
              lines.filter(Boolean).map(escape).join('<br>') + '</div>');
          }
          const match = id.match(/^weekly-(row-label|row-total|cell)-(\d+)(?:-(\d+))?$/);
          if (!match) return '';
          const row = prepared.rows[Number(match[2])];
          if (!row) return '';
          let content = '<strong>' + escape(row.label) + '</strong>';
          if (match[1] === 'cell') {
            const week = prepared.weeks[Number(match[3])];
            const range = weekDates(week);
            const label = week.label || isoWeek(week.date_from, presentation.locale ===
              'en');
            const days = [...new Set(range.filter(Boolean))].join('–');
            content += '<div>' + escape([label, days].filter(Boolean).join(', ')) +
              '</div>';
          }
          if (match[1] !== 'row-label') {
            const value = match[1] === 'cell' ? row.values[Number(match[3])] : row.total;
            const labels = presentation.labels;
            const unit = ['from_field', 'count'].includes(labels.unit) ? '' : labels.unit;
            const format = labels.value_scale || 'decimal' + (labels.precision || 0);
            content += '<div>' + escape(displayNumber(value, presentation, format, unit)) +
              '</div>';
          }
          return Editor.generateHtml(
            `<div style="${tipStyle};white-space:pre-wrap">${content}</div>`);
        }
      })
    }
  };
};
