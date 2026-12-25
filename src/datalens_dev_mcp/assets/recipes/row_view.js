// Все размеры зависят от области виджета. Прокрутка принадлежит графику.
const width = Math.max(100, (Number(options.width) || 560) - 24);
const height = Math.max(64, (Number(options.height) || 320) - 20);
const ink = 'var(--g-color-text-primary,#17242B)';
const sub = '__SECONDARY_INK__';
const border = 'var(--g-color-line-generic,#DFE5E9)';
const back = 'var(--g-color-base-background,#fff)';
const tint = 'var(--g-color-base-generic,#EFF3F5)';
// Подписи вставляем в текст и в атрибуты, поэтому экранируем и кавычки.
const esc = value => String(value ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
const key = row => `data-id="datum-${row.id}"`;
const visible = model.visible;
const en = model.en;
const rows = model.rows;
// Обозначение ряда не сжимается рядом с длинным названием.
const dot = color => '<span style="display:inline-block;flex:none;border-radius:50%;' +
  `width:9px;height:9px;background:${esc(color)}"></span>`;

// Легенду переносим по элементам, сохраняя доступ к каждой подписи.
function frame(body, focus = -1, interactive = false) {
  const legend = model.legend.map((item, i) => {
    const enabled = interactive && !item.marker;
    const select = enabled ? ' data-id="legend-' + i + '"' : '';
    const style = 'display:flex;align-items:center;gap:6px;min-width:0;' +
      (enabled ? 'cursor:pointer;' : '') +
      (focus === i ? 'font-weight:700;text-decoration:underline;' : '');
    const hint = focus === i ? (en ? 'Show all series' : 'Показать все ряды') :
      (en ? 'Show only this series' : 'Показать только этот ряд');
    const title = enabled ? ' title="' + hint + '"' : '';
    const mark = item.marker ? '<span style="height:15px;border-left:3px solid ' +
      esc(item.color) + '"></span>' : dot(item.color);
    return '<span' + select + title + ' style="' + style + '">' +
      '<span style="pointer-events:none;display:flex">' + mark + '</span>' +
      '<span style="pointer-events:none">' + esc(item.label) + '</span></span>';
  }).join('');
  const legendStyle = 'display:flex;flex-wrap:wrap;gap:5px 15px;align-items:center;' +
    'font-size:12px;margin-bottom:10px';
  const style = 'box-sizing:border-box;height:100%;width:100%;overflow:auto;' +
    (model.view === 'normalized_column' ? 'display:flex;flex-direction:column;' : '') +
    'padding:9px 12px;font:12px/1.4 Inter,Arial,sans-serif;overflow-wrap:anywhere;' +
    'font-variant-numeric:tabular-nums;color:' + ink;
  const content = model.status ? '<div role="status">' + esc(model.status) + '</div>' :
    (legend && model.showLegend ? `<div style="${legendStyle}">${legend}</div>` : '') + body;
  return Editor.generateHtml(`<div style="${style}">${content}</div>`);
}
if (model.status) return frame('');
