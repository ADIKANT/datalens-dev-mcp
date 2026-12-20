// Передаем разметку из рендера. Текст из данных экранируем до вызова.
// Каждый ключ легенды занимает свое место в одной строке с переключателем.
function seriesToolbar(controls, keys, unit) {
  const modes = controls ? '<div style="display:inline-flex;align-items:center;gap:4px;' +
    'flex-wrap:wrap;max-width:100%">' + controls + '</div>' : '';
  const suffix = unit ? '<span style="margin-left:auto;white-space:nowrap">' + unit + '</span>' :
    '';
  return '<div style="display:flex;align-items:center;flex-wrap:wrap;gap:4px 12px;' +
    'flex:none;max-width:100%">' + modes + keys + suffix + '</div>';
}
