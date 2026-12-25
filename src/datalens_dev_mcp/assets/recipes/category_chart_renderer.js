// Каждая группа сохраняет исходные значения для подсказки и выгрузки.
module.exports = function categoryChart(data, config, layout) {
  // @include displayNumber
  // @include compactLabels
  // @include comparisonFormat
  // @include dataMessages
  // @include seriesColors
  // @include themeInk
  // @include rowModel
  const helpers = rowModel(data, config, layout, ["value", "previous", "target"]);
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
  const vertical = view === 'normalized_column';
  const stacked = vertical || view === 'stacked_100';
  if (!stacked && config.labels.visible) {
    const {
      unit,
      precision,
      value_scale: scale
    } = config.labels;
    const format = scale || (unit === '%' ? 'percent' : 'decimal' + (precision ?? 0));
    const refined = distinctAmounts(rows.map(row => row.value), config, format, unit, '');
    for (const row of rows) {
      if (refined.has(row.value)) row.mark = refined.get(row.value);
    }
  }
  const grouped = stacked || view === 'grouped_bar';
  const categories = new Map();
  const names = new Set();
  const base = rows[0]?.value;
  const total = rows.reduce((sum, row) => sum + (row.value || 0), 0);
  let running = 0;
  let lo = 0,
    hi = 0;
  // Отбор меняет состав групп. Ранжируем весь видимый набор до построения подписей.
  if (layout.category_order && layout.category_order !== 'source') {
    const totals = new Map();
    if (layout.category_order === 'value_desc') {
      for (const row of rows) {
        if (row.value != null) totals.set(row.label, (totals.get(row.label) || 0) + row.value);
      }
    }
    const compare = (a, b) => String(a).localeCompare(String(b));
    rows.sort((a, b) => {
      const left = totals.get(a.label) ?? -Infinity;
      const right = totals.get(b.label) ?? -Infinity;
      return (left === right ? 0 : right - left) || compare(a.label, b.label) || compare(a
        .series, b.series);
    });
  }
  if (view === 'pareto') rows.sort((a, b) => b.value - a.value);
  if (['pareto', 'funnel', 'waterfall'].includes(view) && rows.some(row => row.value == null)) {
    model.status = dataMessages(en).incomplete;
  }
  for (const [i, row] of rows.entries()) {
    row.id = i;
    const {
      value,
      previous,
      target
    } = row;
    if (!row.label) throw new Error('Missing category name');
    if ((stacked || view === 'funnel' || view === 'pareto') && value < 0) {
      throw new Error('Share data must be nonnegative');
    }
    if (!categories.has(row.label)) categories.set(row.label, []);
    const items = categories.get(row.label);
    if (items.some(item => !grouped || item.series === row.series)) {
      throw new Error('Expected one value per category and series');
    }
    items.push(row);
    if (grouped) {
      if (!row.series) throw new Error('Missing series name');
      names.add(row.series);
      row.title = row.label + ', ' + row.series;
    }
    if (value != null && target != null) {
      const gap = delta(value - target);
      let goal = amount(target);
      if (config.labels.value_scale) {
        const [now, plan] = comparisonValues(value, target, config, config.labels.value_scale);
        row.mark = now;
        row.tip[0][1] = now;
        goal = plan;
      }
      row.tip.push([en ? 'Target' : 'План', goal], [en ? 'Vs target' : 'К плану',
        gap.text, gap.ink
      ]);
      row.gap = gap;
      if (gap.signal && !config.color_plan?.measures?.[layout.measure]) row.outcome = gap.mark;
    }
    if (value != null && previous != null) {
      row.tip.push([config.comparison.label || (en ? 'Previous' : 'Предыдущий период'), amount(
        previous)]);
      const change = previous === 0 ? {
          text: en ? 'Zero base' : 'Нулевая база'
        } :
        delta((value - previous) * 100 / Math.abs(previous), true);
      row.tip.push([en ? 'Change' : 'Изменение', change.text, change.ink]);
    }
    row.start = view === 'waterfall' ? running : 0;
    row.end = row.start + (value || 0);
    running += value || 0;
    if (view === 'waterfall') {
      row.mark = (value > 0 ? '+' : '') + row.mark;
      row.tip.push([en ? 'Running total' : 'Накопленный итог', amount(running)]);
    }
    if (view === 'funnel' || view === 'pareto') {
      const share = view === 'funnel' ? (base ? value / base : null) : (total ? running / total :
        null);
      row.share = share == null ? '–' : pct(share * 100);
      const title = view === 'funnel' ? (en ? 'Share of first stage' : 'От первой ступени') :
        (en ? 'Cumulative share' : 'Накопленная доля');
      row.tip.push([title, row.share]);
    }
    lo = Math.min(lo, row.start, row.end, target || 0);
    hi = Math.max(hi, row.start, row.end, target || 0);
  }
  if (stacked && rows.some(row => row.value == null)) model.status = dataMessages(en).incomplete;
  const seriesOrder = new Map(Array.from(names, (name, i) => [name, i]));
  model.groups = Array.from(categories, ([name, items]) => {
    // Пропуск серии не означает нулевое количество. Сохраняем порядок периодов и слоев.
    if (vertical) {
      if (items.length !== names.size && !model.status) model.status = dataMessages(en)
        .incomplete;
      items.sort((a, b) => seriesOrder.get(a.series) - seriesOrder.get(b.series));
    }
    const sum = items.reduce((s, item) => s + item.value, 0);
    if (stacked && !Number.isFinite(sum)) model.status = dataMessages(en).incomplete;
    if (stacked)
      for (const item of items) {
        item.percent = sum > 0 ? 100 * item.value / sum : 0;
        item.share = sum ? pct(item.percent) : '–';
        item.tip.push([en ? 'Share' : 'Доля', item.share],
          [en ? 'Group total' : 'Итого в группе', amount(sum)]);
      }
    return {
      name,
      ids: items.map(item => item.id)
    };
  });
  const keys = Array.from(names);
  if (layout.category_order && layout.category_order !== 'source') {
    keys.sort((a, b) => String(a).localeCompare(String(b)));
  }
  model.legend = keys.map(label => ({
    label,
    color: color(label)
  }));
  if (rows.some(row => row.target != null)) {
    const common = rows.every(row => row.target === rows[0].target);
    model.legend.push({
      label: (en ? 'Target' : 'План') + (common ? ' ' + amount(rows[0].target) : ''),
      color: '__TARGET_MARK__',
      marker: true
    });
  }
  model.lo = lo;
  model.hi = hi;
  model.total = label(total);
  // @include legendEvents
  return {
    ...legendEvents(model, keys),
    tooltip: rowTooltip(rows),
    render: Editor.wrapFn({
      args: [model],
      fn: function(options, model) {
        // @include rowView
        // @include labelInk
        // @include legendFocus
        const focus = legendFocus(model);
        // Выбираем готовые доли и сохраняем исходный итог каждой группы.
        const selected = group => focus < 0 ? group.ids :
          group.ids.filter(id => rows[id].series === model.legend[focus].label);
        const {
          view,
          groups,
          main,
          lo,
          hi
        } = model;
        // Начало шкалы учитывает отрицательные значения.
        const pos = value => (value - lo) * 100 / (hi - lo || 1);
        const metric = 'text-align:right;font-weight:650;white-space:nowrap';
        const space = 'display:grid;align-items:center;column-gap:10px;';
        const track = 'position:relative;height:20px;border-radius:3px;background:' + tint;
        const legendHeight = model.showLegend && model.legend.length ? 28 : 0;
        const headers = view === 'grouped_bar' ? groups.length * 18 : 0;
        const count = rows.length + (view === 'waterfall' ? 1 : 0);
        // Проценты уже видны у каждой подписи. Остальные единицы указываем один раз.
        const vertical = view === 'normalized_column';
        const marked = vertical || view === 'stacked_100' || model.unit === '%' && visible;
        const unit = marked ? '' : model.unit;
        const caption = view === 'pareto' ? (en ? 'Cumulative share' : 'Накопленная доля') :
          view === 'funnel' ? (en ? 'Share of first stage' : 'От первой ступени') : '';
        const units = [unit, caption].filter(Boolean).join(', ');
        const room = height - 12 - headers - legendHeight - (units ? 22 : 0);
        const size = Math.max(26, Math.min(68, Math.floor(room / Math.max(count, 1))));
        const min = view === 'pareto' ? 253 : 230;
        let html = '';
        // Воронка показывает долю от исходной ступени. Номер читается даже при длинном названии.
        if (view === 'funnel') {
          html = rows.map((row, i) => {
            const portion = hi ? 100 * row.value / hi : 0;
            const line = space + 'grid-template-columns:36% 1fr 56px;min-height:' +
              size + 'px';
            const badge = 'background:' + main + ';color:' + labelInk(main) +
              ';border-radius:4px;' +
              'text-align:center;padding:3px;min-width:15px;font-weight:600';
            const title =
              'display:flex;gap:7px;align-items:center;padding:5px;border-radius:5px;' +
              'background:' + tint + ';pointer-events:none';
            const band = 'margin:auto;border-radius:4px;background:' + main +
              ';width:' +
              portion + '%;height:' + Math.max(23, size - 10) + 'px';
            const center =
              'position:absolute;inset:0;display:grid;place-items:center;font-weight:700';
            const plate = 'border-radius:4px;padding:2px 5px;background:' + back +
              ';color:' + ink;
            return `<div ${key(row)} style="${line}"><div style="${title}">` +
              `<b style="${badge}">${i+1}</b><span>${esc(row.label)}</span></div>` +
              `<div style="position:relative;pointer-events:none"><div style="${band}"></div>` +
              `<div style="${center}">` +
              `<span style="${plate}">${visible?esc(row.mark):''}</span></div>` +
              `</div><b style="${metric};pointer-events:none">${esc(row.share)}</b></div>`;
          }).join('');
        } else if (vertical || view === 'stacked_100') {
          const pitch = width / Math.max(1, groups.length);
          const gap = Math.min(8, pitch * .12);
          const slot = pitch - gap * 2;
          const axis = vertical ? 'height:' : 'width:';
          const track = 'display:flex;border-radius:4px;overflow:hidden;background:' + tint;
          const direction = vertical ? ';flex-direction:column-reverse' : ';height:30px';
          const band = vertical ? ';margin:0 ' + gap + 'px' : '';
          const cols = groups.map((group, index) => {
            const ids = selected(group);
            const picked = focus < 0 ? null : rows[ids[0]];
            const pieces = ids.map(id => {
              const row = rows[id];
              const inset = vertical ? '0 -1px ' : '1px 0 ';
              const style =
                'min-height:0;min-width:0;box-sizing:border-box;display:grid;place-items:center;' +
                'box-shadow:inset ' + inset + back + ';background:' + row.tone +
                ';' +
                axis + row.percent + '%;overflow:hidden';
              const room = row.share.length * 7 + 14;
              const fits = vertical ? slot >= room && row.percent * (height -
                legendHeight -
                32) / 100 >= 24 : (width - 14) * row.percent / 100 > room;
              const badge = 'font-weight:600;background:' + back +
                ';padding:1px 4px;border-radius:3px;white-space:nowrap';
              return `<div ${key(row)} style="${style}">` +
                (fits && visible && focus < 0 ?
                  `<span style="${badge};pointer-events:none">${esc(row.share)}</span>` :
                  '') +
                '</div>';
            }).join('');
            const hit = picked ? ' ' + key(picked) : '';
            const share = picked?.share || '—';
            if (!vertical) {
              const detail = focus >= 0 && visible ? ' (' + esc(share) + ')' : '';
              return '<div style="padding:6px 0"><div' + hit +
                ' style="margin-bottom:4px">' +
                esc(group.name) + detail +
                `</div><div style="${track}${direction}">${pieces}</div></div>`;
            }
            // В выбранном ряду длина столбца по-прежнему выражает долю во всей группе.
            const cell = 'grid-column:' + (index + 1) +
              ';min-width:0;text-align:center;';
            const top = cell + 'grid-row:1;font-weight:600;white-space:nowrap';
            const detail = focus >= 0 && visible && pitch >= share.length * 7 + 4 ?
              `<div${hit} style="${top}">${esc(share)}</div>` : '';
            const empty = focus < 0 && ids.every(id => rows[id].value === 0);
            const base = empty ? '<div ' + key(rows[ids[0]]) + '>—</div>' : pieces;
            const col = cell + 'grid-row:2;' + track + direction + band;
            const name = cell +
              'grid-row:3;white-space:nowrap;text-overflow:ellipsis;' +
              'overflow:hidden;margin:3px 2px 0';
            return detail + `<div style="${col}">${base}</div>` +
              `<div style="${name}" title="${esc(group.name)}">${esc(group.name)}</div>`;
          }).join('');
          if (vertical) {
            const grid =
              'display:grid;flex:1;grid-template-rows:auto minmax(80px,1fr) auto;' +
              'grid-template-columns:repeat(' + groups.length + ',minmax(0,1fr))';
            return frame(`<div style="${grid}">${cols}</div>`, focus, canSelect(model));
          }
          html = cols;
        } else {
          // @include barColumns
          const pareto = view === 'pareto';
          const captions = rows.map(row => view === 'grouped_bar' ? row.series : row.label);
          const values = rows.flatMap(row => [row.mark, row.gap?.text || '']);
          if (view === 'waterfall') {
            values.push(model.total);
            captions.push(en ? 'Total' : 'Итого');
          }
          const columns = barColumns(captions, pareto ? rows.map(row => row.share) :
            values);
          // Полоса и маркер плана используют одну шкалу. Долю всегда сравниваем справа.
          function bar(row, caption, extra = false) {
            const start = pos(Math.min(row.start, row.end));
            const length = Math.abs(pos(row.start) - pos(row.end));
            const tone = view === 'grouped_bar' ? row.tone : row.outcome || main;
            const fill = 'position:absolute;inset-block:0;border-radius:3px;background:' +
              tone +
              ';width:' + length + '%;left:' + start + '%';
            const title = 'pointer-events:none;padding:5px 0';
            const rule =
              'position:absolute;top:-3px;height:26px;border-left:3px solid __TARGET_MARK__;' +
              'box-shadow:0 0 0 1px ' + back + ';left:calc(' + pos(row.target) + '% - 1px)';
            const reference = row.target != null ? `<span style="${rule}"></span>` : '';
            const signed = row.gap && visible ?
              `<div style="font-size:11px;color:${row.gap.ink}">${esc(row.gap.text)}</div>` :
              '';
            const style = space + 'grid-template-columns:' + columns.grid +
              ';min-height:' + Math.max(row.gap ? 36 : 26, size) + 'px';
            const fits = columns.track * length / 100 >= row.mark.length * 8 + 18;
            const align = 'display:flex;align-items:center;justify-content:flex-end;';
            const inside = align + 'position:absolute;inset-block:0;left:0;right:' +
              (fits ? 100 - length : 0) + '%;padding:0 4px';
            const plate = 'background:' + back + ';padding:0 3px;border-radius:3px';
            const tag = pareto && visible ?
              `<span style="${inside}"><b style="${plate}">${esc(row.mark)}</b></span>` :
              '';
            const end = pareto ? row.share : row.mark;
            return `<div ${extra?'':key(row)} style="${style}">` +
              `<span style="${title}">${esc(caption)}</span>` +
              `<div style="${track};pointer-events:none"><div style="${fill}"></div>` +
              `${reference}${tag}</div>` +
              `<div style="${metric};min-width:48px;pointer-events:none">` +
              `${visible?esc(end):''}` + signed + '</div></div>';
          }
          html = groups.map(group => {
            const grouped = view === 'grouped_bar';
            const title = grouped ? '<b>' + esc(group.name) + '</b>' : '';
            const ids = selected(group);
            if (!ids.length) return title + '<div>—</div>';
            return title + ids.map(id => bar(rows[id], grouped ? rows[id].series :
              group.name)).join('');
          }).join('');
          if (view === 'waterfall') {
            const end = rows[rows.length - 1].end;
            html += bar({
              start: 0,
              end,
              mark: model.total
            }, en ? 'Total' : 'Итого', true);
          }
        }
        const heading = units ? '<div style="color:' + sub + ';text-align:right">' + esc(
          units) + '</div>' : '';
        return frame(heading + '<div style="min-width:' + min + 'px">' + html + '</div>',
          focus, canSelect(model));
      }
    })
  };
};
