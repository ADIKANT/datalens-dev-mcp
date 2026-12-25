// Выбор действует только на текущее представление и набор ключей. Данные не фильтруем.
function legendEvents(model, names, mode = 'series') {
  const list = mode === 'tiles';
  const ready = model.kind === 'combo' || !model.status;
  const enabled = model.showLegend && ready && (list || names.length > 1);
  model.legendKey = enabled ? JSON.stringify([model.view || model.kind, mode, names]) : null;
  model.legendSize = names.length;
  if (!enabled) return {};
  return {
    events: {
      click: Editor.wrapFn({
        args: [model.legendKey, names.length, mode],
        fn: function(event, key, count, mode) {
          const id = event.target?.getAttribute?.('data-id') || '';
          if (typeof Chart === 'undefined' || typeof Chart.getState !== 'function' ||
            typeof Chart.setState !== 'function') return;
          // У кнопок списка и блоков свои адреса. Заголовок и подсказка их не меняют.
          if (mode === 'tiles') {
            if (id !== 'legend-view-list' && id !== 'legend-view-tiles') return;
            const state = Chart.getState() || {};
            Chart.setState({
              ...state,
              tileList: id === 'legend-view-list' ? key : null
            });
            return;
          }
          const prefix = mode === 'series' ? /^legend-(\d+)$/ : /^datum-(\d+)$/;
          const match = prefix.exec(id);
          if (!match || Number(match[1]) >= count) return;
          const index = Number(match[1]);
          const state = Chart.getState() || {};
          const active = state.seriesFocus;
          const clear = active?.key === key && active.index === index;
          Chart.setState({
            ...state,
            seriesFocus: clear ? null : {
              key,
              index
            }
          });
        }
      })
    }
  };
}
