// Для всех видов структуры используем один знаменатель и одну легенду.
module.exports = function partToWhole(data, config, layout) {
  // @include displayNumber
  // @include comparisonFormat
  // @include dataMessages
  // @include seriesColors
  // @include themeInk
  // @include rowModel
  const bars = ['share_bars', 'share_column'].includes(layout.view);
  const helpers = rowModel(data, config, layout, bars ? ["value", "total"] : ["value"]);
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
  model.measure = data?.measureLabel || layout.measureLabel || (en ? 'Value' : 'Значение');
  model.showLegend = config.legend.mode !== 'hidden';
  model.view = layout.view;
  const subtotal = rows.reduce((sum, row) => sum + (row.value || 0), 0);
  const total = bars ? rows[0]?.total : subtotal;
  if (rows.some(row => row.value < 0 || !row.label)) throw new Error(
    'Expected nonnegative category amounts');
  if (new Set(rows.map(row => row.label)).size !== rows.length) throw new Error(
    'Duplicate category');
  if (rows.some(row => row.value == null)) model.status = dataMessages(en).incomplete;
  // Отбор категорий меняет видимую часть. Базу доли возвращает отдельный расчет источника.
  if (bars && !model.status) {
    if (rows.some(row => row.total == null)) model.status = dataMessages(en).incomplete;
    else if (total < 0 || rows.some(row => row.total !== total) ||
      subtotal - total > total * 1e-12) {
      throw new Error('Expected a common total covering all visible amounts');
    }
  }
  if (!model.status && !total) model.status = en ? 'Zero total. Shares undefined' :
    'Итог равен нулю. Доли не определены';
  model.total = label(total);
  // Внутри сегмента нужна короткая подпись с единицей, в подсказке сохраняем точность.
  const quantity = value => label(value) + (model.unit ? ' ' + model.unit : '');
  // Остаток виден в столбце, но не создает новую строку в выгрузке исходных данных.
  if (layout.view === 'share_column' && !model.status && total - subtotal > total * 1e-12) {
    const rest = total - subtotal;
    model.remainder = {
      label: en ? 'Outside selection' : 'Вне отбора',
      quantity: quantity(rest),
      fraction: rest / total,
      share: pct(rest / total * 100)
    };
  }
  for (const row of rows) {
    row.fraction = total ? row.value / total : 0;
    row.share = pct(row.fraction * 100);
    row.quantity = quantity(row.value);
    row.tip.push([en ? 'Total' : 'Итого', amount(total)]);
    row.tip.push([en ? 'Share of total' : 'Доля от итога', row.share]);
  }
  // @include legendEvents
  const action = layout.view === 'treemap' ? 'tiles' : 'slice';
  return {
    ...legendEvents(model, bars ? [] : rows.map(row => row.label), action),
    tooltip: rowTooltip(rows),
    render: Editor.wrapFn({
      args: [model],
      fn: function(options, model) {
        // @include rowView
        if (model.view === 'share_column') {
          const h = Math.min(460, Math.max(96, height - 2));
          const w = Math.min(122, Math.max(64, width * 0.28));
          const parts = model.remainder ? [...rows, model.remainder] : rows;
          let column = '';
          let captions = '';
          // Не растягиваем мелкие сегменты ради текста. Процент можно прочесть справа.
          for (const row of parts) {
            const id = row.id == null ? '' : key(row);
            const tone = row.tone || '__NEUTRAL_MARK__';
            const size = row.fraction * h;
            const inside = visible && size >= 25 && row.share.length * 8 + 12 < w;
            const box = 'display:grid;place-items:center;box-sizing:border-box;' +
              'box-shadow:inset 0 1px ' + back + ';background:' + tone + ';height:' + size +
              'px';
            const tag = 'padding:1px 4px;border-radius:3px;pointer-events:none;' +
              'white-space:nowrap;background:' + back;
            const text = inside ? '<b style="' + tag + '">' + esc(row.share) + '</b>' : '';
            if (size > 0) column += '<div ' + id + ' style="' + box + '">' + text +
              '</div>';
            const aside = visible && !inside ? ' (' + esc(row.share) + ')' : '';
            const amount = visible ? '<b>' + esc(row.quantity) + '</b>' + aside : '';
            const line = 'display:flex;align-items:baseline;gap:7px;min-width:0';
            const label = '<div style="pointer-events:none"><div>' + esc(row.label) +
              '</div>' + amount + '</div>';
            captions += '<div ' + id + ' style="' + line + '">' + dot(tone) + label +
              '</div>';
          }
          const list = 'display:flex;flex-direction:column;gap:8px;min-width:0';
          const wrap = 'display:grid;align-items:center;justify-content:center;gap:14px;' +
            'grid-template-columns:' + w + 'px minmax(0,220px)';
          return frame('<div style="' + wrap + '"><div>' + column + '</div>' +
            '<div data-id="contributions" style="' + list + '">' + captions +
            '</div></div>');
        }
        if (model.view === 'share_bars') {
          // @include barColumns
          const amounts = rows.map(row => row.mark);
          const name = model.measure + (model.unit ? ', ' + model.unit : '');
          const capacity = Math.max(6, Math.floor(width / 30));
          const columns = barColumns(rows.map(row => row.label), amounts.concat(name.slice(
            0, capacity)));
          const heading = Math.max(22, 17 * Math.ceil(name.length / capacity));
          const h = Math.min(52, Math.max(29, (height - (visible ? heading : 0)) / rows
            .length));
          const grid = 'display:grid;grid-template-columns:' + columns.grid +
            ';align-items:center;gap:10px;';
          const line = grid + 'min-height:' + h + 'px';
          const track = 'position:relative;display:flex;align-items:center;' +
            'justify-content:flex-end;height:23px;' +
            'border-radius:4px;pointer-events:none;background:' + tint;
          const label = 'position:relative;border-radius:3px;padding:0 4px;background:' +
            back;
          // Заголовки и числа занимают одни и те же колонки, включая узкие виджеты.
          const header = visible ? '<div style="' + grid + 'min-height:' + heading +
            'px;color:' +
            sub + '"><span></span><span style="text-align:right">' + (en ? 'Share, %' :
              'Доля, %') +
            '</span><span style="text-align:right">' + esc(name) + '</span></div>' : '';
          const body = rows.map(row => {
            const fill =
              'position:absolute;left:0;inset-block:0;border-radius:4px;background:' +
              model.main + ';width:' + row.fraction * 100 + '%';
            const share = visible ?
              '<b style="' + label + ';white-space:nowrap">' + esc(row.share) + '</b>' :
              '';
            return `<div ${key(row)} style="${line}">` +
              `<span style="pointer-events:none">${esc(row.label)}</span>` +
              `<div style="${track}"><span style="${fill}"></span>${share}</div>` +
              '<b style="text-align:right;pointer-events:none;white-space:nowrap">' +
              (visible ? esc(row.mark) : '') + '</b></div>';
          });
          return frame(header + body.join(''));
        }
        // @include legendFocus
        const interactive = canSelect(model);
        const tree = model.view === 'treemap';
        const focus = tree ? -1 : legendFocus(model);
        // Количество и доля остаются снаружи сектора. Длинное имя переносится по словам.
        const figures = visible ? rows.reduce((n, row) => Math.max(n, row.mark.length), 0) :
          0;
        const tableWidth = 10 + 65 + 3 * 12 + figures * 7 + 48;
        const side = model.showLegend && width >= 150 + 14 + tableWidth;
        const unit = visible && model.unit ?
          `<div style="color:${sub}">${esc(model.unit)}</div>` : '';

        // В список попадают и нулевые категории без видимой площади на графике.
        function breakdown() {
          const slim = width < tableWidth;
          return unit + rows.map(row => {
            const selected = focus === row.id;
            const cols = slim ? '10px minmax(0,1fr) auto' :
              '10px minmax(0,1fr) auto auto';
            const style = 'display:grid;grid-template-columns:' + cols +
              ';column-gap:12px;align-items:center;min-height:30px;border-bottom:1px solid ' +
              border + (selected ? ';font-weight:700;background:' + tint : '') +
              (!tree && interactive ? ';cursor:pointer' : '');
            const fixed = 'pointer-events:none;text-align:right;white-space:nowrap';
            const quantity = visible ? esc(row.mark) : '';
            const start = slim ? ';grid-column:2;text-align:left;white-space:normal' :
              '';
            const hint = !tree && interactive ? ' title="' + (selected ?
              (en ? 'Clear highlight' : 'Снять выделение') :
              (en ? 'Highlight segment' : 'Выделить сектор')) + '"' : '';
            return `<div ${key(row)}${hint} style="${style}">` +
              `<span style="pointer-events:none">${dot(row.tone)}</span>` +
              `<span style="pointer-events:none">${esc(row.label)}</span>` +
              `<b style="${fixed}${start}">${quantity}</b>` +
              `<span style="${fixed};min-width:47px">${esc(row.share)}</span></div>`;
          }).join('');
        }
        const reserved = side || !model.showLegend ? 6 : rows.length * 29 +
          (visible && model.unit ? 20 : 0) + 18;
        const room = side ? Math.min(width * 0.49, width - tableWidth - 14) : width;
        const size = Math.min(room, Math.max(110, height - reserved));
        const radius = size / 2 - 4;
        const items = rows.filter(row => row.value > 0);
        let shapes = '';
        let center = '';
        if (tree) {
          const listing = interactive && Chart.getState()?.tileList === model.legendKey;
          const button = listing ? (en ? 'Tiles' : 'Блоки') : (en ? 'List' : 'Список');
          const id = listing ? 'legend-view-tiles' : 'legend-view-list';
          const style = 'border:1px solid ' + border + ';padding:4px 10px;' +
            'cursor:pointer;border-radius:6px;font-weight:600;white-space:nowrap';
          const bar = 'display:flex;align-items:center;justify-content:space-between;' +
            'gap:12px;margin-bottom:6px;min-height:29px';
          const scale = en ? 'Tile area' : 'Площадь блока';
          const heading = listing ? (en ? 'All groups' : 'Все группы') :
            (model.unit ? scale + ', ' + esc(model.unit) : (en ? 'Area by value' :
              'Площадь по величине'));
          const toolbar = interactive ? `<div style="${bar}"><span>${heading}</span>` +
            `<span data-id="${id}" style="${style}">${button}</span></div>` : '';
          if (listing) return frame(toolbar + breakdown());
          let complete = visible && items.length === rows.length;
          // Делим большую сторону прямоугольника пропорционально сумме значений каждой части.
          function tiles(list, x, y, w, h) {
            if (list.length === 1) {
              const row = list[0];
              const shape =
                `<rect ${key(row)} x="${x}" y="${y}" width="${w}" height="${h}" ` +
                `fill="${row.tone}" stroke="${back}" stroke-width="2"/>`;
              const text = [row.label, row.quantity, row.share];
              const wide = Math.max(...text.map(word => word.length)) * 8 + 20;
              if (visible && w >= wide && h >= 66) {
                const panel = `<rect x="${x+5}" y="${y+5}" width="${wide-10}"` +
                  ` height="55" rx="4" fill="${back}"/>`;
                const labels = text.map((line, i) =>
                  `<text x="${x+10}" y="${y+19+i*17}" font-size="12"` +
                  ` fill="${ink}">${esc(line)}</text>`).join('');
                return shape + '<g pointer-events="none">' + panel + labels + '</g>';
              }
              complete = false;
              if (!visible || w < row.share.length * 7 + 14 || h < 30) return shape;
              const badge =
                `<rect x="${x+5}" y="${y+5}" width="${row.share.length*7+10}" ` +
                `height="20" rx="4" fill="${back}"/>`;
              return shape + '<g pointer-events="none">' + badge +
                `<text x="${x+10}" y="${y+19}" font-size="12"` +
                ` fill="${ink}">${esc(row.share)}</text></g>`;
            }
            // Делим по ближайшей половине суммы. Маленький остаток не займет узкую полосу.
            const weight = list.reduce((total, row) => total + row.value, 0);
            let middle = 1;
            let left = list[0].value;
            while (middle < list.length - 1 && 2 * left + list[middle].value < weight) {
              left += list[middle++].value;
            }
            const a = list.slice(0, middle),
              b = list.slice(middle);
            const split = left / weight;
            return w >= h ? tiles(a, x, y, w * split, h) + tiles(b, x + w * split, y, w * (
                1 - split), h) :
              tiles(a, x, y, w, h * split) + tiles(b, x, y + h * split, w, h * (1 - split));
          }
          const sorted = [...items].sort((a, b) => b.value - a.value);
          const lines = Math.max(1, Math.ceil(heading.length * 7 / Math.max(40, width -
            84)));
          const toolbarHeight = Math.max(30, lines * 17) + 6;
          const h = interactive ? Math.max(60, height - toolbarHeight) : height;
          const full = tiles(sorted, 0, 0, width, h);
          if (interactive || complete || !model.showLegend) {
            return frame(toolbar + `<svg width="${width}" height="${h}"` +
              ` style="display:block">${full}</svg>`);
          }
          // Без поддержки кликов мелкие и нулевые группы остаются в статичной легенде.
          shapes = tiles(sorted, 0, 0, size, size);
        } else {
          const c = size / 2;
          // Отсчет угла начинаем с верхней точки окружности.
          const point = t => [c + radius * Math.sin(t), c - radius * Math.cos(t)].join(',');
          let angle = 0;
          for (const row of items) {
            const end = angle + 2 * Math.PI * row.fraction;
            const picked = focus === row.id;
            const fill = `fill="${row.tone}" stroke="${picked ? ink : back}"` +
              ` stroke-width="${picked ? 3 : 1.5}"` +
              (interactive ? ' style="cursor:pointer"' : '');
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
        const body = 'display:flex;gap:14px;align-items:center;min-height:100%;' +
          'justify-content:center;flex-direction:' + (side ? 'row' : 'column');
        const panel = 'font-size:12px;flex:1;min-width:0;align-self:' +
          (side ? 'center' : 'stretch');
        return frame(`<div style="${body}">${chart}` +
          (model.showLegend ? `<div style="${panel}">${breakdown()}</div>` : '') +
          '</div>');
      }
    })
  };
};
