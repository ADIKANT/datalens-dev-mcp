// Период данных и время загрузки берутся из разных полей. Часы браузера не участвуют.
module.exports = function sourceStatus(data, config) {
  return {
    render: Editor.wrapFn({
      args: [data, config.locale === 'en'],
      fn: function(options, data, en) {
        // @include dataMessages
        // Имя источника приходит из данных и может содержать символы разметки.
        const escape = x => String(x ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
          .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
        const rows = data.rows || [];
        const messages = dataMessages(en, data?.coverage);
        const reason = messages[data.state] || (!rows.length ? messages.no_data : '');
        if (reason) return Editor.generateHtml('<div role="status">' + escape(reason) +
          '</div>');
        const kinds = en ? {
          load: 'Load',
          file: 'File modified',
          connection: 'Connection version',
          model: 'Model version'
        } : {
          load: 'Загрузка',
          file: 'Файл изменен',
          connection: 'Версия подключения',
          model: 'Версия модели'
        };
        const title = en ? ['Source', 'Data through', 'Last update'] : ['Источник',
          'Данные по', 'Обновление'
        ];
        const missing = en ? 'Time unavailable' : 'Нет времени обновления';
        const narrow = Number(options.width) < 500;
        const border = 'var(--g-color-line-generic,#DEE4E8)';
        const sub = 'var(--g-color-text-secondary,#68737F)';
        const rowStyle = 'display:grid;align-items:center;column-gap:12px;padding:5px 0;' +
          'border-bottom:1px solid ' + border + ';grid-template-columns:' +
          (narrow ? '1fr' : 'minmax(92px,1fr) minmax(86px,.8fr) minmax(160px,1.4fr)');
        // Время версии файла нельзя выдавать за время успешной загрузки таблицы.
        function line(row) {
          if (!row.source) throw new Error('Missing source name');
          const kind = Object.prototype.hasOwnProperty.call(kinds, row.kind) ? kinds[row
            .kind] : '';
          const value = String(row.updated_at || '').trim();
          const zone = String(row.zone || '').trim();
          const offset = /(?:Z|[+-]\d\d:\d\d)$/.test(value);
          const format =
            /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d\d:\d\d)?$/;
          const day = value.slice(0, 10);
          const valid = format.test(value) && Number.isFinite(Date.parse(value)) &&
            Number.isFinite(Date.parse(day)) && new Date(day).toISOString().slice(0, 10) ===
            day;
          const known = kind && valid && (zone || offset);
          const update = known ? value.replace('T', ' ') + (offset ? '' : ' ' + zone) :
            missing;
          const cutoff = row.through || '–';
          const detail = `<span style="color:${sub}">${escape(kind)} </span>`;
          return `<div style="${rowStyle}"><strong>${escape(row.source)}</strong>` +
            `<span>${narrow?title[1]+' ':''}${escape(cutoff)}</span>` +
            `<span>${detail}${escape(update)}</span></div>`;
        }
        const header = narrow ? '' : `<div style="${rowStyle};color:${sub}">` +
          title.map(t => '<span>' + t + '</span>').join('') + '</div>';
        const style = 'overflow:auto;height:100%;box-sizing:border-box;padding:4px 12px;' +
          'font:12px/1.4 Inter,Arial,sans-serif;overflow-wrap:anywhere;' +
          'font-variant-numeric:tabular-nums;color:var(--g-color-text-primary,#1C252D)';
        return Editor.generateHtml(
          `<div style="${style}">${header}${rows.map(line).join('')}</div>`);
      }
    })
  };
};
