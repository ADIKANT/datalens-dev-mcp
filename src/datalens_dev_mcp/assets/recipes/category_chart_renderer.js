// Каждая группа сохраняет исходные значения для подсказки и выгрузки.
module.exports = function categoryChart(data, config, layout) {
  // @include displayNumber
  // @include comparisonFormat
  // @include dataMessages
  // @include seriesColors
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
  const stacked = view === 'stacked_100';
  const grouped = stacked || view === 'grouped_bar';
  const categories = new Map();
  const names = new Set();
  const base = rows[0]?.value;
  const total = rows.reduce((sum, row) => sum + (row.value || 0), 0);
  let running = 0;
  let lo = 0,
    hi = 0;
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
      row.tip.push([en ? 'Target' : 'План', amount(target)], [en ? 'Vs target' : 'К плану', gap
        .text, gap.ink
      ]);
      row.gap = gap;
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
  model.groups = Array.from(categories, ([name, items]) => {
    const sum = items.reduce((s, item) => s + item.value, 0);
    if (stacked)
      for (const item of items) {
        item.percent = sum > 0 ? 100 * item.value / sum : 0;
        item.share = sum ? pct(item.percent) : '–';
        item.tip.push([en ? 'Share' : 'Доля', item.share]);
      }
    return {
      name,
      ids: items.map(item => item.id)
    };
  });
  model.legend = Array.from(names, label => ({
    label,
    color: color(label)
  }));
  if (rows.some(row => row.target != null)) {
    model.legend.push({
      label: en ? 'Target' : 'План',
      color: '#983777'
    });
  }
  model.lo = lo;
  model.hi = hi;
  model.total = label(total);
  return {
    tooltip: rowTooltip(rows),
    render: Editor.wrapFn({
      args: [model],
      fn: function(options, model) {
        // @include rowView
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
        const room = height - 12 - headers - legendHeight - (model.unit ? 22 : 0);
        const size = Math.max(26, Math.min(68, Math.floor(room / Math.max(count, 1))));
        const min = view === 'pareto' ? 253 : 230;
        let html = '';
        // Воронка показывает долю от исходной ступени. Номер читается даже при длинном названии.
        if (view === 'funnel') {
          html = rows.map((row, i) => {
            const portion = hi ? 100 * row.value / hi : 0;
            const line = space + 'grid-template-columns:36% 1fr 56px;min-height:' +
              size + 'px';
            const badge = 'background:' + main + ';color:white;border-radius:4px;' +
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
        } else if (view === 'stacked_100') {
          html = groups.map(group => {
            const pieces = group.ids.map(id => {
              const row = rows[id];
              const style =
                'height:30px;box-sizing:border-box;display:grid;place-items:center;' +
                'background:' + row.tone + ';width:' + row.percent +
                '%;overflow:hidden';
              const fits = (width - 14) * row.percent / 100 > row.share.length * 7 +
                14;
              const badge = 'font-weight:600;background:' + back +
                ';padding:1px 4px;border-radius:3px';
              return `<div ${key(row)} style="${style}">` +
                (fits && visible ?
                  `<span style="${badge};pointer-events:none">${esc(row.share)}</span>` :
                  '') +
                '</div>';
            });
            const style = 'display:flex;border-radius:4px;overflow:hidden;background:' +
              tint;
            return '<div style="padding:6px 0"><div style="margin-bottom:4px">' + esc(
                group.name) +
              `</div><div style="${style}">${pieces.join('')}</div></div>`;
          }).join('');
        } else {
          // Полоса и маркер плана используют одну шкалу. Число вынесено за область пересечения.
          function bar(row, caption, extra = false) {
            const start = pos(Math.min(row.start, row.end));
            const length = Math.abs(pos(row.start) - pos(row.end));
            const tone = view === 'grouped_bar' ? row.tone :
              view === 'waterfall' && row.value < 0 ? '#BB4058' : main;
            const fill = 'position:absolute;inset-block:0;border-radius:3px;background:' +
              tone +
              ';width:' + length + '%;left:' + start + '%';
            const title = 'pointer-events:none;padding:5px 0';
            const rule =
              'position:absolute;top:-3px;height:26px;border-left:3px solid #983777;' +
              'left:calc(' + pos(row.target) + '% - 1px)';
            const reference = row.target != null ? `<span style="${rule}"></span>` : '';
            const portion = row.share ?
              `<span style="${metric};pointer-events:none">${esc(row.share)}</span>` : '';
            const signed = row.gap && visible ?
              `<div style="font-size:11px;color:${row.gap.ink}">${esc(row.gap.text)}</div>` :
              '';
            const style = space + 'grid-template-columns:27% minmax(55px,1fr) auto' +
              (portion ? ' 54px' : '') + ';min-height:' + size + 'px';
            return `<div ${extra?'':key(row)} style="${style}">` +
              `<span style="${title}">${esc(caption)}</span>` +
              `<div style="${track};pointer-events:none"><div style="${fill}"></div>` +
              `${reference}</div>` +
              `<div style="${metric};min-width:48px;pointer-events:none">` +
              `${visible?esc(row.mark):''}` +
              signed + '</div>' + portion + '</div>';
          }
          html = groups.map(group => {
            const grouped = view === 'grouped_bar';
            const title = grouped ? '<b>' + esc(group.name) + '</b>' : '';
            return title + group.ids.map(id => bar(rows[id], grouped ? rows[id].series :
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
        const caption = view === 'pareto' ? (en ? 'Cumulative share' : 'Накопленная доля') :
          view === 'funnel' ? (en ? 'Share of first stage' : 'От первой ступени') : '';
        const units = [view === 'stacked_100' ? '' : model.unit, caption].filter(Boolean)
          .join(', ');
        const heading = units ? '<div style="color:' + sub + ';text-align:right">' + esc(
          units) + '</div>' : '';
        return frame(heading + '<div style="min-width:' + min + 'px">' + html + '</div>');
      }
    })
  };
};
