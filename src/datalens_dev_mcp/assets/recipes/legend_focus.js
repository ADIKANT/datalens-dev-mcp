// При изменении состава рядов выбор в легенде сбрасывается.
function legendFocus(data) {
  if (!data.legendKey || typeof Chart === 'undefined' || !Chart.getState) return -1;
  const chosen = Chart.getState()?.seriesFocus;
  return chosen?.key === data.legendKey && Number.isInteger(chosen.index) &&
    chosen.index >= 0 && chosen.index < data.series.length ? chosen.index : -1;
}
