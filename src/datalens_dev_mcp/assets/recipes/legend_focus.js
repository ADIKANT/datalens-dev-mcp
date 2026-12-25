// Без поддержки состояния оставляем статичную легенду без ложных кнопок.
function canSelect(data) {
  return data.legendKey && typeof Chart !== 'undefined' && typeof Chart.getState === 'function' &&
    typeof Chart.setState === 'function';
}

// После изменения состава рядов старый индекс уже может указывать на другую серию.
function legendFocus(data) {
  if (!canSelect(data)) return -1;
  const chosen = Chart.getState()?.seriesFocus;
  return chosen?.key === data.legendKey && Number.isInteger(chosen.index) &&
    chosen.index >= 0 && chosen.index < data.legendSize ? chosen.index : -1;
}
