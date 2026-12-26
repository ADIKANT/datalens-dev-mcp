// Источник отдает одну дополнительную группу для проверки следующей страницы.
function pageControls(spec, locale) {
  const events = (Editor.getLoadedData() || {})[spec.alias];
  const params = Editor.getParams() || {};
  const raw = Number([].concat(params[spec.parameter] || [])[0]);
  const page = Number.isSafeInteger(raw) && raw > 0 ? raw : 1;
  const controls = [];
  const rows = Array.isArray(events) ? events.filter(e => e?.event === 'row') : [];
  const fields = Array.isArray(events) ? events.find(e => e?.event === 'metadata')?.data?.names :
[];
  const limit = fields?.indexOf(spec.size_field) ?? -1;
  const group = fields?.indexOf(spec.group_field) ?? -1;
  const size = Number(rows[0]?.data?.[limit]);
  const count = group < 0 ? rows.length : new Set(rows.map(row => String(row.data[group]))).size;
  const more = Number.isSafeInteger(size) && size > 0 && count > size;
  if (page === 1 && !more) return {
    controls
  };
  const en = locale === 'en';
  // Кнопка меняет только страницу, сохраняя фильтры.
  const button = (label, next) => ({
    type: 'button',
    label,
    updateOnChange: true,
    onClick: {
      action: 'setParams',
      mode: 'merge',
      args: next ? {
        [spec.parameter]: [String(next)]
      } : {}
    }
  });
  if (page > 2) controls.push(button(en ? 'First' : 'В начало', 1));
  if (page > 1) controls.push(button(en ? 'Previous' : 'Назад', page - 1));
  const first = (page - 1) * size + 1;
  const last = first + Math.min(count, size) - 1;
  const range = size > 0 && count > 0 ? ' (' + first + '–' + last + ')' : '';
  controls.push({
    type: 'input',
    label: (en ? 'Page ' : 'Страница ') + page + range,
    param: spec.parameter,
    width: '220px',
    required: true,
    updateOnChange: false
  });
  controls.push(button(en ? 'Go' : 'Перейти'));
  if (more) controls.push(button(en ? 'Next' : 'Далее', page + 1));
  return {
    controls
  };
}
