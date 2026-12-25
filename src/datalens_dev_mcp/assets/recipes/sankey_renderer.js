// Для направленных потоков считаем уровни от источника к получателю.
module.exports = function sankey(data, config, layout) {
  // @include displayNumber
  // @include comparisonFormat
  // @include dataMessages
  // @include seriesColors
  // @include themeInk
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
  const nodes = new Map();
  // Входящие и исходящие потоки учитываем раздельно, чтобы не удваивать объем узла.
  function node(name) {
    if (!name) throw new Error('A flow needs named ends');
    if (!nodes.has(name)) nodes.set(name, {
      name,
      tone: color(name),
      level: 0,
      inflow: 0,
      outflow: 0,
      inputs: 0,
      edges: []
    });
    return nodes.get(name);
  }
  for (const row of rows) {
    if (!(row.value > 0)) throw new Error('Flow values must be positive');
    const a = node(row.source),
      b = node(row.target);
    a.outflow += row.value;
    b.inflow += row.value;
    a.edges.push(row.id);
    b.inputs++;
    row.tone = a.tone;
    row.title = a.name + (en ? ' to ' : ' в ') + b.name;
  }
  // Разрезы с циклом нельзя корректно разложить слева направо.
  const queue = Array.from(nodes.values()).filter(n => !n.inputs);
  const levels = [];
  for (const n of queue) {
    if (!levels[n.level]) levels[n.level] = [];
    levels[n.level].push(n);
    n.value = Math.max(n.inflow, n.outflow);
    n.mark = label(n.value);
    for (const id of n.edges) {
      const child = nodes.get(rows[id].target);
      child.level = Math.max(child.level, n.level + 1);
      if (--child.inputs === 0) queue.push(child);
    }
  }
  if (queue.length !== nodes.size) throw new Error('Sankey requires an acyclic flow');
  model.levels = levels;
  model.view = 'sankey';
  // @include legendEvents
  return {
    ...legendEvents(model, rows.map(row => [row.source, row.target]), 'flow'),
    tooltip: rowTooltip(rows),
    render: Editor.wrapFn({
      args: [model],
      fn: function(options, model) {
        // @include rowView
        // @include legendFocus
        const focus = legendFocus(model);
        const levels = model.levels;
        const gap = 44;
        // Сначала ужимаем подписи до двух строк. Только длинная цепочка требует прокрутки.
        const needed = levels.flat().reduce((w, n) => Math.max(w, String(n.name).length *
          7.5 + 8, visible ? n.mark.length * 7.5 + 8 : 0), 54);
        const minimum = Math.min(148, needed);
        const span = Math.min(148, Math.max(minimum, width / levels.length - 6));
        const widthUsed = Math.max(width, (minimum + 6) * levels.length - 6);
        const step = (widthUsed - span) / Math.max(1, levels.length - 1);
        const offset = (span - 14) / 2;
        const maxCount = Math.max(...levels.map(group => group.length));
        const h = Math.max(height - 8, maxCount * 78);
        const scale = Math.min(...levels.map(group => (h - gap * group.length) /
          group.reduce((sum, n) => sum + n.value, 0)));
        const positions = new Map();
        let bars = '',
          captions = '';
        for (const [level, nodes] of levels.entries()) {
          const x = level * step + offset;
          const used = nodes.reduce((sum, n) => sum + scale * n.value + gap, 0);
          let y = (h - used) / 2;
          for (const n of nodes) {
            const length = scale * n.value;
            const title = esc(n.name) + (visible ?
              ' <span style="white-space:nowrap">' + esc(n.mark) + '</span>' : '');
            const box =
              `position:absolute;left:${level*step}px;top:${y}px;width:${span}px;max-height:38px;` +
              'text-align:center;overflow:auto;font-weight:600;line-height:16px';
            captions +=
              `<div style="${box}"><span style="background:${back}">${title}</span></div>`;
            y += gap - 3;
            positions.set(n.name, {
              x,
              input: y,
              output: y
            });
            bars +=
              `<rect x="${x}" y="${y}" width="14" height="${Math.max(1,length)}"` +
              ` fill="${n.tone}"/>`;
            y += length + 3;
          }
        }
        const links = rows.map(row => {
          const from = positions.get(row.source),
            to = positions.get(row.target);
          const size = scale * row.value;
          const x1 = from.x + 14,
            x2 = to.x,
            mid = (x1 + x2) / 2;
          const y1 = from.output + size / 2,
            y2 = to.input + size / 2;
          from.output += size;
          to.input += size;
          const path = `M${x1},${y1} C${mid},${y1} ${mid},${y2} ${x2},${y2}`;
          const border = `<path d="${path}" fill="none" stroke="${back}" ` +
            `stroke-width="${size + 2}" pointer-events="none"/>`;
          // Подсвечиваем путь, сохраняя толщину остальных связей и положение узлов.
          const selected = focus === row.id;
          const shade = focus < 0 || selected ? row.tone : tint;
          const pointer = canSelect(model) ? 'style="cursor:pointer" ' : '';
          return border +
            `<path ${key(row)} ${pointer}d="${path}" fill="none" stroke="${shade}" ` +
            `stroke-width="${Math.max(1,size)}"/>`;
        });
        const style = `position:relative;width:${widthUsed}px;height:${h}px`;
        return frame(`<div style="${style}"><svg width="${widthUsed}" height="${h}">` +
          links.join('') + bars + '</svg>' + captions + '</div>');
      }
    })
  };
};
