// Для всех видов структуры используем один знаменатель и одну легенду.
module.exports = function partToWhole(data, config, layout) {
  // @include displayNumber
  // @include comparisonFormat
  // @include dataMessages
  // @include seriesColors
  // @include rowModel
  const helpers = rowModel(data, config, layout, ["value"]);
  const {
    model,
    amount,
    label,
    pct,
    color,
    delta,
    main
  } = helpers;
  const {
    rows,
    en
  } = model;
  model.main = main;
  model.showLegend = config.legend.mode !== 'hidden';
  model.view = layout.view;
  const total = rows.reduce((sum, row) => sum + (row.value || 0), 0);
  if (rows.some(row => row.value < 0 || !row.label)) throw new Error(
    'Expected nonnegative category amounts');
  if (new Set(rows.map(row => row.label)).size !== rows.length) throw new Error(
    'Duplicate category');
  if (rows.some(row => row.value == null)) model.status = dataMessages(en).incomplete;
  if (!model.status && !total) model.status = en ? 'Zero total. Shares undefined' :
    'Итог равен нулю. Доли не определены';
  model.total = label(total);
  for (const row of rows) {
    row.fraction = total ? row.value / total : 0;
    row.share = pct(row.fraction * 100);
    row.tip.push([en ? 'Share of total' : 'Доля от итога', row.share]);
  }
  return {
    tooltip: rowTooltip(rows),
    render: Editor.wrapFn({
      args: [model],
      fn: function(options, model) {
        // @include rowView
        // Подписи остаются в отдельной колонке. Они не обрезаются у края сектора.
        const side = width >= 480;
        const reserved = side || !model.showLegend ? 6 : rows.length * 29 +
          (visible && model.unit ? 20 : 0) + 18;
        const size = Math.max(100, Math.min(height - reserved, side ? width * 0.45 : width,
          side ? 420 : 254));
        const radius = size / 2 - 4;
        const items = rows.filter(row => row.value > 0);
        let shapes = '';
        let center = '';
        if (model.view === 'treemap') {
          // Делим большую сторону прямоугольника пропорционально сумме значений каждой части.
          function tiles(list, x, y, w, h) {
            if (list.length === 1) {
              const row = list[0];
              const shape =
                `<rect ${key(row)} x="${x}" y="${y}" width="${w}" height="${h}" ` +
                `fill="${row.tone}" stroke="${back}" stroke-width="2"/>`;
              if (!visible || w < row.share.length * 7 + 14 || h < 30) return shape;
              const badge =
                `<rect x="${x+5}" y="${y+5}" width="${row.share.length*7+10}" ` +
                `height="20" rx="4" fill="${back}"/>`;
              return shape + '<g pointer-events="none">' + badge +
                `<text x="${x+10}" y="${y+19}" font-size="12"` +
                ` fill="${ink}">${esc(row.share)}</text></g>`;
            }
            const middle = Math.ceil(list.length / 2);
            const a = list.slice(0, middle),
              b = list.slice(middle);
            // Площадь каждой группы пропорциональна сумме.
            const weight = group => group.reduce((total, row) => total + row.value, 0);
            const split = weight(a) / weight(list);
            return w >= h ? tiles(a, x, y, w * split, h) + tiles(b, x + w * split, y, w * (
                1 - split), h) :
              tiles(a, x, y, w, h * split) + tiles(b, x, y + h * split, w, h * (1 - split));
          }
          shapes = tiles([...items].sort((a, b) => b.value - a.value), 0, 0, size, size);
        } else {
          const c = size / 2;
          // Отсчет угла начинаем с верхней точки окружности.
          const point = t => [c + radius * Math.sin(t), c - radius * Math.cos(t)].join(',');
          let angle = 0;
          for (const row of items) {
            const end = angle + 2 * Math.PI * row.fraction;
            const fill = `fill="${row.tone}" stroke="${back}" stroke-width="1.5"`;
            const arc = `A${radius},${radius} 0 ${row.fraction>0.5?1:0} 1 ${point(end)}`;
            const path = `M${c},${c} L${point(angle)} ${arc} Z`;
            shapes += items.length === 1 ?
              `<circle ${key(row)} cx="${c}" cy="${c}" r="${radius}" ${fill}/>` :
              `<path ${key(row)} d="${path}" ${fill}/>`;
            angle = end;
          }
          if (model.view === 'donut') {
            center = `<circle cx="${c}" cy="${c}" r="${radius*0.60}" fill="${back}"/>`;
            if (visible && model.total.length * 9 < radius) {
              center += `<text x="${c}" y="${c+5}" text-anchor="middle" fill="${ink}" ` +
                `font-weight="600" font-size="15">${esc(model.total)}</text>`;
            }
          }
        }
        const chart =
          `<svg viewBox="0 0 ${size} ${size}" width="${size}" height="${size}" ` +
          `style="flex:none">${shapes}${center}</svg>`;
        const list = rows.map(row => {
          const style =
            'display:grid;grid-template-columns:10px minmax(45px,1fr) auto auto;' +
            'gap:8px;align-items:center;min-height:29px;border-bottom:1px solid ' +
            border;
          const fixed = 'pointer-events:none;white-space:nowrap;text-align:right';
          return `<div ${key(row)} style="${style}">` +
            `<span style="pointer-events:none">${dot(row.tone)}</span>` +
            `<span style="pointer-events:none">${esc(row.label)}</span>` +
            `<b style="${fixed}">${visible?esc(row.mark):''}</b>` +
            `<span style="${fixed};min-width:47px">${esc(row.share)}</span></div>`;
        }).join('');
        const unit = visible && model.unit ?
          `<div style="color:${sub}">${esc(model.unit)}</div>` : '';
        const body = 'display:flex;gap:14px;align-items:center;min-height:100%;' +
          'justify-content:center;flex-direction:' + (side ? 'row' : 'column');
        const panel = 'font-size:12px;flex:1;min-width:0;align-self:' + (side ? 'center' :
          'stretch');
        return frame(`<div style="${body}">${chart}` +
          (model.showLegend ? `<div style="${panel}">${unit}${list}</div>` : '') +
          '</div>');
      }
    })
  };
};
