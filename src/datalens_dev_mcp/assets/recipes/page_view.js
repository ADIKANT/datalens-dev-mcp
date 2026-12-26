// Нумерация начинается с единицы. Состояние не переходит к другой выборке.
// Кнопки идут в начале дерева, чтобы число строк не меняло адреса обработчиков.
function pageView(count, size, token, en, action) {
  const last = Math.max(1, Math.ceil(count / size));
  const state = typeof Chart === 'undefined' ? {} : Chart.getState?.() || {};
  const current = state.pageToken === token ? state.pageNumber : 1;
  const page = Number.isSafeInteger(current) ? Math.max(1, Math.min(current, last)) : 1;
  const steps = {
    first: 1,
    prev: page - 1,
    next: page + 1,
    last
  };
  const start = (page - 1) * size;
  const end = Math.min(count, start + size);
  if (action) {
    const key = /^page-(first|prev|next|last)$/.exec(action)?.[1];
    if (key && typeof Chart !== 'undefined' && Chart.setState) {
      Chart.setState({
        ...state,
        pageToken: token,
        pageNumber: Math.max(1, Math.min(last, steps[key]))
      });
    }
    return;
  }
  if (last === 1) return {
    start,
    end,
    html: ''
  };
  // Кнопка меняет только страницу, сохраняя фильтры.
  const button = (name, icon, title) => {
    const disabled = steps[name] <= 1 && page === 1 || steps[name] >= last && page === last;
    const ink = disabled ? '__SECONDARY_INK__' :
      'color-mix(in srgb,#1489EA 54%,var(--g-color-text-primary,#142C41))';
    return '<span data-id="page-' + name + '" aria-label="' + title + '" style="' +
      'display:inline-flex;align-items:center;justify-content:center;' +
      'width:32px;height:30px;' +
      'font-size:20px;color:' + ink + ';cursor:' + (disabled ? 'default' : 'pointer') + '">' +
      icon + '</span>';
  };
  const range = (start + 1) + '–' + end + (en ? ' of ' : ' из ') + count;
  const html = '<div style="order:5;flex:none;height:32px;display:flex;align-items:center;' +
    'justify-content:center;gap:2px;' +
    'border-top:1px solid var(--g-color-line-generic,#DDD);' +
    'font-size:12px;white-space:nowrap">' +
    button('first', '«', en ? 'First' : 'В начало') +
    button('prev', '‹', en ? 'Previous' : 'Назад') + '<span>' + range + '</span>' +
    button('next', '›', en ? 'Next' : 'Далее') +
    button('last', '»', en ? 'Last' : 'В конец') + '</div>';
  return {
    start,
    end,
    html
  };
}
