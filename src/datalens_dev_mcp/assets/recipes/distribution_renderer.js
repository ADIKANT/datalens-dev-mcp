// Единицы и границы интервалов задаются данными. Квантили вычисляет источник.
module.exports = function distribution(data, config, layout) {
  // @include displayNumber
  // @include comparisonFormat
  // @include dataMessages
  // @include seriesColors
  // @include themeInk
  // @include rowModel
  const helpers = rowModel(data, config, layout, ["value", "from", "to", "x", "y", "size", "low",
    "q1", "median", "q3", "high"
  ]);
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
  const view = layout.view;
  model.view = view;
  model.xLabel = layout.x_label || 'X';
  model.yLabel = layout.y_label || 'Y';
  model.sizeLabel = layout.size_label || (en ? 'Size' : 'Размер');
  // Координаты измеряются в разных единицах. Не применяем к ним формат одной меры.
  const coordinate = value => String(value).replace('.', en ? '.' : ',');
  const bins = view === 'histogram';
  const boxes = view === 'box_plot';
  if (bins) rows.sort((a, b) => a.from - b.from);
  const names = new Set();
  const rangeKeys = ['low', 'q1', 'median', 'q3', 'high'];
  const rangeNames = en ? ['Minimum', 'Q1', 'Median', 'Q3', 'Maximum'] : ['Минимум',
    'Первый квартиль', 'Медиана', 'Третий квартиль', 'Максимум'
  ];
  for (const [i, row] of rows.entries()) {
    row.id = i;
    if (bins) {
      if (row.from == null || row.to == null || row.to <= row.from || row.value < 0 ||
        i && row.from < rows[i - 1].to) throw new Error('Invalid histogram interval');
      const span = row.to - row.from;
      const first = rows[0].to - rows[0].from;
      if (Math.abs(span - first) > first * 1e-8 || i &&
        Math.abs(row.from - rows[i - 1].to) > first * 1e-8) {
        throw new Error('Expected contiguous bins of equal width');
      }
      row.title = String(row.from) + '–' + String(row.to);
      if (layout.x_label) row.title = layout.x_label + ', ' + row.title;
      continue;
    }
    row.tip = [];
    if (boxes) {
      const values = rangeKeys.map(key => row[key]);
      if (values.some((v, j) => v === null || j && v < values[j - 1])) throw new Error(
        'Invalid quantiles');
      row.tip = values.map((v, j) => [rangeNames[j], amount(v)]);
      row.mark = label(row.median);
      continue;
    }
    if (row.x == null || row.y == null || view === 'bubble' && !(row.size > 0)) {
      throw new Error('Point coordinates and positive bubble sizes are required');
    }
    if (row.series != null) names.add(row.series);
    row.tone = row.series != null ? color(row.series) : main;
    row.title = [row.label, row.series].filter(Boolean).join(', ');
    row.tip = [
      [model.xLabel, coordinate(row.x)],
      [model.yLabel, coordinate(row.y)]
    ];
    if (view === 'bubble') row.tip.push([model.sizeLabel, coordinate(row.size)]);
  }
  model.legend = names.size < 2 ? [] : Array.from(names, label => ({
    label,
    color: color(label)
  }));
  // @include legendEvents
  return {
    ...legendEvents(model, [...names]),
    tooltip: rowTooltip(rows),
    render: Editor.wrapFn({
      args: [model],
      fn: function(options, model) {
        // @include rowView
        // @include legendFocus
        const focus = legendFocus(model);
        const {
          view,
          main
        } = model;
        const nums = values => values.filter(Number.isFinite);
        // Пустые наблюдения не влияют на границы оси.
        const high = values => nums(values).reduce((a, n) => Math.max(a, n), -Infinity);
        const low = values => nums(values).reduce((a, n) => Math.min(a, n), Infinity);
        const line = 'stroke="' + border + '" stroke-width="1"';
        const style = 'font-weight:600;font-variant-numeric:tabular-nums';
        let body = '';
        // Высоты сравнимы при общей ширине интервала. Входные интервалы не склеиваем.
        if (view === 'histogram') {
          const max = high(rows.map(row => row.value)) || 1;
          const columns = rows.map(row => {
            const cells =
              'display:flex;flex-direction:column;justify-content:flex-end;' +
              'min-width:56px;flex:1;text-align:center;gap:3px';
            const h = row.value == null ? 0 : Math.max(0, row.value / max) * Math.max(
              46, height - 88);
            const label = String(row.from) + '–' + String(row.to);
            const band = 'pointer-events:none;min-height:' + h + 'px;background:' +
              main + ';margin:0 1px';
            return `<div ${key(row)} style="${cells}"><strong style="pointer-events:none">` +
              (visible ? esc(row.mark) : '') + `</strong><div style="${band}"></div>` +
              `<div style="white-space:nowrap;color:${sub};pointer-events:none">` +
              `${esc(label)}</div></div>`;
          });
          const title = model.xLabel === 'X' ? '' : model.xLabel;
          body = `<div style="display:flex">${columns.join('')}</div>` +
            `<div style="text-align:center;margin-top:8px;color:${sub}">${esc(title)}</div>`;
        } else if (view === 'box_plot') {
          const from = low(rows.map(row => row.low)),
            to = high(rows.map(row => row.high));
          // Все группы используют общую шкалу и одинаковые поля.
          const axis = n => 6 + ((n - from) / (to - from || 1)) * 288;
          const caption = en ? 'Median' : 'Медиана';
          const grid =
            'display:grid;gap:8px;grid-template-columns:26% minmax(60px,1fr) auto;' +
            'align-items:center;margin:4px 0';
          body = `<div style="text-align:right;color:${sub}">${caption}</div>` +
            rows.map(row => {
              const [a, b, m, c, d] = [row.low, row.q1, row.median, row.q3, row.high].map(
                axis);
              const path = `M${a},18H${d}M${a},12V24M${d},12V24`;
              return `<div ${key(row)} style="${grid}">` +
                `<span style="pointer-events:none">${esc(row.label)}</span>` +
                '<svg style="width:100%;height:38px;pointer-events:none" viewBox="0 0 300 36" ' +
                `preserveAspectRatio="none"><path d="${path}" stroke="${main}" stroke-width="2"/>` +
                `<rect x="${b}" y="8" width="${Math.max(1,c-b)}" height="20" rx="2"` +
                ` fill="${main}"/>` +
                `<path d="M${m},8V28" stroke="${back}" stroke-width="2.5"/></svg>` +
                `<b style="min-width:55px;text-align:right;pointer-events:none">` +
                `${visible?esc(row.mark):''}</b></div>`;
            }).join('');
        } else {
          // Размер круга кодируется площадью. Поля вокруг крайних точек оставляют место радиусу.
          const x = rows.map(row => row.x),
            y = rows.map(row => row.y);
          const minX = low(x),
            maxX = high(x),
            minY = low(y),
            maxY = high(y);
          const biggest = high(rows.map(row => row.size));
          const h = Math.max(148, height - 56 - (model.legend.length ? 30 : 0));
          const w = width;
          // При единственном значении точку ставим посередине.
          const axis = (value, a, b) => a === b ? 0.5 : (value - a) / (b - a);
          const number = n => String(Number(n.toPrecision(5))).replace('.', en ? '.' : ',');
          const left = Math.max(48, Math.max(number(minY).length, number(maxY).length) * 7 +
            12);
          const right = w - 6,
            bottom = h - 28;
          const radius = Math.min(26, (bottom - 8) / 6, (right - left) / 6);
          // Крайние точки сдвигаем внутрь на радиус наибольшего круга.
          const px = v => left + radius + axis(v, minX, maxX) * (right - left - 2 * radius);
          const py = v => bottom - radius - axis(v, minY, maxY) * (bottom - 8 - 2 * radius);
          const tick = `font-size="${width >= 480 ? 13 : 12}" fill="${sub}"`;
          let ticks = '';
          for (const v of new Set([minX, maxX])) {
            const anchor = minX === maxX ? 'middle' : v === minX ? 'start' : 'end';
            ticks +=
              `<text ${tick} text-anchor="${anchor}" x="${px(v)}"` +
              ` y="${bottom+18}">${number(v)}</text>`;
          }
          for (const v of new Set([minY, maxY])) {
            ticks +=
              `<text ${tick} text-anchor="end" x="${left-5}" y="${py(v)+3}">${number(v)}</text>`;
          }
          // При выборе ряда сохраняем обе шкалы и базу площади пузырей.
          const points = rows.filter(row => focus < 0 ||
            row.series === model.legend[focus].label);
          const marks = points.sort((a, b) => (b.size || 0) - (a.size || 0)).map(row => {
            const r = view === 'bubble' ? Math.max(2, (radius - 1) * Math.sqrt(row
              .size / biggest)) : 5;
            return `<circle ${key(row)} cx="${px(row.x)}" cy="${py(row.y)}" r="${r}" ` +
              `stroke="${back}" fill="${row.tone}"/>`;
          });
          const area = view === 'bubble' ? (en ? 'Bubble area' : 'Площадь круга') +
            ' (' + esc(model.sizeLabel) + ')' : '';
          const caption = 'display:flex;justify-content:space-between;gap:4px 12px;' +
            'flex-wrap:wrap;align-items:baseline;font-size:13px';
          body =
            `<div style="${caption}"><span style="${style}">${esc(model.yLabel)}</span>` +
            `<span style="color:${sub}">${area}</span></div>` +
            `<svg width="${w}" height="${h}">` +
            `<path d="M${left},6V${bottom}H${right}" fill="none" ${line}/>` +
            ticks + marks.join('') + '</svg>' +
            `<div style="text-align:center;font-size:13px">${esc(model.xLabel)}</div>`;
        }
        return frame(body, focus, canSelect(model));
      }
    })
  };
};
