// Карточка показывает один показатель. Статические и динамические значения оформляем одинаково.
module.exports = function renderKpi(data, config) {
  // @include displayNumber
  // @include comparisonFormat

  // Цвет и знак изменения рассчитываем один раз для карточки и всплывающей подсказки.
  const numeric = Number.isFinite;
  const en = config.locale === 'en';
  const semantic = config.kpi || {};
  const scale = semantic.value_scale === 'fraction' ? 100 : 1;
  const labels = config.labels || {};
  const percent = Boolean(semantic.value_scale) || labels.unit === '%';
  const unit = percent || ['from_field', 'count'].includes(labels.unit) ?
    '' : String(labels.unit || '');
  const places = Number.isInteger(labels.precision) ? Math.max(0, Math.min(10, labels
    .precision)) : 0;
  const format = percent ? (semantic.value_scale || 'percent') : 'decimal' + places;

  // Относительное изменение считаем по модулю базы. Изменение доли задаем в процентных пунктах.
  const enabled = config.comparison?.enabled !== false;
  const previous = enabled && data ? data.previous : null;
  const current = data?.value;
  const valid = enabled && numeric(current) && numeric(previous);
  const kind = semantic.delta_kind || 'relative';
  const difference = valid ? current - previous : null;
  const delta = !valid ? null : kind !== 'relative' ? difference * scale :
    previous === 0 ? null : difference * 100 / Math.abs(previous);
  const direction = {
    higher_is_better: 1,
    lower_is_better: -1
  } [semantic.direction] || 0;
  const deltaFormat = kind === 'relative' ? 'percent' :
    kind === 'percentage_points' ? 'decimal0' : percent ? 'percent' : format;
  const deltaUnit = kind === 'percentage_points' ? (en ? 'pp' : 'п. п.') :
    kind === 'absolute' ? unit : '';
  const deltaText = numeric(delta) ? displayChange(delta, config, deltaFormat, deltaUnit) :
    en ? 'n/a' : '—';
  const noBase = en ? 'Undefined: previous = 0' :
    'Относительное изменение при нулевой базе не определено';
  const missing = en ? 'Missing comparison' : 'Нет базы сравнения';

  // Подсказка сохраняет точность меры. Для близких сумм не прячем различие.
  const [value, baseline] = comparisonValues(current, previous, config, format);
  const close = valid && difference !== 0 && Math.abs(difference) < 1;
  const main = close ? value : compactAmount(current, config, format, unit, '', value);
  const prior = close ? baseline : compactAmount(previous, config, format, unit, '', baseline);
  // У одиночного показателя округление на карточке не должно скрывать сотые в подсказке.
  const precise = percent && !enabled && numeric(current) && labels.percent_precision === 1 &&
    Math.round(current * scale * 100) !== 10 * Math.round(current * scale * 10);

  // Цвет изменения совпадает у карточки и подсказки и учитывает направление метрики.
  const assessment = numeric(delta) ? Math.sign(delta) * direction : 0;
  const role = assessment > 0 ? 'positive' : assessment < 0 ? 'negative' : 'neutral';
  const color = config.color_plan?.signals?.[role];
  const signal = /^#[0-9a-f]{6}$/i.test(color || '') ? color : null;
  // Смешиваем цвет изменения с цветом текста темы, чтобы сохранить контраст на темном фоне.
  // @include themeInk
  const changeInk = themeInk(signal || (assessment > 0 ?
    'var(--g-color-text-positive,#0B8043)' : assessment < 0 ?
    'var(--g-color-text-danger,#B3261E)' : 'var(--g-color-text-primary,#111827)'));

  // На точках других дат сохраняем обычную точность показателя.
  function pointLabel(point) {
    if (!numeric(point)) return '—';
    if (point === current) return value;
    if (point === previous) return baseline;
    return displayNumber(point, config, format);
  }
  // Показываем исходную шкалу только в явно включенном режиме диагностики.
  function diagnostic(value) {
    const suffix = scale === 100 ? (en ? ' (fraction)' : ' (доля)') :
      percent ? '%' : unit ? ' ' + unit : '';
    return numeric(value) ? String(value) + suffix : '—';
  }
  const model = {
    value: main,
    previous: prior,
    tooltipValue: precise ? displayNumber(current, config, format, '', 2) : value,
    tooltipPrevious: baseline,
    signal,
    changeInk,
    unit,
    comparisonEnabled: enabled,
    deltaText,
    assessment,
    reason: !valid ? missing : !numeric(delta) ? noBase : '',
    rawValue: config.tooltip.raw_values ? diagnostic(current) : null,
    rawPrevious: config.tooltip.raw_values ? diagnostic(previous) : null,
    points: (data?.points || []).map(point => pointLabel(point?.value ?? point)),
    label: data?.previous_period || config.comparison?.label ||
      (config.comparison?.method === 'previous_period' ?
        (en ? 'Previous period' : 'Предыдущий период') : (en ? 'Baseline' : 'База сравнения'))
  };

  return {
    render: Editor.wrapFn({
      args: [data, config, model],
      fn: function(options, prepared, presentation, model) {
        // Экранируем текст из источника до вставки в разметку.
        const escape = value => String(value ?? '')
          .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
          .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
        const en = presentation.locale === 'en';
        const state = prepared?.state || (Number.isFinite(prepared?.value) ? 'ready' :
          'no_data');
        // @include dataMessages
        const messages = dataMessages(en, prepared?.coverage);
        if (messages[state]) {
          return Editor.generateHtml('<div role="status">' + messages[state] + '</div>');
        }
        const text = 'var(--g-color-text-primary,#111827)';
        const muted = '__SECONDARY_INK__';
        const accent = /^#[0-9a-f]{6}$/i.test(presentation.kpi.accent || '') ?
          presentation.kpi.accent : '__ACTUAL_MARK__';
        const width = Number(options.width) > 0 ? Number(options.width) : 320;
        const height = Number(options.height) > 0 ? Number(options.height) : 200;
        const compact = width < 520 || height < 210;
        const dense = width < 360 || height < 170;
        const custom = Number(presentation.geometry.spacing);
        const narrow = width < 240;
        const manual = Number.isFinite(custom) && custom !== 8;
        // Высота доступна под заголовком виджета. Учитываем отступы проекта до выбора шрифта.
        const calendar = Boolean(prepared.calendar && prepared.current_period);
        const calendarPadding = manual ? Math.max(0, custom) : 5;
        const roomForContent = height - 2 * calendarPadding;
        const short = roomForContent < 160 && (calendar || (!model.comparisonEnabled &&
            presentation.kpi.sparkline === false && height < 116) ||
          (model.comparisonEnabled && presentation.kpi.sparkline !== false && prepared
            .points?.length > 0));
        const tight = short && roomForContent < 115;
        const stacked = tight && roomForContent < 102 && model.comparisonEnabled &&
          presentation.kpi.sparkline !== false;
        const gap = stacked ? 0 : tight ? 1 : short ? 2 : narrow ? 3 : dense ? 5 : 7;
        const px = manual ? Math.max(0, custom) : narrow ? 8 : dense ? 12 : 14;
        const py = manual ? calendarPadding : tight ? 3 : short ? calendarPadding :
          narrow ? 7 : dense ? 10 : 12;
        const innerWidth = Math.max(1, width - px * 2);

        // Резервируем место справа для изменения. Перенос нужен только для длинных сумм.
        const deltaSize = stacked ? 11 : tight ? 12 : narrow || short ? 13 :
          dense ? 16 : compact ? 20 : 24;
        const badgePadding = short ? gap : 4;
        const badge = model.comparisonEnabled ?
          model.deltaText.length * deltaSize * 0.62 + (narrow ? 20 : 30) : 0;
        // Пробелы между разрядами и десятичные разделители уже цифр.
        const separators = (model.value.match(/[\s.,]/g) || []).length;
        const characters = model.value.length - separators * 0.4 +
          (model.unit ? model.unit.length * 0.78 + 0.45 : 0);
        const minimum = narrow && model.unit ? 16 : 18;
        const wrap = model.comparisonEnabled && badge + characters * minimum * 0.59 >
          innerWidth;
        const ideal = tight ? (wrap ? 18 : 24) : short && wrap ? 20 :
          dense ? 32 : compact ? 40 : 48;
        const available = wrap ? innerWidth : innerWidth - badge;
        // Общая граница выравнивает числа в ряду. Узкий виджет сохраняет адаптивное сжатие.
        const limit = Math.min(ideal, presentation.kpi.max_value_size_px ?? ideal);
        const valueSize = Math.max(minimum, Math.min(limit, Math.floor(available / (
          characters * 0.59))));
        const previousSize = Math.min(valueSize, tight ? (wrap ? 14 : 16) :
          short && wrap ? 16 : narrow ? 17 : dense ? 20 : compact ? 24 : 28);
        const labelSize = dense ? 11 : 12;
        const titleSize = narrow && tight ? 13 : tight ? 15 : dense ? 18 : 20;
        const title = presentation.visible_title || {};
        const hint = presentation.hint || {};
        const showTitle = title.visible && title.owner === 'body';
        const showHint = hint.enabled && hint.owner === 'body' && hint.text;
        const standalone = showTitle && !model.comparisonEnabled &&
          presentation.kpi.sparkline === false && !calendar;
        const centered = standalone ? 'justify-content:center;text-align:center;' : '';
        let html = '';
        if (showTitle || showHint) {
          const style =
            `font-size:${titleSize}px;color:${muted};font-weight:700;overflow-wrap:anywhere`;
          html += '<div style="display:flex;align-items:center;gap:8px;' + centered + '">' +
            (showTitle ? `<div style="${style}">${escape(title.text)}</div>` : '') +
            (showHint ? '<span data-id="kpi-hint" style="cursor:help">?</span>' : '') +
            '</div>';
        }

        if (calendar) {
          html += '<div style="font-size:11px;color:' + muted + '">' +
            escape(prepared.current_period) + '</div>';
        }

        // Пропуск не получает единицу измерения. Процент уже включен в текст значения.
        function unitFor(value) {
          return model.unit && Number.isFinite(value) ? ' <small>' + escape(model.unit) +
            '</small>' : '';
        }
        const row = 'display:flex;align-items:flex-start;' +
          (centered || 'justify-content:space-between;') +
          `flex-wrap:wrap;gap:${badgePadding}px ${narrow ? 6 : 10}px;min-width:0`;
        const main =
          `font-size:${valueSize}px;line-height:${valueSize + 2}px;font-weight:700;` +
          'letter-spacing:-0.03em;cursor:help;' +
          (model.value.endsWith('%') ? 'white-space:nowrap' : 'overflow-wrap:anywhere');
        html += `<div style="${row}"><div data-id="kpi-value" style="${main}">` +
          escape(model.value) + unitFor(prepared.value) + '</div>';
        if (model.comparisonEnabled) {
          const positive = model.assessment > 0;
          const negative = model.assessment < 0;
          const signal = model.signal;
          const tone = positive ? 'positive-light' : negative ? 'danger-light' : 'generic';
          const bg = signal ? 'color-mix(in srgb, ' + signal + ' 13%, transparent)' :
            `var(--g-color-base-${tone},color-mix(in srgb, currentColor 7%, transparent))`;
          const style =
            `font-size:${deltaSize}px;background:${bg};color:${model.changeInk};font-weight:700;` +
            `padding:${badgePadding}px ${narrow ? 5 : 8}px;border-radius:6px;` +
            'overflow-wrap:anywhere';
          const label = escape(model.reason || model.deltaText);
          html += `<div data-id="kpi-delta" aria-label="${label}" style="${style}">` +
            escape(model.deltaText) + '</div>';
        }
        html += '</div>';
        if (model.comparisonEnabled) {
          const caption =
            `font-size:${labelSize}px;color:${muted};text-transform:uppercase;` +
            'letter-spacing:0.04em;font-weight:700';
          const secondary = `color:${muted};font-size:${previousSize}px;font-weight:600;` +
            'overflow-wrap:anywhere';
          html += `<div style="${caption}">${escape(model.label)}</div>` +
            `<div data-id="kpi-previous" style="${secondary}">` +
            escape(model.previous) + unitFor(prepared.previous) + '</div>';
        }

        // Отдельный итог не зависит от полноты ряда по датам.
        if (state === 'trend_incomplete' && presentation.kpi.sparkline !== false) {
          const notice = en ? 'Trend hidden. Narrow the filters.' :
            'Динамика скрыта. Сузьте отбор.';
          html +=
            `<div role="status" style="font-size:12px;color:${muted}">${notice}</div>`;
        }
        // Отделяем пропуски, чтобы линия не проходила через неизвестные даты.
        const points = state !== 'trend_incomplete' && presentation.kpi.sparkline !==
          false && Array.isArray(prepared.points) ? prepared.points : [];
        const values = points.map(point => point?.value ?? point);
        const prior = points.map(point => point?.previous);
        const previousVisible = model.comparisonEnabled && prior.some(Number.isFinite);
        const finite = (previousVisible ? values.concat(prior) : values).filter(Number
          .isFinite);
        if (finite.length) {
          const header = (showTitle || showHint ? titleSize + gap : 0) +
            (calendar ? 15 + gap : 0);
          const comparison = model.comparisonEnabled ? previousSize + labelSize + gap * 2 :
            0;
          const extra = wrap ? deltaSize + 12 : 0;
          const room = height - 2 * py - header - comparison - extra - valueSize - gap * 2;
          const sh = Math.max(18, Math.min(96, room));
          const sw = Math.max(10, innerWidth);
          const low = Math.min(0, ...finite);
          const high = Math.max(0, ...finite);
          const span = high - low || 1;
          const zero = sh - 3 + low * (sh - 6) / span;
          const times = points.map(point => point?.timestamp);
          const duration = times[times.length - 1] - times[0];
          const temporal = prepared.time_mode === 'temporal' && times.every(Number
              .isFinite) &&
            duration > 0;

          // Одна точка располагается в центре. Нерегулярные интервалы сохраняют длину.
          function pathSegments(samples) {
            const segments = [];
            let segment = [];
            samples.forEach((value, i) => {
              if (!Number.isFinite(value)) {
                if (segment.length) segments.push(segment);
                segment = [];
                return;
              }
              const fraction = samples.length === 1 ? 0.5 : temporal ?
                (times[i] - times[0]) / duration : i / (samples.length - 1);
              const x = 3 + fraction * (sw - 6);
              const y = zero - value * (sh - 6) / span;
              segment.push({
                x: x.toFixed(2),
                y: y.toFixed(2),
                i
              });
            });
            if (segment.length) segments.push(segment);
            return segments;
          }

          // Приглушенный предыдущий ряд использует ту же шкалу, без повторной заливки.
          function drawSegment(segment, previous) {
            const coords = segment.map(point => point.x + ',' + point.y).join(' ');
            const first = segment[0];
            const last = segment[segment.length - 1];
            const shade = `${first.x},${zero} ${coords} ${last.x},${zero}`;
            const stroke = previous ? 'stroke-dasharray="4 3"' : '';
            const line = `<polyline fill="none" stroke="${accent}" stroke-width="2.2" ` +
              `stroke-linecap="round" stroke-linejoin="round" ` +
              `${stroke} points="${coords}" />`;
            const area = previous || segment.length === 1 ? '' :
              `<polyline data-id="sparkline-area" fill="${accent}" fill-opacity=".08" ` +
              `stroke="none" points="${shade}" />`;
            const markers = segment.map(point => {
              const only = segment.length === 1;
              if (previous && !only) return '';
              const id = previous ? '' : `data-id="sparkline-point-${point.i}"`;
              const opacity = only ? 1 : 0.001;
              return `<circle ${id} cx="${point.x}" cy="${point.y}" r="${only ? 2.5 : 5}" ` +
                `fill="${accent}" opacity="${opacity}" />`;
            });
            return area + (segment.length === 1 ? '' : line) + markers.join('');
          }
          const marks = previousVisible ?
            pathSegments(prior).map(segment => drawSegment(segment, true)) : [];
          const current = pathSegments(values).map(segment => drawSegment(segment, false));
          const trend = en ? 'Trend' : 'Динамика';
          html +=
            '<div style="display:flex;flex:1 1 auto;align-items:flex-end;min-height:0">' +
            `<svg width="${sw}" height="${sh}" viewBox="0 0 ${sw} ${sh}" aria-label="${trend}" ` +
            'preserveAspectRatio="none" ' +
            'style="display:block;width:100%;max-height:100%;overflow:hidden">' +
            marks.join('') + current.join('') + '</svg></div>';
        }
        const style =
          `box-sizing:border-box;width:100%;height:${height}px;padding:${py}px ${px}px;` +
          'background:transparent;font-family:Inter,Arial,sans-serif;' +
          (standalone ? 'justify-content:safe center;' : '') +
          // Фиксированная высота строки темы может вытеснить график за нижнюю границу.
          (calendar ? `line-height:${stacked ? 1 : 1.15};` : '') +
          `color:${text};display:flex;flex-direction:column;gap:${gap}px;overflow:hidden`;
        return Editor.generateHtml(`<div style="${style}">${html}</div>`);
      }
    }),
    tooltip: {
      renderer: Editor.wrapFn({
        args: [data, config, model],
        fn: function(event, prepared, presentation, model) {
          // Экранируем текст из источника до вставки в разметку.
          const escape = value => String(value ?? '')
            .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
          const id = event?.target?.getAttribute?.('data-id') || '';
          const en = presentation.locale === 'en';
          const style =
            'max-width:min(300px,95vw);padding:10px 12px;box-sizing:border-box;' +
            'background:var(--g-color-base-float,#FFFFFF);overflow-wrap:anywhere;' +
            'color:var(--g-color-text-primary,#111827)';
          const unit = model.unit ? ' ' + escape(model.unit) : '';
          let body = '';
          // Методика, точка графика и сводка за период имеют разный набор сведений.
          const name = presentation.kpi.metric_label || presentation.visible_title.text;
          if (id === 'kpi-hint') {
            body = '<strong>' + escape(name) + '</strong>' +
              '<div>' + escape(presentation.hint.text) + '</div>';
          } else if (/^sparkline-point-\d+$/.test(id) && presentation.kpi.sparkline !==
            false) {
            const index = Number(id.slice('sparkline-point-'.length));
            const point = prepared.points?.[index];
            if (point == null) return '';
            // @include isoWeek
            const period = prepared.grain === 'week' ?
              shortRange(point.period || weekBounds(point.date)) : point.date || point
              .period || '';
            body =
              `<strong>${escape(period)}</strong><div>${escape(model.points[index])}${unit}</div>`;
          } else {
            if (!['kpi-value', 'kpi-delta', 'kpi-previous'].includes(id)) return '';
            if (!model.comparisonEnabled && id !== 'kpi-value') return '';
            const label = model.comparisonEnabled ? (en ? 'Current' : 'Текущий') :
              prepared.current_period ? (en ? 'Period' : 'Период') : (en ? 'Value' :
                'Значение');
            const priorPeriod = prepared.calendar ||
              presentation.comparison?.method === 'previous_period';
            const previous = priorPeriod ? (en ? 'Previous' : 'Предыдущий') : escape(model
              .label);
            const change = en ? 'Change' : 'Изменение';
            // Скобки отделяют дату от значения и нужны только при наличии даты.
            const period = value => value == null || value === '' ? '' :
              ' (' + escape(value) + ')';
            body = `<div><strong>${label}</strong>${period(prepared.current_period)} ` +
              escape(model.tooltipValue) + (Number.isFinite(prepared.value) ? unit : '') +
              '</div>';
            if (model.comparisonEnabled) {
              const referenceDate = priorPeriod ? period(prepared.previous_period) : '';
              body +=
                `<div><strong>${previous}</strong>${referenceDate} ` +
                escape(model.tooltipPrevious) + (Number.isFinite(prepared.previous) ? unit :
                  '') +
                '</div>' +
                `<div><strong>${change}</strong> ` +
                `<span style="color:${model.changeInk};font-weight:600">` +
                escape(model.deltaText) + '</span></div>';
              if (model.reason) body += '<div>' + escape(model.reason) + '</div>';
            }
            if (presentation.tooltip.raw_values) {
              body +=
                `<div>${en ? 'Raw value' : 'Без округления'} ${escape(model.rawValue)}</div>`;
              if (model.comparisonEnabled) {
                body += `<div>${previous} ${escape(model.rawPrevious)}</div>`;
              }
            }
          }
          const hint = presentation.hint;
          if (id === 'kpi-value' && hint.enabled && hint.owner === 'body' && hint.text) {
            body += '<div style="margin-top:7px;padding-top:7px;border-top:1px solid ' +
              'var(--g-color-line-generic,#DFE5E9)">' + escape(hint.text) + '</div>';
          }
          // Вынесенный в заголовок виджета показатель нужен и при наведении на точку.
          const title = presentation.visible_title;
          if (id !== 'kpi-hint' && title?.visible && name) {
            body = '<div><strong>' + escape(name) + '</strong></div>' + body;
          }
          return Editor.generateHtml(`<div style="${style}">${body}</div>`);
        }
      })
    }
  };
};
