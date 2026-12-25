// До отрисовки готовим числа и текст. В изолированные функции передаем только данные.
function rowModel(data, config, layout, numericKeys) {
  const en = config.locale === 'en';
  const unit = ['count', 'from_field'].includes(config.labels.unit) ? '' : config.labels.unit;
  const digits = Number.isInteger(config.labels.precision) ? config.labels.precision : 0;
  const format = config.labels.value_scale || (unit === '%' ? 'percent' : 'decimal' + digits);
  const messages = dataMessages(en, data?.coverage);
  const source = data?.rows;
  if (!Array.isArray(source) && (!data?.state || data.state === 'ready')) {
    throw new Error('Expected an array of rows');
  }
  const status = messages[data?.state] || (!source?.length ? messages.no_data : '');
  const plan = config.color_plan || {};
  const identities = (source || []).flatMap(row => row.source != null ? [row.source, row.target] : [
    row.series ?? row.label
  ]);
  const color = seriesColors(plan, identities);
  const measure = plan.measures?.[layout.measure];
  const name = config.visible_title.text || (en ? 'Value' : 'Значение');
  const rows = [];
  const legend = [];
  const model = {
    en,
    status,
    unit,
    rows,
    legend,
    name,
    visible: config.labels.visible
  };

  // Измеренные нули остаются на графике. Пустые строки не преобразуем в ноль.
  function number(raw) {
    if (raw == null || String(raw).trim() === '') return null;
    if (!['number', 'string'].includes(typeof raw) || !Number.isFinite(Number(raw))) {
      throw new Error('Expected a numeric field');
    }
    return Number(raw);
  }
  const amount = value => displayNumber(value, config, format, unit);
  const label = value => compactAmount(value, config, format, unit, '',
    displayNumber(value, config, format));
  // В доле от итога оставляем десятые процента.
  const pct = value => Number.isFinite(value) ? displayNumber(value, config, 'percent', '', 1) :
    '–';
  const signals = plan.signals || {};
  // Знак описывает разницу с базой, цвет отдельно учитывает направление метрики.
  function delta(n, percent = false) {
    const sign = layout.direction === 'higher_is_better' ? 1 :
      layout.direction === 'lower_is_better' ? -1 : 0;
    const effect = n * sign;
    const role = effect > 0 ? 'positive' : effect < 0 ? 'negative' : 'neutral';
    const custom = signals[role];
    const pinned = /^#[a-f0-9]{6}$/i.test(custom);
    const mark = pinned ? custom : effect > 0 ? '__POSITIVE_MARK__' : effect < 0 ?
      '__NEGATIVE_MARK__' : '__NEUTRAL_MARK__';
    const ink = pinned ? custom : effect > 0 ?
      'var(--g-color-text-positive,#137854)' : effect < 0 ?
      'var(--g-color-text-danger,#B72C43)' : 'var(--g-color-text-primary,#19242C)';
    const points = !percent && (format === 'fraction' || format === 'percent');
    const text = percent ? displayChange(n, config, 'decimal1') + '%' : points ?
      displayChange(format === 'fraction' ? n * 100 : n, config, 'decimal1',
        en ? 'pp' : 'п. п.') : displayChange(n, config, format, unit);
    return {
      text: text.replace(/^-/, '−'),
      mark,
      ink: themeInk(ink),
      signal: effect !== 0
    };
  }
  for (const [i, raw] of(source || []).entries()) {
    const row = {
      id: i,
      source: raw.source,
      target: raw.target,
      series: raw.series,
      label: String(raw.label ?? ''),
      tip: []
    };
    for (const key of numericKeys) row[key] = number(raw[key]);
    row.title = row.label;
    row.tone = color(row.series ?? row.label);
    if (numericKeys.includes('value')) {
      row.mark = label(row.value);
      row.tip.push([name, amount(row.value)]);
    }
    rows.push(row);
  }
  return {
    model,
    amount,
    label,
    pct,
    color,
    delta,
    main: measure || '__ACTUAL_MARK__'
  };
}

// В подсказку попадает отдельная строка для каждой базы. HTML источника выводим как текст.
function rowTooltip(rows) {
  const tips = rows.map(row => ({
    title: row.title,
    lines: row.tip
  }));
  return {
    renderer: Editor.wrapFn({
      args: [tips],
      fn: function(event, tips) {
        const key = event.target?.getAttribute?.('data-id') || '';
        const match = key.match(/^datum-(\d+)$/);
        const tip = match && tips[Number(match[1])];
        if (!tip) return null;
        // Имена и значения из источника не считаем разметкой.
        const escape = value => String(value ?? '').replace(/&/g, '&amp;')
          .replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
        const label = 'color:' + '__SECONDARY_INK__';
        const line =
          'display:flex;gap:14px;justify-content:space-between;align-items:baseline';
        const style =
          'padding:10px 12px;font-size:12px;line-height:19px;overflow-wrap:anywhere;' +
          'max-width:min(330px,92vw);box-sizing:border-box;' +
          'color:var(--g-color-text-primary,#14212A);' +
          'background:var(--g-color-base-float,#fff)';
        const body = tip.lines.map(([caption, text, ink]) => {
          const value = 'color:' + (ink || 'inherit') + ';text-align:right';
          return `<div style="${line}"><span style="${label}">${escape(caption)}</span>` +
            `<strong style="${value}">${escape(text)}</strong></div>`;
        });
        return Editor.generateHtml(
          `<div style="${style}"><strong>${escape(tip.title)}</strong>` +
          body.join('') + '</div>');
      }
    })
  };
}
