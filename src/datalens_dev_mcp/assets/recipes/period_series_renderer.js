// Сопоставляем интервалы один раз, чтобы легенда, подписи и подсказка видели одни ряды.
module.exports = function renderPeriodSeries(prepared, presentation) {
  const comparisonRequested = presentation.comparison.enabled !== false &&
    !['none', 'disabled'].includes(presentation.comparison.method);

  // Отсутствие наблюдений отличается от ряда с реальными нулями.
  function observed(values) {
    return (values || []).some(value => value != null && String(value).trim() !== '' &&
      Number.isFinite(Number(value)));
  }

  // Цвет определяется ключом справочника или меры до отбора и сортировки.
  const colors = presentation.color_plan || {};
  const dimension = colors.series_dimension;
  // @include seriesColors
  const incoming = prepared.series || [];
  // Для меры используем постоянный идентификатор, для разреза ключ справочника.
  const identity = item => dimension ? item.name : (item.guid || item.name);
  const assigned = dimension ? colors.dimensions?.[dimension] : colors.measures;
  const pinned = item => [item.color, assigned?.[identity(item)]].find(
    value => typeof value === 'string' && /^#[0-9a-f]{6}$/i.test(value));
  const reserved = incoming.map(pinned).filter(Boolean);
  // Если для роли есть несколько рядов или ее оттенок уже занят, различаем ряды по ключу.
  const roleMarks = new Map();
  for (const [role, swatch] of [
      ['actual', '__ACTUAL_MARK__'],
      ['target', '__TARGET_MARK__']
    ]) {
    const matching = incoming.filter(item => item.role === role);
    if (matching.length === 1 && !pinned(matching[0]) &&
      !reserved.some(value => nearSwatch(swatch, value))) {
      roleMarks.set(role, swatch);
      reserved.push(swatch);
    }
  }
  const color = seriesColors(colors, incoming.map(identity), reserved);
  const visible = incoming.map(item => {
    const comparisonEnabled = comparisonRequested && item.comparisonEnabled !== false &&
      (presentation.comparison.enabled === true || observed(item.comparisonValues));
    const values = prepared.hasCurrentData === false ? item.values.map(() => null) : item
      .values;
    const unit = item.unit ?? (['from_field', 'count'].includes(presentation.labels.unit) ?
      '' : presentation.labels.unit);
    const digits = presentation.labels.precision;
    return {
      ...item,
      level: null,
      unit,
      labelUnit: item.labelUnit ?? (item.unit == null ? '' : item.unit),
      format: item.format || prepared.primaryFormat || (unit === '%' && presentation.labels
          .value_scale) ||
        (unit === '%' ? 'percent' : Number.isInteger(digits) ? 'decimal' + digits :
          'integer'),
      color: pinned(item) || roleMarks.get(item.role) || color(identity(item)),
      comparisonColor: /^#[0-9a-f]{6}$/i.test(item.comparisonColor) ? item.comparisonColor :
        null,
      values,
      comparisonEnabled
    };
  }).filter(item => !presentation.legend.hide_empty_series || observed(item.values) ||
    (item.comparisonEnabled && observed(item.comparisonValues)));

  // Сравниваем исходные значения. Совпадение после округления не делает ряд постоянным.
  // Для близких ориентиров уточняем только подсказку, сохраняя обе линии и обе кнопки.
  // @include displayNumber
  const levels = new Map();
  for (const item of visible) {
    const values = item.values;
    if (item.role !== 'target' || item.type !== 'line' || values.length < 2 ||
      values.length !== prepared.categories?.length || !Number.isFinite(values[0]) ||
      !values.every(n => n === values[0])) continue;
    const text = displayNumber(values[0], presentation, item.format, item.unit);
    const group = JSON.stringify([item.axis || 'left', item.format, item.unit, text]);
    item.level = {
      group,
      text
    };
    const groupItems = levels.get(group) || [];
    groupItems.push(item);
    levels.set(group, groupItems);
  }
  for (const items of levels.values()) {
    const distinct = new Set(items.map(item => item.values[0]));
    if (distinct.size < 2) continue;
    const {
      format,
      unit
    } = items[0];
    let digits = displayPrecision(presentation, format, unit);
    const show = n => displayNumber(n, presentation, format, unit, digits);
    while (digits < 15 && new Set(Array.from(distinct, show)).size < distinct.size) digits++;
    for (const item of items) item.level.detail = show(item.values[0]);
  }

  const chartData = {
    ...prepared,
    series: visible,
    showLegend: presentation.legend.mode !== 'hidden',
    title: String(presentation.visible_title.text || prepared.title || prepared.metricLabel ||
        '')
      .replace('{metric}', () => prepared.metricLabel || ''),
    subtitle: presentation.hint.enabled ? (presentation.hint.text || prepared.subtitle || '') :
      '',
    kind: 'combo'
  };
  // @include legendEvents
  const keys = visible.map(item => [identity(item), item.name, item.unit, item.role,
    item.type, item.axis, item.format
  ]);
  return {
    ...legendEvents(chartData, keys),
    render: Editor.wrapFn({
      args: [chartData, presentation],
      fn: function(options, data, presentation) {
        // @include legendFocus
        const focus = legendFocus(data);
        const available = data.series;
        if (focus >= 0) data = {
          ...data,
          series: [{
            ...available[focus],
            axis: 'left'
          }],
          primaryFormat: available[focus].format
        };
        const viewportWidth = Math.max(80, Number(options?.width) || 900);
        const viewportHeight = Math.max(90, Number(options?.height) || 420);
        const compactMode = viewportWidth < 720;
        const theme = {
          background: 'var(--g-color-base-background,#FFFFFF)',
          surface: 'var(--g-color-base-float,#FFFFFF)',
          neutral: 'var(--g-color-base-generic,#F2F4F7)',
          neutralAlt: 'var(--g-color-base-generic-medium,#EEF2F6)',
          text: 'var(--g-color-text-primary,#111827)',
          textSecondary: '__SECONDARY_INK__',
          textHint: '__SECONDARY_INK__',
          border: 'var(--g-color-line-generic,#EAECF0)',
          grid: 'var(--g-color-line-generic,#E5E7EB)'
        };

        // Экранируем текст категорий и единицы измерения до вставки в SVG.
        function esc(value) {
          return String(value ?? '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
        }

        // @include themeInk
        // @include labelInk
        // @include displayNumber
        // @include compactLabels

        // Все подписи, включая нулевую отметку оси, следуют одной шкале чисел.
        function numberText(value, format, unit) {
          return displayNumber(value, presentation, format, unit);
        }

        // Сравниваем только столбцы на одной шкале с одинаковыми единицами.
        const refined = new Map();
        if (presentation.labels.visible && !data.normalized) {
          const groups = new Map();
          for (const item of data.series) {
            if (item.type !== 'bar' || item.showBarLabels === false) continue;
            const key = JSON.stringify([item.axis, item.format, item.unit, item.labelUnit]);
            if (!groups.has(key)) groups.set(key, []);
            groups.get(key).push(item);
          }
          for (const group of groups.values()) {
            const first = group[0];
            const numbers = group.flatMap(item => item.values.map(n => n == null ||
              String(n).trim() === '' ? null : Number(n)));
            const labels = distinctAmounts(numbers, presentation, first.format, first.unit,
              first.labelUnit);
            if (labels.size) group.forEach(item => refined.set(item, labels));
          }
        }

        // В подсказке и на оси остается исходная точность. Единица может быть в заголовке.
        const scales = new Map();

        function markText(value, item) {
          const scale = scales.get(item);
          if (scale) return displayNumber(value / scale.base, presentation, 'decimal0', '',
              scale.refined?.get(value) ?? scale.digits)
            .replace(/([.,]\d*?)0+$/, '$1').replace(/[.,]$/, '');
          if (refined.get(item)?.has(value)) return refined.get(item).get(value);
          const format = item.format || data.primaryFormat || 'integer';
          const suffix = item.labelUnit !== undefined ? item.labelUnit : item.unit || '';
          const unit = item.unit || suffix || presentation.labels.unit;
          return compactAmount(value, presentation, format, unit, suffix,
            numberText(value, format, suffix));
        }

        // Заголовок внутри графика разрешен только при явном выборе такого размещения.
        function header() {
          if (!presentation.visible_title.visible || presentation.visible_title.owner !==
            "body") return "";
          const statusBackground = data.statusTone === 'error' ?
            'var(--g-color-base-danger-light,#FDECEC)' :
            data.statusTone === 'warning' ?
            'var(--g-color-base-warning-light,#FFF4E5)' :
            'var(--g-color-base-positive-light,#E6F4EA)';
          const statusColor = data.statusTone === 'error' ?
            'var(--g-color-text-danger,#B3261E)' :
            data.statusTone === 'warning' ?
            'var(--g-color-text-warning,#9A6700)' :
            'var(--g-color-text-positive,#0B8043)';
          const badgeStyle = 'padding:4px 8px;border-radius:999px;font-size:12px;' +
            'line-height:15px;font-weight:800;white-space:nowrap;' +
            `background:${statusBackground};color:${themeInk(statusColor)}`;
          const status = data.status ?
            `<div style="${badgeStyle}">${esc(data.status)}</div>` : '';
          const hintStyle =
            'display:inline-flex;align-items:center;justify-content:center;' +
            'width:18px;height:18px;border-radius:50%;font-size:12px;line-height:1;' +
            `background:${theme.neutral};color:${theme.textSecondary};cursor:help;flex:none`;
          const hint = data.subtitle && presentation.hint.owner === 'body' ?
            `<div data-id="chart-hint" style="${hintStyle}">?</div>` : '';
          const titleStyle = `font-size:${compactMode ? 16 : 17}px;color:${theme.text};` +
            'font-weight:800;white-space:nowrap;overflow:hidden;text-overflow:ellipsis';
          const row = 'display:flex;align-items:center;justify-content:space-between;' +
            'gap:12px;flex:none;min-width:0';
          return `
          <div style="${row}">
            <div style="display:flex;flex-direction:column;gap:2px;min-width:0;">
              <div style="display:flex;align-items:center;gap:8px;min-width:0;">
                <div style="${titleStyle}">${esc(data.title)}</div>
                ${hint}
              </div>
            </div>
            ${status}
          </div>
        `;
        }

        // Размеры и плотность подписей пересчитываются при каждом изменении виджета.
        function renderCombo() {
          const categories = data.categories || [];
          const series = data.series;
          const showLegend = data.showLegend &&
            (available.length > 1 || available.some(item => item.comparisonEnabled && item
              .comparisonLegendName));
          // Данные остаются в границах виджета. Подписи подстраиваются под интервал.
          const width = Math.max(1, viewportWidth - 24);
          const mixed = !data.stacked && series.some(item => item.type === 'line') &&
            series.some(item => item.type === 'bar' && item.showBarLabels !== false);
          let legendRows = 1;
          let legendRowWidth = 0;
          // Соседние цели с общей подписью переносятся вместе. Каждый ключ можно
          // выбрать отдельно, даже если на экране совпадают округленные числа.
          const keyGroups = [];
          let group = [];
          available.forEach((item, index) => {
            const comparison = item.comparisonEnabled && item.comparisonLegendName;
            const level = presentation.labels.visible && item.showPointLabels !==
              false &&
              item.level;
            const next = available[index + 1];
            const shared = level && !comparison && next?.level?.group === level.group &&
              next.showPointLabels !== false;
            const suffix = shared ? ' /' : level ? (level.detail ? ' ≈ ' : ' ') +
              level.text : '';
            group.push([item.name + suffix, item.color, index, item.role === 'target',
              item.type === 'bar'
            ]);
            if (shared) return;
            keyGroups.push(group);
            group = [];
            if (comparison) keyGroups.push([
              [item.comparisonLegendName,
                item.comparisonColor || item.color, index, true
              ]
            ]);
          });
          if (showLegend) keyGroups.forEach(keys => {
            const itemWidth = keys.reduce((total, [name]) =>
              total + String(name || '').length * 7.3 + 35, 0);
            if (legendRowWidth && legendRowWidth + itemWidth > width) {
              legendRows++;
              legendRowWidth = 0;
            }
            legendRows += Math.max(0, Math.ceil(itemWidth / width) - 1);
            legendRowWidth += Math.min(itemWidth, width);
          });
          const headerHeight = presentation.visible_title.visible && presentation
            .visible_title.owner === 'body' ? 30 : 0;
          const height = Math.max(70, viewportHeight - 8 - headerHeight - (showLegend ?
            legendRows * 24 : 0) - (data.banner ? 38 : 0));
          const bars = series.filter(item => item.type === 'bar');
          const lines = series.filter(item => item.type === 'line');
          const integerAxis = axis => series.filter(item => (item.axis === 'right') === (
              axis === 'right'))
            .every(item => (item.format || data.primaryFormat || 'integer') === 'integer');

          // Пустая строка и пропуск дают разрыв. Ноль остается на графике.
          function finiteValue(value) {
            if (value === null || value === undefined || (typeof value === 'string' && value
                .trim() === '')) return null;
            const numeric = Number(value);
            return Number.isFinite(numeric) ? numeric : null;
          }

          // Знаки накапливаются отдельно, чтобы столбцы не компенсировали друг друга.
          let primaryMax = bars.length ? 0 : -Infinity;
          let secondaryMax = -Infinity;
          let primaryMin = bars.length ? 0 : Infinity;
          let secondaryMin = Infinity;
          if (data.stacked) {
            categories.forEach((_category, index) => {
              let positive = 0,
                negative = 0;
              bars.forEach(item => {
                const numeric = finiteValue(item.values?.[index]);
                if (numeric !== null) {
                  if (numeric >= 0) positive += numeric;
                  else negative += numeric;
                }
              });
              primaryMax = Math.max(primaryMax, positive);
              primaryMin = Math.min(primaryMin, negative);
            });
          } else {
            bars.forEach(item => {
              (item.values || []).forEach(value => {
                const numeric = finiteValue(value);
                if (numeric !== null) {
                  primaryMax = Math.max(primaryMax, numeric);
                  primaryMin = Math.min(primaryMin, numeric);
                }
              });
            });
          }
          lines.forEach(item => {
            (item.values || []).concat(item.comparisonEnabled ? item.comparisonValues ||
              [] : []).forEach(value => {
              const numericValue = finiteValue(value);
              if (numericValue === null) return;
              if (item.axis === 'right') {
                secondaryMax = Math.max(secondaryMax, numericValue);
                secondaryMin = Math.min(secondaryMin, numericValue);
              } else {
                primaryMax = Math.max(primaryMax, numericValue);
                primaryMin = Math.min(primaryMin, numericValue);
              }
            });
          });

          // Шкала учитывает обе стороны нуля и шаг измерения целочисленного ряда.
          function niceScale(maxValue, requestedMax, minValue = 0, axis = 'left') {
            if (minValue < 0) {
              // Шаг шкалы общий для отрицательных и положительных делений.
              const positiveLimit = finiteValue(requestedMax);
              const upper = positiveLimit !== null && positiveLimit > 0 ? positiveLimit :
                maxValue;
              const span = niceScale(upper - minValue, null, 0, axis);
              const step = span.ticks[1] - span.ticks[0];
              const min = Math.floor(minValue / step) * step;
              const max = Math.ceil(upper / step) * step;
              return {
                min,
                max,
                ticks: Array.from({
                    length: Math.round((max - min) / step) + 1
                  },
                  (_unused, index) => min + index * step
                )
              };
            }
            const explicitMax = finiteValue(requestedMax);
            if (explicitMax !== null && explicitMax > 0) {
              const explicitStep = explicitMax / 4;
              return {
                max: explicitMax,
                ticks: [0, explicitStep, explicitStep * 2, explicitStep * 3, explicitMax]
              };
            }
            const safeMax = Math.max(0, finiteValue(maxValue) || 0);
            if (integerAxis(axis) && safeMax <= 4) {
              const integerMax = Math.max(1, Math.ceil(safeMax));
              return {
                max: integerMax,
                ticks: Array.from({
                  length: integerMax + 1
                }, (_unused, index) => index)
              };
            }
            const rawStep = Math.max(0.000001, safeMax / 4);
            const magnitude = Math.pow(10, Math.floor(Math.log10(rawStep)));
            const fraction = rawStep / magnitude;
            const preferred = [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 7.5, 8, 10];
            const factor = preferred.find(candidate => candidate >= fraction) || 10;
            const step = integerAxis(axis) ? Math.max(1, Math.ceil(factor * magnitude)) :
              factor * magnitude;
            const scaleMax = Math.max(step, Math.ceil(safeMax / step) * step);
            const tickCount = Math.max(1, Math.round(scaleMax / step));
            return {
              max: scaleMax,
              ticks: Array.from({
                length: tickCount + 1
              }, (_unused, index) => index * step)
            };
          }
          // У столбцов сохраняем ноль. Для линии вдали от нуля берем шаг по ее разбросу.
          function seriesScale(axis, lower, upper, requestedMax) {
            const observed = Number.isFinite(lower) && Number.isFinite(upper);
            const lineOnly = axis === 'right' || !bars.length;
            const oneSide = lower > upper * 0.2 || upper < lower * 0.2;
            if (observed && lineOnly && oneSide && upper > lower &&
              finiteValue(requestedMax) === null) {
              const extent = upper - lower;
              const ticks = niceScale(extent, null, 0, axis).ticks;
              const step = ticks[1] - ticks[0];
              const min = Math.floor((lower - extent * 0.04) / step) * step;
              const max = Math.ceil((upper + extent * 0.04) / step) * step;
              const count = Math.round((max - min) / step);
              if (count > 0 && count <= 12) {
                return {
                  min,
                  max,
                  ticks: Array.from({
                    length: count + 1
                  }, (_, i) => min + step * i)
                };
              }
            }
            return niceScale(Math.max(0, upper), requestedMax, Math.min(0, lower), axis);
          }
          const primaryScale = seriesScale('left', primaryMin, primaryMax, data
            .primaryScaleMax);
          const secondaryScale = seriesScale('right', secondaryMin, secondaryMax,
            data.secondaryScaleMax);
          // Выбираем один масштаб для всех значений на видимой оси.
          function axisLabels(ticks, format, right) {
            const members = series.filter(item => (item.axis === 'right') === right);
            const high = Math.max(...ticks.map(Math.abs));
            const unit = members[0]?.unit || '';
            const numeric = members.length && members.every(item => item.unit === unit &&
                /^(integer|mass|decimal\d+)$/.test(item.format)) &&
              !/тыс|млн|млрд|million|billion|thousand|[%₽$€]|руб/i.test(unit) &&
              !/\b(?:RUB|USD|EUR|K|M|B)\b|п\.\s*п\.|p\.\s*p\./i.test(unit);
            if (showNumericLabels && high >= 100000 && numeric && !data.normalized &&
              presentation.labels.abbreviation !== 'none') {
              const idx = high >= 1e9 ? 2 : high >= 1e6 ? 1 : 0;
              const base = [1e3, 1e6, 1e9][idx];
              const suffix = (presentation.locale === 'en' ? ['K', 'M', 'B'] : ['тыс.',
                'млн', 'млрд'
              ])[idx] + (unit ? ' ' + unit : '');
              const scale = {
                base,
                digits: high >= 100 * base ? 0 : 1
              };
              // Точность оси определяют ее деления. Близкие наблюдения на разных
              // датах не меняют масштаб всего графика.
              for (let d = 0; d <= 8; d++) {
                const texts = ticks.map(n => n === 0 ? '0' :
                  displayNumber(n / base, presentation, 'decimal0', suffix, d));
                if (new Set(texts).size !== ticks.length || ticks.some(n =>
                    Math.abs(n / base - Number((n / base).toFixed(d))) > 1e-9)) continue;
                const pair = members.filter(item => item.type === 'bar');
                const digits = new Map();
                if (!data.stacked && pair.length === 2) {
                  categories.forEach((_, i) => {
                    const a = finiteValue(pair[0].values[i]);
                    const b = finiteValue(pair[1].values[i]);
                    if (a === null || b === null || a === b) return;
                    let places = scale.digits;
                    while (places < 3 && (a / base).toFixed(places) ===
                      (b / base).toFixed(places)) places++;
                    if (places > scale.digits) {
                      for (const n of [a, b]) digits.set(n, Math.max(places, digits.get(
                        n) || 0));
                    }
                  });
                }
                members.forEach(item => scales.set(item, item.type === 'bar' ? {
                  ...scale,
                  refined: digits
                } : scale));
                return texts;
              }
            }
            const labels = {
              ...presentation.labels,
              small_percent: false
            };
            const settings = {
              ...presentation,
              labels
            };
            const percent = format === 'percent' || format === 'fraction';
            for (let precision = 0; precision <= 10; precision++) {
              const unit = percent ? format : 'decimal' + precision;
              labels.percent_precision = precision;
              const texts = ticks.map(v => displayNumber(v, settings, unit));
              if (new Set(texts).size === ticks.length) return texts;
            }
            return ticks.map(v => String(v));
          }
          const primaryTicks = primaryScale.ticks;
          const primaryFormat = data.primaryFormat ||
            series.find(item => item.axis !== 'right')?.format || 'integer';
          const showNumericLabels = presentation.axes_gridlines.y_labels !== false;
          const yLabelSamples = axisLabels(primaryTicks, primaryFormat, false);
          const longestYLabel = yLabelSamples.reduce(
            (longest, label) => Math.max(longest, String(label).length),
            1
          );
          const showCategoryLabels = presentation.axes_gridlines.x_labels !== false;
          const hasRightAxis = showNumericLabels && series.some(item => item.axis ===
            'right');
          const rightFormat = data.secondaryFormat || series.find(item => item.axis ===
            'right')?.format || 'integer';
          const rightLabels = axisLabels(secondaryScale.ticks, rightFormat, true);
          const rightLabelWidth = hasRightAxis ?
            Math.max(...rightLabels.map(text => text.length * 6.7 + 14)) : 0;
          const lowerPadding = bars.length && primaryMin < 0 &&
            presentation.labels.visible ? 17 : 0;
          const dates = categories.every(n => /^\d{4}-\d{2}-\d{2}/.test(String(n)));
          const edge = dates && showCategoryLabels && width > 130 && categories.length > 1 ?
            31 : 10;
          const plot = {
            left: Math.max(showNumericLabels ? longestYLabel * 6.7 + 12 : 10, edge),
            right: Math.max(edge, rightLabelWidth),
            top: presentation.labels.visible ? 21 : 8,
            bottom: (showCategoryLabels ? 28 : 10) + lowerPadding
          };
          const plotWidth = Math.max(1, width - plot.left - plot.right);
          const times = data.time_mode === 'temporal' && Array.isArray(data.timestamps) ?
            data.timestamps : [];
          const temporal = times.length === categories.length && times.length > 1 && times
            .every(Number.isFinite);
          const duration = temporal ? times[times.length - 1] - times[0] : 0;
          const step = temporal ? Math.min(...times.slice(1).map((time, i) => time - times[
            i])) : 0;
          const spacing = temporal && duration > 0 ? plotWidth * step / (duration + step) :
            plotWidth / Math.max(1, categories.length);
          // Сохраняем расстояния по времени для нерегулярных наблюдений.
          const centerAt = index => temporal && duration > 0 ?
            plot.left + spacing / 2 + (times[index] - times[0]) / duration * (plotWidth -
              spacing) :
            plot.left + spacing * index + spacing / 2;
          // Для коротких списков ставим длинные имена на двух уровнях.
          const everyCategory = showCategoryLabels && !dates && !temporal && spacing >= 26;
          const twoRows = everyCategory && height >= 180 &&
            categories.some(label => String(label).length * 7.2 + 6 > spacing);
          if (twoRows) plot.bottom += 16;
          // Числа над узкими парами читаем по строкам в порядке ключей легенды.
          // У одиночных столбцов достаточно чередовать строки по соседним интервалам.
          const labelWidth = (text, fontSize) => Array.from(String(text)).reduce(
            (w, c) => w + fontSize * (/[.,]/.test(c) ? .32 : c === ' ' ? .4 : c === '%' ?
              .9 : .6), 2);
          const paired = bars.length === 2 && showLegend && plot.left >= 16;
          const stagger = mixed && bars.length === 1;
          const compact = spacing > 0 && !data.stacked && (paired || stagger) &&
            presentation.labels
            .visible &&
            bars.every(item => item.showBarLabels !== false) && height - plot.bottom >= 130;
          const widest = compact ? bars.reduce((limit, item) => item.values.reduce((w,
            raw) => {
            const n = finiteValue(raw);
            if (n == null) return w;
            const text = markText(n, item);
            return Math.max(w, labelWidth(text, 11));
          }, limit), 0) : 0;
          // В узких столбцах один знак процента на строку освобождает промежутки
          // между числами, не меняя точности и полной подписи в подсказке.
          const suffixOmitted = paired && plot.left >= 32 && spacing < widest + 5 &&
            showNumericLabels &&
            bars.every(item => ['percent', 'fraction'].includes(item.format)) && ['percent',
              'fraction'
            ].includes(primaryFormat);
          const fit = suffixOmitted ? widest - 6.6 : widest;
          // Не раздвигаем график ради длинных сумм. Они остаются в подсказке и выгрузке.
          const lanes = compact && stagger ? Math.max(2, Math.ceil(fit / spacing)) : 2;
          const cramped = spacing < widest * bars.length;
          // У плотных пар оставляем целые группы, не переносим числа в легенду.
          const sparse = paired && compact && cramped && bars.every(item => scales.has(
            item));
          const strideBars = sparse ? Math.max(2, Math.ceil(widest * 2 / spacing)) : 1;
          const strip = !sparse && compact && cramped && (paired ? fit <= spacing :
            lanes <= 2 || (lanes === 3 && widest <= 34));
          const band = strip ? 17 * lanes + 2 : 0;
          plot.top += band;
          const plotHeight = Math.max(20, height - plot.top - plot.bottom);
          // У первой и второй оси разные домены, но одна высота области построения.
          function scaleY(value, scale = primaryScale) {
            const min = scale.min || 0;
            return plot.top + plotHeight - ((value - min) / (scale.max - min)) * plotHeight;
          }
          const zeroY = scaleY(0);
          let marks = '';
          let valueLabels = '';

          // Сначала оставляем крайние точки и экстремумы. Остальные занимают свободные места.
          function valueLabelIndexSet(values) {
            const indices = [];
            let smallest, largest;
            values.forEach((value, i) => {
              const n = finiteValue(value);
              if (n === null) return;
              indices.push(i);
              if (smallest === undefined || n < values[smallest]) smallest = i;
              if (largest === undefined || n > values[largest]) largest = i;
            });
            const priorities = [indices[0], indices[indices.length - 1], smallest, largest];
            return Object.fromEntries(indices.map(i => [i, priorities.includes(i) ? 2 :
              1
            ]));
          }
          // Храним проекции отрезков в столбцах экрана, включая пунктир прошлого периода.
          // Проверка подписи зависит от ее ширины и не обходит каждый раз весь ряд.
          const occupiedMarks = [];

          function blockStroke(a, b, radius) {
            if (!presentation.labels.visible) return;
            const start = Math.max(0, Math.floor(a.x - radius));
            const end = Math.min(width, Math.ceil(b.x + radius));
            const dx = b.x - a.x;
            const dy = b.y - a.y;
            for (let col = start; col <= end; col++) {
              const left = dx ? Math.max(0, (col - radius - a.x) / dx) : 0;
              const right = dx ? Math.min(1, (col + radius + 1 - a.x) / dx) : 1;
              const low = a.y + Math.min(dy * left, dy * right) - radius;
              const high = a.y + Math.max(dy * left, dy * right) + radius;
              if (!occupiedMarks[col]) occupiedMarks[col] = [];
              occupiedMarks[col].push({
                low,
                high
              });
            }
          }
          // Текст должен быть виден целиком, даже когда соседняя линия резко меняет наклон.
          function crossesMark(box) {
            for (let c = Math.floor(box.left); c <= box.right; c++) {
              if (occupiedMarks[c]?.some(mark =>
                  box.top < mark.high && box.bottom > mark.low)) return true;
            }
            return false;
          }
          const occupiedLabels = [];
          // Единая область занятых подписей для всех рядов и шкал.
          function reserveLabel(x, y, text, fontSize = 12) {
            const halfWidth = labelWidth(text, fontSize) / 2;
            const box = {
              left: x - halfWidth,
              right: x + halfWidth,
              top: y - 11,
              bottom: y + 3
            };
            const left = showNumericLabels ? plot.left - 5 : 0;
            const right = width - (hasRightAxis ? plot.right - 5 : 0);
            const bottom = height - (showCategoryLabels ? 20 : 2) - (twoRows ? 16 : 0);
            if (box.left < left || box.right > right || box.top < band ||
              box.bottom > bottom || crossesMark(box)) return false;
            if (occupiedLabels.some(b => box.left < b.right && box.right > b.left && box
                .top < b.bottom && box.bottom > b.top)) return false;
            occupiedLabels.push(box);
            return true;
          }

          // Одинаковая типографика у итогов, сегментов и отдельных точек.
          function labelAt(x, y, text, color, size = 12, outline = '') {
            const position = `x="${x.toFixed(1)}" y="${y.toFixed(1)}"`;
            // Для линии над столбцами обводка отделяет цифры от любой заливки.
            const edge = outline ?
              ` stroke="${esc(outline)}" stroke-width="2.5"` +
              ' stroke-linejoin="round" paint-order="stroke"' :
              '';
            return `<text ${position} text-anchor="middle" font-family="Inter,Arial,sans-serif" ` +
              `font-size="${size}" font-weight="600" fill="${esc(color)}"${edge}>` +
              `${esc(text)}</text>`;
          }

          if (strip) {
            bars.forEach((item, i) => {
              if (paired) {
                const inset = suffixOmitted ? 32 : 15;
                valueLabels += '<rect x="' + (plot.left - inset) + '" y="' + (4 + 17 *
                    i) +
                  '" width="9" height="9" fill="' + esc(item.color) + '" />';
                if (suffixOmitted) {
                  valueLabels += '<text x="' + (plot.left - 19) + '" y="' + (13 + 17 *
                      i) +
                    '" fill="' + theme.text + '" font-size="11">%</text>';
                }
              }
              item.values.forEach((raw, index) => {
                const n = finiteValue(raw);
                if (n === null || index >= categories.length) return;
                const label = markText(n, item);
                const text = suffixOmitted ? label.replace(/%$/, '') : label;
                const y = 13 + 17 * (stagger ? index % lanes : i);
                valueLabels += labelAt(centerAt(index), y, text, theme.text, 11);
              });
            });
          }
          // Высота всегда положительна. Начало прямоугольника учитывает знак.
          function barAt(x, y, width, height, color) {
            const position = `x="${x.toFixed(1)}" y="${y.toFixed(1)}"`;
            const size =
              `width="${width.toFixed(1)}" height="${Math.max(0, height).toFixed(1)}"`;
            const radius = Math.min(3, width / 6, height / 4);
            return `<rect ${position} ${size} rx="${radius}" ` +
              `fill="${esc(color)}" />`;
          }
          let lineMarks = '';
          // При пропуске начинаем отдельную ломаную, не интерполируем неизвестные даты.
          function pointSegments(values, scale) {
            const segments = [];
            let currentSegment = [];
            (values || []).forEach((value, index) => {
              const numeric = finiteValue(value);
              if (numeric === null) {
                if (currentSegment.length) segments.push(currentSegment);
                currentSegment = [];
                return;
              }
              const x = centerAt(index);
              const y = scaleY(numeric, scale);
              currentSegment.push({
                x,
                y,
                value: numeric,
                index
              });
            });
            if (currentSegment.length) segments.push(currentSegment);
            return segments;
          }
          // Изолированная точка остается видимой даже при выключенных маркерах.
          function marker(point, color) {
            blockStroke(point, point, 5);
            const center = `cx="${point.x.toFixed(1)}" cy="${point.y.toFixed(1)}"`;
            return `<circle ${center} r="3.2" fill="${theme.surface}" stroke="${esc(color)}" ` +
              `stroke-width="2.2" />`;
          }

          // Сравнимый период показан пунктиром независимо от цвета текущей серии.
          function lineSegment(segment, color, previous = false, target = false) {
            if (segment.length === 1) return marker(segment[0], color);
            for (let i = 1; i < segment.length; i++) {
              blockStroke(segment[i - 1], segment[i], 2.6);
            }
            const points = segment.map(p => p.x.toFixed(1) + ',' + p.y.toFixed(1)).join(
              ' ');
            const pattern = previous ? ' stroke-dasharray="6 5"' :
              target ? ' stroke-dasharray="4 5"' : '';
            // Одинаковый пунктир у контура и линии сохраняет видимые просветы.
            const draw = (ink, width) =>
              `<polyline fill="none" stroke="${esc(ink)}" stroke-width="${width}"${pattern} ` +
              ` stroke-linecap="round" stroke-linejoin="round" points="${points}" />`;
            // Контур отделяет линию от заливки, даже если их яркость совпадает.
            return (bars.length ? draw(theme.background, 4.4) : '') + draw(color, previous ?
              2.2 : 2.4);
          }

          const lineLabels = categories.map(() => []);
          lines.forEach(item => {
            const itemColor = item.color;
            const comparisonColor = item.comparisonColor || itemColor;
            const scale = item.axis === 'right' ? secondaryScale : primaryScale;
            const segments = pointSegments(item.values || [], scale);
            const comparisonSegments = !item.comparisonEnabled || item
              .showComparisonLine === false ? [] :
              pointSegments(item.comparisonValues || [], scale);
            comparisonSegments.forEach(segment => {
              lineMarks += lineSegment(segment, comparisonColor, true);
            });
            const singletons = new Set();
            segments.forEach(segment => {
              if (segment.length === 1) singletons.add(segment[0].index);
              if (item.area && segment.length > 1) {
                const base = Math.min(plot.top + plotHeight, Math.max(plot.top,
                  scaleY(0, scale)));
                const coords = segment.map(p => p.x + ',' + p.y).join(' ');
                const bounds = segment[0].x + ',' + base + ' ' + coords + ' ' +
                  segment[segment.length - 1].x + ',' + base;
                marks += '<polygon fill="' + esc(itemColor) +
                  '" opacity="0.16" points="' + bounds + '"/>';
              }
              lineMarks += lineSegment(segment, itemColor, false, item.role ===
                'target');
            });
            const points = segments.flat();
            const pointLabelIndices = valueLabelIndexSet(item.values || []);
            const labelOffset = Number.isFinite(Number(item.labelOffsetY)) ? Number(item
              .labelOffsetY) : -9;
            points.forEach(point => {
              const priority = pointLabelIndices[point.index];
              if (!singletons.has(point.index) && item.showMarkers !== false &&
                (!item.level || item.showMarkers === true) &&
                (spacing >= 12 || priority === 2)) {
                lineMarks += marker(point, itemColor);
              }
              if (spacing < 10 && priority !== 2) {
                const before = finiteValue(item.values[point.index - 1]);
                const after = finiteValue(item.values[point.index + 1]);
                if (before === null || after === null ||
                  (before === point.value && after === point.value) ||
                  (point.value - before) * (point.value - after) < 0) return;
              }
              // Несколько линий в одной паре столбцов подписываем при выборе ряда.
              if (paired && lines.length > 2 && item.showPointLabels !== true)
                return;
              if (presentation.labels.visible && item.showPointLabels !== false &&
                (!item.level || (!showLegend && point.index === categories.length -
                  1)) &&
                priority) {
                const pointText = markText(point.value, item);
                if (mixed && labelWidth(pointText, 12) > spacing) return;
                lineLabels[point.index].push({
                  point,
                  text: pointText,
                  color: themeInk(itemColor),
                  offset: labelOffset,
                  priority
                });
              }
            });
          });

          const barLabelMagnitudes = categories.map((_category, index) =>
            bars.reduce((total, item) => {
              const numeric = finiteValue(item.values?.[index]);
              return numeric === null ? total : total + Math.abs(numeric);
            }, 0)
          );
          const barLabelIndices = valueLabelIndexSet(barLabelMagnitudes);
          // Расстояние между рядами одинаково для всех дат, включая даты с пропусками.
          let groupedPitch = 0;
          if (!data.stacked && bars.length > 1 && presentation.labels.visible) {
            for (const item of bars) {
              if (item.showBarLabels === false) continue;
              for (const raw of item.values) {
                const n = finiteValue(raw);
                if (n !== null) groupedPitch = Math.max(groupedPitch, labelWidth(markText(n,
                  item), 11) + 4);
              }
            }
          }

          categories.forEach((_category, categoryIndex) => {
            const centerX = centerAt(categoryIndex);
            if (data.stacked) {
              let positiveTotal = 0;
              let negativeTotal = 0;
              const labeled = new Set();
              const beside = [];
              const renderedBarWidth = Math.min(38, spacing * 0.72);
              bars.forEach(item => {
                const itemColor = item.color;
                const numeric = finiteValue(item.values?.[categoryIndex]);
                if (numeric === null) return;
                const value = numeric;
                const start = value >= 0 ? positiveTotal : negativeTotal;
                const end = start + value;
                const barHeight = Math.abs(scaleY(end) - scaleY(start));
                const y = Math.min(scaleY(start), scaleY(end));
                marks += barAt(centerX - renderedBarWidth / 2, y, renderedBarWidth,
                  barHeight, itemColor);
                const segmentText = markText(value, item);
                const font = renderedBarWidth < 22 ? 11 : 12;
                if (presentation.labels.visible && item.showBarLabels !== false &&
                  value !== 0 && barLabelIndices[categoryIndex]) {
                  const middle = y + barHeight / 2 + 4;
                  const length = labelWidth(segmentText, font);
                  const sideWidth = labelWidth(segmentText, 11);
                  const side = centerX + (renderedBarWidth + sideWidth) / 2 + 5;
                  if (barHeight >= 17 && length + 2 <= renderedBarWidth &&
                    reserveLabel(centerX, middle, segmentText, font)) {
                    labeled.add(value);
                    valueLabels += labelAt(centerX, middle, segmentText, labelInk(
                        item.color),
                      font);
                  } else if (!lines.length && (spacing - renderedBarWidth) / 2 >=
                    sideWidth + 6) {
                    beside.push({
                      side,
                      middle,
                      segmentText,
                      value
                    });
                  }
                }
                if (value >= 0) positiveTotal = end;
                else negativeTotal = end;
              });
              [positiveTotal, negativeTotal].forEach(stackedTotal => {
                if (!presentation.labels.visible || presentation.labels
                  .stack_totals === false ||
                  presentation.table?.totals_additive === false || data
                  .normalized ||
                  labeled.has(stackedTotal) || stackedTotal === 0 || bars.length <=
                  1 || !barLabelIndices[
                    categoryIndex]) return;
                const labelY = stackedTotal > 0 ? Math.max(13, scaleY(
                    stackedTotal) - 7) :
                  Math.min(height - plot.bottom + 16, scaleY(stackedTotal) + 15);
                const text = markText(stackedTotal, bars[0]);
                if (reserveLabel(centerX, labelY, text)) {
                  labeled.add(stackedTotal);
                  valueLabels += labelAt(centerX, labelY, text, theme
                    .textSecondary);
                }
              });
              // Оставляем место для итога до размещения боковых подписей.
              for (const {
                  side,
                  middle,
                  segmentText,
                  value
                }
                of beside) {
                if (labeled.has(value) && (positiveTotal === value || negativeTotal ===
                    value))
                  continue;
                if (reserveLabel(side, middle, segmentText, 11)) {
                  valueLabels += labelAt(side, middle, segmentText, theme.text, 11);
                }
              }
            } else {
              const slotWidth = spacing * 0.8 / Math.max(1, bars.length);
              const barWidth = Math.min(mixed ? 72 : 36, slotWidth);
              // Число над столбцом может быть шире него. Используем свободное место группы.
              const pitch = Math.min(spacing * (scales.has(bars[0]) ? 1 : .9) / bars
                .length, Math.max(barWidth,
                  groupedPitch));
              const gap = Math.min(1.5, barWidth * 0.08);
              const before = occupiedLabels.length;
              const start = valueLabels.length;
              bars.forEach((item, barIndex) => {
                const itemColor = item.color;
                const numeric = finiteValue(item.values?.[categoryIndex]);
                if (numeric === null) return;
                const value = numeric;
                const barHeight = Math.abs(scaleY(value) - zeroY);
                const x = centerX + pitch * (barIndex - (bars.length - 1) / 2) -
                  barWidth / 2;
                const y = Math.min(zeroY, scaleY(value));
                marks += barAt(x + gap, y, barWidth - 2 * gap, barHeight,
                  itemColor);
                const barLabelY = value >= 0 ? Math.max(13, y - 7) : Math.min(
                  height - plot.bottom + 16, y + barHeight + 15);
                const barLabelText = markText(value, item);
                // Если число шире интервала, его можно принять за значение соседнего месяца.
                if (strip || categoryIndex % strideBars || (sparse && spacing <
                    widest * 1.3) ||
                  !presentation.labels
                  .visible || item.showBarLabels ===
                  false ||
                  (mixed && !sparse && labelWidth(barLabelText, 11) > spacing / bars
                    .length) ||
                  (value === 0 && !mixed)) {
                  return;
                }
                const labelX = sparse ? centerX + (barIndex - .5) * (widest + 4) :
                  x + barWidth / 2;
                if (reserveLabel(labelX, barLabelY, barLabelText, 11)) {
                  valueLabels += labelAt(labelX, barLabelY, barLabelText, theme
                    .textSecondary, 11);
                } else if (!lines.length && bars.length === 2 &&
                  labelWidth(barLabelText, 11) < spacing * .8) {
                  // Второе близкое значение занимает следующую свободную строку над парой.
                  const alternate = barLabelY + (value > 0 ? -17 : 17);
                  if (reserveLabel(labelX, alternate, barLabelText, 11)) {
                    valueLabels += labelAt(labelX, alternate, barLabelText, theme
                      .text, 11);
                  }
                } else if (lines.length) {
                  // При пересечении с линией ищем место внутри столбца и над его краем.
                  // Границы, отрезки и уже поставленные подписи проверяем при каждой попытке.
                  const sign = value < 0 ? -1 : 1;
                  const edge = sign > 0 ? y : y + barHeight;
                  const fits = barLabelText.length * 6.6 + 3 <= barWidth - 2 * gap;
                  for (let distance = 16; distance < height; distance += 5) {
                    const inner = edge + sign * distance + 4;
                    if (fits && distance + 8 <= barHeight &&
                      reserveLabel(labelX, inner, barLabelText, 11)) {
                      valueLabels += labelAt(labelX, inner, barLabelText, labelInk(
                        itemColor), 11);
                      break;
                    }
                    const outer = edge - sign * distance + 4;
                    if (reserveLabel(labelX, outer, barLabelText, 11)) {
                      valueLabels += labelAt(labelX, outer, barLabelText, theme
                        .textSecondary, 11);
                      break;
                    }
                  }
                }
              });
              // Частичную пару у края или на пересечении с линией легко прочесть неверно.
              if (sparse && occupiedLabels.length - before === 1) {
                occupiedLabels.length = before;
                valueLabels = valueLabels.slice(0, start);
              }
            }
          });

          marks += lineMarks;
          // Размещаем подписи в порядке высоты. На плотной шкале оставляем экстремумы
          // и крайние точки, остальные значения доступны в подсказках своих интервалов.
          // Сначала даем место каждому участку длинного ряда, затем уплотняем подписи.
          const counts = new Map();
          const ranked = lineLabels.map((labels, i) => {
            const zone = Math.floor(centerAt(i) / 64);
            const turn = counts.get(zone) || 0;
            if (labels.length) counts.set(zone, turn + 1);
            const rank = labels.reduce((max, label) => Math.max(max, label.priority),
              0);
            return {
              labels,
              rank,
              turn
            };
          });
          let budget = spacing < 10 ? Math.max(5, Math.floor(plotWidth / 28)) : Infinity;
          ranked.sort((a, b) => b.rank - a.rank || a.turn - b.turn).forEach(({
            labels
          }) => {
            if (!labels.length || !budget) return;
            labels.sort((a, b) => a.point.y - b.point.y);
            const unique = labels.filter((label, i) =>
              !labels.slice(0, i).some(other =>
                Math.abs(other.point.y - label.point.y) < 1 && label.text === other
                .text));
            let previousY = -Infinity;
            const last = unique.length - 1;
            const single = categories.length === 1;
            const crowded = last === 2 && unique[last].point.y - unique[0].point.y < 10;
            const stride = Math.max(...unique.map(label => label.text.length * 7.4 +
              5));
            unique.forEach(({
              point,
              text,
              color,
              offset
            }, index) => {
              if (!budget) return;
              const above = [Math.min(-9, Math.max(-21, offset)), -13, -17, -21];
              const below = [Math.min(27, Math.max(18, offset)), 22, 27];
              const low = last && index === last;
              const attempts = low || (offset > 0 && !last) ?
                below.concat(above) : above.concat(below);
              let x = point.x;
              // Для трех близких точек одной даты используем свободное место по бокам.
              if (single && crowded && stride * 3 < plotWidth) {
                x += (index - 1) * stride;
                attempts.unshift(point.y < 36 ? 17 + index * 4 : -15 + index * 4);
              }
              // На крутом отрезке свободное место может оказаться дальше высоты строки.
              if (spacing >= stride && unique.length <= 3) {
                for (let dy = 30; dy <= Math.min(72, plotHeight / 2); dy += 5) {
                  attempts.push(...(low ? [dy, -dy] : [-dy, dy]));
                }
              }
              for (const distance of attempts) {
                const y = point.y + distance;
                if (y < previousY + 1 || (distance > 0 && index < last &&
                    y >= unique[index + 1].point.y - 2 && !single)) continue;
                if (reserveLabel(x, y, text)) {
                  const ink = bars.length && lines.length === 1 ? theme.text :
                    color;
                  const outline = bars.length ? theme.background : '';
                  valueLabels += labelAt(x, y, text, ink, 12, outline);
                  previousY = y;
                  budget--;
                  break;
                }
              }
            });
          });

          // Шкала справа получает свои единицы и ширину, независимые от основной оси.
          function axisText(x, y, anchor, label) {
            return `<text x="${x}" y="${y + 4}" text-anchor="${anchor}" ` +
              `font-family="Inter,Arial,sans-serif" font-size="12" ` +
              `fill="${theme.textSecondary}">${esc(label)}</text>`;
          }
          const grid = primaryTicks.map((value, index) => {
            const y = scaleY(value);
            const line = presentation.axes_gridlines.y_grid ?
              `<line x1="${plot.left}" y1="${y}" x2="${width - plot.right}" y2="${y}" ` +
              `stroke="${theme.grid}" stroke-width="1" />` :
              '';
            return line + (showNumericLabels ?
              axisText(plot.left - 9, y, 'end', yLabelSamples[index]) : '');
          }).join('');
          const rightAxis = hasRightAxis ? secondaryScale.ticks.map((value, i) => {
            return axisText(width - plot.right + 9, scaleY(value, secondaryScale),
              'start', rightLabels[i]);
          }).join('') : '';
          // @include isoWeek
          const grain = String(data.grain || '');
          const xLabelIndices = {};
          const candidates = showCategoryLabels ? categories.map((category, index) => {
            const x = centerAt(index);
            const rawLabel = String(category);
            let label = rawLabel;
            if (/^\d{4}-\d{2}-\d{2}/.test(rawLabel)) {
              const yy = rawLabel.slice(2, 4),
                mm = rawLabel.slice(5, 7),
                dd = rawLabel.slice(8, 10);
              if (grain === 'year') label = rawLabel.slice(0, 4);
              else if (grain === 'week') label = isoWeek(rawLabel, presentation
                .locale === 'en');
              else if (grain === 'quarter') label =
                `Q${Math.ceil(Number(mm) / 3)} ${rawLabel.slice(0, 4)}`;
              else label = grain === 'month' ? `${mm}.${yy}` : `${dd}.${mm}.${yy}`;
            }
            // Крайние метки не должны выходить за область SVG.
            const available = Math.max(0, 2 * Math.min(x - 2, width - x - 2));
            // Для короткого набора категорий сокращаем подпись, а не число категорий.
            const room = everyCategory ?
              Math.min(available, spacing * (twoRows ? 2 : 1) - 6) : available;
            const capacity = Math.floor(room / 7.2);
            if (capacity < 2) return null;
            if (label.length > capacity) label = label.slice(0, capacity - 1) + '…';
            const halfWidth = label.length * 7.2 / 2;
            return {
              x,
              index,
              halfWidth,
              rawLabel,
              label
            };
          }).filter(Boolean) : [];
          // Сначала резервируем последнюю дату, затем заполняем шкалу между краями.
          const lastTick = candidates[candidates.length - 1];
          const maxHalf = candidates.reduce((a, b) => Math.max(a, b.halfWidth), 0);
          const gap = Math.max(1, Math.ceil((maxHalf * 2 + 6) /
            Math.max(0.01, spacing + 0.001)));
          const intervals = Math.max(1, Math.floor((categories.length - 1) / gap));
          const even = new Set(Array.from({
              length: intervals + 1
            }, (_, i) =>
            Math.round((categories.length - 1) * i / intervals)));
          let previousRight = -Infinity;
          const xLabels = candidates.map(({
            x,
            index,
            halfWidth,
            rawLabel,
            label
          }) => {
            if (!everyCategory) {
              if (!temporal && !even.has(index)) return '';
              if (x - halfWidth < previousRight + 6) return '';
              if (index && index !== lastTick.index &&
                x + halfWidth + 6 > lastTick.x - lastTick.halfWidth) return '';
            }
            previousRight = x + halfWidth;
            const baseline = height - 7 - (twoRows && index % 2 === 0 ? 16 : 0);
            xLabelIndices[index] = true;
            return `<text x="${x}" y="${baseline}" text-anchor="middle" ` +
              `font-family="Inter,Arial,sans-serif" font-size="12" fill="${theme.textSecondary}">` +
              `<title>${esc(rawLabel)}</title>${esc(label)}</text>`;
          }).join('');
          const xAxisY = plot.top + plotHeight + lowerPadding;
          const xAxis = `
          <line x1="${plot.left}" y1="${xAxisY}" x2="${width - plot.right}"
            y2="${xAxisY}" stroke="${theme.border}" stroke-width="1" />
          ${categories.map((_category, index) => {
            if (!xLabelIndices[index]) return '';
            const x = centerAt(index);
            return `<line x1="${x}" y1="${xAxisY}" x2="${x}" y2="${xAxisY + 4}" `
              + `stroke="${theme.border}" stroke-width="1" />`;
          }).join('')}
        `;
          // В легенде показываем только названия фактически доступных рядов.
          function legendKey(name, color, index, dashed = false, bar = false) {
            const line = dashed ? 'border-top:2px dashed' : 'border-top:3px solid';
            const swatch = bar ? 'height:10px;border-radius:2px;background:' : line;
            const style = 'display:flex;align-items:center;gap:7px;max-width:100%;' +
              'font-size:12px;line-height:18px;color:' + theme.textSecondary;
            const action = canSelect(data);
            const key = action ? ' data-id="legend-' + index + '"' : '';
            const selected = focus === index;
            const en = presentation.locale === 'en';
            const hint = selected ? (en ? 'Show all series' : 'Показать все ряды') :
              (en ? 'Show only this series' : 'Показать только этот ряд');
            const emphasis = selected ? ';font-weight:700;text-decoration:underline' : '';
            const attrs = action ? ' title="' + hint + '"' : '';
            return '<div' + key + attrs + ' style="' + style + emphasis +
              (action ? ';cursor:pointer' : '') + '">' +
              '<span' + key + ' style="flex:0 0 14px;' + swatch + ' ' +
              esc(color) + '"></span>' +
              '<span' + key + ' style="overflow-wrap:anywhere">' + esc(name) +
              '</span></div>';
          }
          const legend = keyGroups.map(keys => {
            const html = keys.map(key => legendKey(...key)).join('');
            if (keys.length === 1) return html;
            return '<div style="display:flex;gap:4px 12px;flex-wrap:wrap;max-width:100%">' +
              html + '</div>';
          }).join('');
          const hoverZones = categories.map((_category, index) => {
            const x = index === 0 ? plot.left : (centerAt(index - 1) + centerAt(
              index)) / 2;
            const right = index === categories.length - 1 ? plot.left + plotWidth : (
              centerAt(index) + centerAt(index + 1)) / 2;
            const zoneWidth = (right - x).toFixed(2);
            const zoneHeight = (strip ? height : plotHeight + plot.bottom).toFixed(2);
            return `<rect x="${x.toFixed(2)}" y="${strip ? 0 : plot.top}" width="${zoneWidth}" ` +
              `height="${zoneHeight}" fill="#FFFFFF" opacity="0.001" pointer-events="all" ` +
              `data-id="combo-bucket-${index}" />`;
          }).join('');

          // @include seriesToolbar
          const bannerStyle = 'padding:7px 9px;border-radius:10px;font-size:12px;' +
            'background:var(--g-color-base-warning-light,#FFF4E5);' +
            'color:' + themeInk('var(--g-color-text-warning,#9A6700)') + ';font-weight:700';
          const canvas = 'display:block;width:100%;height:100%;overflow:hidden';
          return `
          ${header()}
          ${data.banner ? `<div style="${bannerStyle}">${esc(data.banner)}</div>` : ''}
          ${showLegend ? seriesToolbar('', legend, '') : ''}
          <div style="width:100%;flex:1 1 auto;min-height:0;min-width:0;">
            <svg viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" style="${canvas}">
              ${grid}
              ${rightAxis}
              ${xAxis}
              ${marks}
              ${valueLabels}
              ${xLabels}
              ${hoverZones}
            </svg>
          </div>
        `;
        }

        // @include dataMessages
        const messages = dataMessages(presentation.locale === 'en', data.coverage);
        const empty = !data.categories?.length || !data.series.length;
        const status = messages[data.state] || (empty ? messages.no_data : '');
        const body = status ? `<div role="status">${status}</div>` : renderCombo();
        const style =
          'box-sizing:border-box;width:100%;height:100%;min-width:0;min-height:0;' +
          'padding:4px 12px;font-family:Inter,Arial,sans-serif;display:flex;' +
          'flex-direction:column;gap:6px;overflow:hidden;' +
          `color:${theme.text}`;
        return Editor.generateHtml(`<div style="${style}">${body}</div>`);
      }
    }),
    tooltip: {
      renderer: Editor.wrapFn({
        args: [chartData, presentation],
        fn: function(event, data, presentation) {
          // @include hintText
          // @include legendFocus
          const focus = legendFocus(data);
          if (focus >= 0) data = {
            ...data,
            series: [data.series[focus]]
          };
          const id = event.target?.getAttribute('data-id') || '';
          const en = presentation.locale === 'en';
          const tooltip = presentation.tooltip;
          const options = tooltip.comparison;
          // @include themeInk
          const ink = 'var(--g-color-text-primary,#111827)';
          const muted = '__SECONDARY_INK__';
          const hint = '__SECONDARY_INK__';
          const border = 'var(--g-color-line-generic,#EAECF0)';

          // @include displayNumber
          // @include comparisonFormat

          // Всплывающая подсказка работает отдельно от функции отрисовки.
          function escapeHtml(value) {
            return String(value ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
              .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
          }

          // У месяца и квартала не показываем фиктивный первый день.
          function formatDate(value, interval) {
            const raw = String(value || '');
            if (!/^\d{4}-\d{2}-\d{2}/.test(raw)) return raw || '—';
            const year = raw.slice(0, 4);
            const month = raw.slice(5, 7);
            if (!interval) {
              if (data.grain === 'month') return month + '.' + year.slice(2);
              if (data.grain === 'year') return year;
              if (data.grain === 'quarter') return 'Q' + Math.ceil(Number(month) / 3) +
                ' ' + year;
            }
            return raw.slice(8, 10) + '.' + month + '.' + year.slice(2);
          }

          // @include isoWeek
          // Диапазон из одной даты сводим к одной метке.
          function range(value, datesOnly = false) {
            const [start, end] = String(value || '').split(' — ');
            if (!tooltip.period_label && !data.grain && !/^\d{4}-\d{2}-\d{2}/.test(start)) {
              return escapeHtml(value);
            }
            const pair = end && start !== end;
            const dates = pair ? formatDate(start, true) + '–' + formatDate(end, true) :
              formatDate(start, false);
            if (datesOnly) return escapeHtml(dates);
            const grains = en ? {
              day: 'Day',
              week: 'Week',
              month: 'Month',
              quarter: 'Quarter',
              year: 'Year'
            } : {
              day: 'День',
              week: 'Неделя',
              month: 'Месяц',
              quarter: 'Квартал',
              year: 'Год'
            };
            const grain = tooltip.period_label || grains[data.grain] || (en ? 'Period' :
              'Период');
            if (!tooltip.period_label && data.grain === 'quarter' && !pair &&
              /^Q[1-4] [0-9]{4}$/.test(dates)) return escapeHtml(dates);
            if (!tooltip.period_label && data.grain === 'week' && isoWeek(start, en)) {
              return escapeHtml(grain + ' ' + isoWeek(start, en) + ', ' + dates);
            }
            return escapeHtml(grain + ' ' + dates);
          }

          // Цвет зависит от смысла изменения. При неизвестном направлении оставляем нейтральный.
          function change(current, previous, item, plan = false) {
            if (current === null || previous === null || !options.values) return '';
            if (!options.relative_delta && !options.absolute_delta) return '';
            const delta = current - previous;
            const direction = item.direction || presentation.comparison.direction;
            const sign = {
              higher_is_better: 1,
              lower_is_better: -1
            } [direction] || 0;
            const effect = presentation.comparison.color === 'neutral' ? 0 : sign * delta;
            const color = effect > 0 ? 'var(--g-color-text-positive,#0B8043)' :
              effect < 0 ? 'var(--g-color-text-danger,#B3261E)' : muted;
            const relative = previous === 0 ? null : delta * 100 / Math.abs(previous);
            const values = [];
            if (options.relative_delta) values.push(displayChange(relative, presentation));
            if (options.absolute_delta) {
              const points = ['fraction', 'percent'].includes(item.format) || item.unit ===
                '%';
              const value = item.format === 'fraction' ? 100 * delta : delta;
              const unit = points ? (en ? 'pp' : 'п. п.') : item.unit;
              const format = points ? 'decimal1' : item.format;
              const amount = displayChange(value, presentation, format, unit);
              values.push(amount.replace(/^-/, '−'));
            }
            if (plan) values.reverse();
            const text = values.join(', ');
            const label = plan ? (en ? 'Actual minus plan' : 'Факт минус план') :
              (en ? 'Change' : 'Изменение');
            return `<div style="margin-top:3px;font-size:11px;color:${themeInk(color)}">` +
              `${label} ${escapeHtml(text)}</div>`;
          }

          // Подпись периода и число остаются в одной ячейке.
          function cell(label, text) {
            const caption = label ?
              `<div style="font-size:10px;color:${hint}">${label}</div>` : '';
            const escaped = escapeHtml(text);
            return `<div>${caption}<strong style="font-size:14px">${escaped}</strong></div>`;
          }

          // Отсутствие текущего значения не должно скрывать доступное сравнение.
          function observation(raw) {
            if (raw == null || String(raw).trim() === '' || !Number.isFinite(Number(raw)))
              return null;
            return Number(raw);
          }
          // Доля описывает состав периода. Динамику считаем по исходному числу событий.
          function partRow(item, index, tone, share) {
            const count = observation(item.counts[index]);
            const prior = observation(item.counts[index - 1]);
            let delta = '';
            if (index && options.relative_delta && options.values && count !== null) {
              const text = prior === null || prior === 0 ? (en ? 'No base' : 'Нет базы') :
                displayChange((count - prior) * 100 / prior, presentation).replace(/^-/,
                  '−');
              delta = '<strong style="white-space:nowrap">' + escapeHtml(text) +
                '</strong>';
            }
            const amount = displayNumber(count, presentation, 'integer');
            return '<div style="padding-top:6px;margin-top:6px;border-top:1px solid ' +
              border +
              '"><span style="color:' + tone + '">● </span>' + escapeHtml(item.name) +
              '<div style="display:flex;justify-content:space-between;gap:16px;margin-top:2px">' +
              '<span><b>' + escapeHtml(amount) + '</b> (' + escapeHtml(share) + ')</span>' +
              delta + '</div></div>';
          }
          // Одиночный ноль оставляем, в нескольких рядах учитываем и сравниваемое значение.
          function metricRow(item, index) {
            const current = observation(item.values[index]);
            const compare = item.comparisonEnabled && options.values;
            const previous = compare ? observation(item.comparisonValues?.[index]) : null;
            const skipZero = !item.role && tooltip.hide_zero_multi && data.series.length >
              1;
            if (tooltip.hide_null && current === null && previous === null) return '';
            if (skipZero && !item.counts && current === 0 && (previous === 0 || previous ===
                null))
              return '';
            const layout = 'margin-top:4px;display:grid;gap:12px;grid-template-columns:' +
              (compare ? '1fr 1fr' : '1fr');
            const format = item.format || data.primaryFormat || 'integer';
            const [now, prior] = comparisonValues(current, previous, presentation,
              format, item.unit || '');
            const currentLabel = compare ? (en ? 'Current' : 'Текущий') : '';
            const previousLabel = en ? 'Previous' : 'Предыдущий';
            const tone = /^#[a-f0-9]{6}$/i.test(item.color) ? themeInk(item.color, ink,
              42) : muted;
            if (data.normalized && item.counts && !compare && data.hasCurrentData !==
              false) {
              return partRow(item, index, tone, now);
            }
            return `<div style="padding-top:8px;margin-top:8px;border-top:1px solid ${border}">` +
              `<span style="color:${tone}">● </span>${escapeHtml(item.name)}` +
              `<div style="${layout}">` + cell(currentLabel, item.level?.detail || now) +
              (compare ? cell(previousLabel, prior) : '') +
              '</div>' + change(current, previous, item) + '</div>';
          }

          let body = '';
          if (id === 'chart-hint') {
            body = escapeHtml(hintText(data.subtitle));
          } else if (/^combo-bucket-\d+$/.test(id)) {
            const index = Number(id.slice('combo-bucket-'.length));
            if (index >= data.categories.length) return null;
            // Явные границы неполной недели имеют приоритет над календарными.
            const bucket = label => data.grain === 'week' ? weekBounds(label) : label;
            const current = data.currentRanges?.[index] || bucket(data.categories[index]);
            const previous = data.comparisonRanges?.[index] ||
              bucket(data.comparisonCategories?.[index]);
            const compare = options.dates && data.series.some(item => item
              .comparisonEnabled);
            body = range(current) + (compare && previous ? ' / ' + range(previous) : '');
            const parts = data.normalized && data.series.length && !compare &&
              data.series.every(item => item.counts) && data.hasCurrentData !== false;
            if (parts && index && options.relative_delta && options.values) {
              body += '<br>' + (en ? 'Count change vs ' : 'Изменение количества к ') +
                range(data.currentRanges?.[index - 1] || bucket(data.categories[index - 1]),
                  true);
            }
            body += data.series.map(item => metricRow(item, index)).join('');
            if (parts && focus < 0 && data.series.every(item => item.counts[index] !=
                null)) {
              const sum = data.series.reduce((n, item) => n + item.counts[index], 0);
              body += '<div style="margin-top:6px;padding-top:6px;border-top:1px solid ' +
                border + '">' + (en ? 'Total ' : 'Всего ') + '<b>' +
                displayNumber(sum, presentation, 'integer') + '</b></div>';
            }
            const actual = data.series.filter(item => item.role === 'actual');
            const plan = data.series.filter(item => item.role === 'target');
            if (actual.length === 1 && plan.length === 1 && actual[0].unit === plan[0]
              .unit) {
              const value = observation(actual[0].values[index]);
              const goal = observation(plan[0].values[index]);
              body += change(value, goal, actual[0], true);
            }
          }
          if (!body) return null;
          const style =
            'box-sizing:border-box;max-width:min(340px,95vw);padding:10px 12px;' +
            'overflow-wrap:anywhere;background:var(--g-color-base-float,#FFFFFF);' +
            'font-size:12px;color:' + ink;
          const title = data.title ? `<strong>${escapeHtml(data.title)}</strong><br>` : '';
          return Editor.generateHtml(`<div style="${style}">${title}${body}</div>`);
        }
      })
    }
  };
};
