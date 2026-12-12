// Сопоставляем интервалы один раз, чтобы легенда, подписи и подсказка видели одни ряды.
module.exports = function renderPeriodSeries(prepared, presentation) {
  const comparisonRequested = presentation.comparison.enabled !== false &&
    !['none', 'disabled'].includes(presentation.comparison.method);

  // Отсутствие наблюдений отличается от ряда с реальными нулями.
  function observed(values) {
    return (values || []).some(value => value != null && String(value).trim() !== '' &&
      Number.isFinite(Number(value)));
  }

  const visible = (prepared.series || []).map(item => {
    const comparisonEnabled = comparisonRequested && item.comparisonEnabled !== false &&
      (presentation.comparison.enabled === true || observed(item.comparisonValues));
    const values = prepared.hasCurrentData === false ? item.values.map(() => null) : item
      .values;
    return {
      ...item,
      values,
      comparisonEnabled
    };
  }).filter(item => !presentation.legend.hide_empty_series || observed(item.values) ||
    (item.comparisonEnabled && observed(item.comparisonValues)));

  const chartData = {
    ...prepared,
    series: visible,
    title: presentation.visible_title.text || prepared.title || '',
    subtitle: presentation.hint.enabled ? (presentation.hint.text || prepared.subtitle || '') :
      '',
    kind: 'combo'
  };
  return {
    render: Editor.wrapFn({
      args: [chartData, presentation],
      fn: function(options, data, presentation) {
        const viewportWidth = Math.max(80, Number(options?.width) || 900);
        const viewportHeight = Math.max(90, Number(options?.height) || 420);
        const compactMode = viewportWidth < 720;
        const theme = {
          background: 'var(--g-color-base-background,#FFFFFF)',
          surface: 'var(--g-color-base-float,#FFFFFF)',
          neutral: 'var(--g-color-base-generic,#F2F4F7)',
          neutralAlt: 'var(--g-color-base-generic-medium,#EEF2F6)',
          text: 'var(--g-color-text-primary,#111827)',
          textSecondary: 'var(--g-color-text-secondary,#667085)',
          textHint: 'var(--g-color-text-hint,#98A2B3)',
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

        // Заменяем служебные цвета палитры переменными активной темы.
        function themedColor(value) {
          const raw = String(value || '');
          const normalized = raw.toUpperCase();
          if (normalized === '#111827') return theme.text;
          if (normalized === '#5F6368' || normalized === '#667085') return theme
            .textSecondary;
          if (normalized === '#D0D5DD') return theme.border;
          return raw || '#2B75E2';
        }

        // @include displayNumber

        // Все подписи, включая нулевую отметку оси, следуют одной шкале чисел.
        function numberText(value, format, unit) {
          return displayNumber(value, presentation, format, unit);
        }

        // Заголовок внутри графика разрешён только при явном выборе такого размещения.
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
            `background:${statusBackground};color:${statusColor}`;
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
          const showLegend = presentation.legend.mode !== 'hidden' &&
            (series.length > 1 || series.some(item => item.comparisonEnabled && item
              .comparisonLegendName));
          const width = Math.max(60, viewportWidth - 12);
          let legendRows = 1;
          let legendRowWidth = 0;
          const names = series.flatMap(item => {
            const labels = [item.name];
            if (item.comparisonEnabled && item.comparisonLegendName) {
              labels.push(item.comparisonLegendName);
            }
            return labels;
          });
          if (showLegend) names.forEach(name => {
            const itemWidth = String(name || '').length * 7.3 + 35;
            if (legendRowWidth && legendRowWidth + itemWidth > width) {
              legendRows++;
              legendRowWidth = 0;
            }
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

          // Пустая строка и пропуск дают разрыв. Ноль остаётся на графике.
          function finiteValue(value) {
            if (value === null || value === undefined || (typeof value === 'string' && value
                .trim() === '')) return null;
            const numeric = Number(value);
            return Number.isFinite(numeric) ? numeric : null;
          }

          // Знаки накапливаются отдельно, чтобы столбцы не компенсировали друг друга.
          let primaryMax = 0;
          let secondaryMax = 0;
          let primaryMin = 0;
          let secondaryMin = 0;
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
              // Reuse the accepted tick spacing, extending the domain on both sides of zero.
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
          const primaryScale = niceScale(primaryMin < 0 ? primaryMax : primaryMax || 1, data
            .primaryScaleMax, primaryMin);
          const secondaryScale = niceScale(secondaryMin < 0 ? secondaryMax : secondaryMax ||
            1, data.secondaryScaleMax, secondaryMin, 'right');
          // Выбираем точность оси, пока соседние отметки различимы после округления.
          function axisLabels(ticks, format) {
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
          const yLabelSamples = axisLabels(primaryTicks, primaryFormat);
          const longestYLabel = yLabelSamples.reduce(
            (longest, label) => Math.max(longest, String(label).length),
            1
          );
          const showNumericLabels = presentation.axes_gridlines.y_labels !== false;
          const showCategoryLabels = presentation.axes_gridlines.x_labels !== false;
          const hasRightAxis = showNumericLabels && series.some(item => item.axis ===
            'right');
          const rightFormat = data.secondaryFormat || series.find(item => item.axis ===
            'right')?.format || 'integer';
          const rightLabels = axisLabels(secondaryScale.ticks, rightFormat);
          const rightLabelWidth = hasRightAxis ?
            Math.max(...rightLabels.map(text => text.length * 6.7 + 14)) : 0;
          const plot = {
            left: showNumericLabels ? Math.max(22, longestYLabel * 6.7 + 12) : 10,
            right: Math.max(10, rightLabelWidth, 31 - width / Math.max(1, categories
              .length) / 2),
            top: presentation.labels.visible ? 21 : 8,
            bottom: showCategoryLabels ? 28 : 10
          };
          const plotWidth = Math.max(1, width - plot.left - plot.right);
          const plotHeight = Math.max(20, height - plot.top - plot.bottom);
          // У первой и второй оси разные домены, но одна высота области построения.
          function scaleY(value, scale = primaryScale) {
            const min = scale.min || 0;
            return plot.top + plotHeight - ((value - min) / (scale.max - min)) * plotHeight;
          }
          const zeroY = scaleY(0);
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
          const occupiedLabels = [];
          // Единая область занятых подписей для всех рядов и шкал.
          function reserveLabel(x, y, text, fontSize = 12) {
            const halfWidth = String(text).length * fontSize * 0.6 / 2 + 1;
            const box = {
              left: x - halfWidth,
              right: x + halfWidth,
              top: y - 11,
              bottom: y + 3
            };
            if (box.left < 0 || box.right > width || box.top < 0 || box.bottom > height -
              20) return false;
            if (occupiedLabels.some(b => box.left < b.right && box.right > b.left && box
                .top < b.bottom && box.bottom > b.top)) return false;
            occupiedLabels.push(box);
            return true;
          }

          // Одинаковая типографика у итогов, сегментов и отдельных точек.
          function labelAt(x, y, text, color, size = 12) {
            const position = `x="${x.toFixed(1)}" y="${y.toFixed(1)}"`;
            return `<text ${position} text-anchor="middle" font-family="Inter,Arial,sans-serif" ` +
              `font-size="${size}" font-weight="600" fill="${esc(color)}">${esc(text)}</text>`;
          }

          // Высота всегда положительна. Начало прямоугольника вычислено с учётом знака.
          function barAt(x, y, width, height, color) {
            const position = `x="${x.toFixed(1)}" y="${y.toFixed(1)}"`;
            const size =
              `width="${width.toFixed(1)}" height="${Math.max(0, height).toFixed(1)}"`;
            const radius = Math.min(3, width / 6, height / 4);
            return `<rect ${position} ${size} rx="${radius}" ` +
              `fill="${esc(color)}" opacity="0.90" />`;
          }
          const barLabelMagnitudes = categories.map((_category, index) =>
            bars.reduce((total, item) => {
              const numeric = finiteValue(item.values?.[index]);
              return numeric === null ? total : total + Math.abs(numeric);
            }, 0)
          );
          const barLabelIndices = valueLabelIndexSet(barLabelMagnitudes);

          categories.forEach((_category, categoryIndex) => {
            const centerX = centerAt(categoryIndex);
            if (data.stacked) {
              let positiveTotal = 0;
              let negativeTotal = 0;
              const renderedBarWidth = Math.max(8, Math.min(38, spacing * 0.38));
              bars.forEach(item => {
                const itemColor = themedColor(item.color);
                const numeric = finiteValue(item.values?.[categoryIndex]);
                if (numeric === null) return;
                const value = numeric;
                const start = value >= 0 ? positiveTotal : negativeTotal;
                const end = start + value;
                const barHeight = Math.abs(scaleY(end) - scaleY(start));
                const y = Math.min(scaleY(start), scaleY(end));
                marks += barAt(centerX - renderedBarWidth / 2, y, renderedBarWidth,
                  barHeight, itemColor);
                const segmentText = numberText(value, item.format || data
                  .primaryFormat || 'integer', item.labelUnit !== undefined ? item
                  .labelUnit : '');
                if (presentation.labels.visible && item.showBarLabels !== false &&
                  value !== 0 && barHeight >= 17 &&
                  segmentText.length * 12 * .6 + 4 <= renderedBarWidth &&
                  barLabelIndices[categoryIndex] && reserveLabel(centerX, y +
                    barHeight / 2 + 4, segmentText)) {
                  const segmentTextColor = item.color === '#D0D5DD' ? theme
                    .textSecondary : '#FFFFFF';
                  valueLabels += labelAt(centerX, y + barHeight / 2 + 4,
                    segmentText, segmentTextColor);
                }
                if (value >= 0) positiveTotal = end;
                else negativeTotal = end;
              });
              [positiveTotal, negativeTotal].forEach(stackedTotal => {
                if (!presentation.labels.visible || presentation.labels
                  .stack_totals === false ||
                  presentation.table?.totals_additive === false || data
                  .normalized ||
                  stackedTotal === 0 || bars.length <= 1 || !barLabelIndices[
                    categoryIndex]) return;
                const labelY = stackedTotal > 0 ? Math.max(13, scaleY(
                    stackedTotal) - 7) :
                  Math.min(height - plot.bottom + 16, scaleY(stackedTotal) + 15);
                const text = numberText(stackedTotal, data.primaryFormat ||
                  'integer', '');
                if (reserveLabel(centerX, labelY, text)) {
                  valueLabels += labelAt(centerX, labelY, text, theme
                    .textSecondary);
                }
              });
            } else {
              const barWidth = Math.max(7, Math.min(34, spacing * 0.46 / Math.max(1,
                bars.length)));
              bars.forEach((item, barIndex) => {
                const itemColor = themedColor(item.color);
                const numeric = finiteValue(item.values?.[categoryIndex]);
                if (numeric === null) return;
                const value = numeric;
                const barHeight = Math.abs(scaleY(value) - zeroY);
                const x = centerX - (barWidth * bars.length) / 2 + barWidth *
                  barIndex;
                const y = Math.min(zeroY, scaleY(value));
                marks += barAt(x + 2, y, Math.max(3, barWidth - 4), barHeight,
                  itemColor);
                const barLabelY = value >= 0 ? Math.max(13, y - 7) : Math.min(
                  height - plot.bottom + 16, y + barHeight + 15);
                const barLabelText = numberText(value, item.format || data
                  .primaryFormat || 'integer', item.labelUnit !== undefined ? item
                  .labelUnit : item.unit || '');
                if (presentation.labels.visible && item.showBarLabels !== false &&
                  value !== 0 && reserveLabel(x + barWidth / 2, barLabelY,
                    barLabelText, 11)) {
                  valueLabels += labelAt(x + barWidth / 2, barLabelY, barLabelText,
                    theme.textSecondary, 11);
                }
              });
            }
          });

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
          // Изолированная точка остаётся видимой даже при выключенных маркерах.
          function marker(point, color, opacity = 1) {
            const center = `cx="${point.x.toFixed(1)}" cy="${point.y.toFixed(1)}"`;
            return `<circle ${center} r="3.2" fill="${theme.surface}" stroke="${esc(color)}" ` +
              `stroke-width="2.2" opacity="${opacity}" />`;
          }

          // Сравнимый период показан пунктиром независимо от цвета текущей серии.
          function lineSegment(segment, color, previous = false) {
            if (segment.length === 1) return marker(segment[0], color, previous ? 0.5 : 1);
            const points = segment.map(p => p.x.toFixed(1) + ',' + p.y.toFixed(1)).join(
              ' ');
            const stroke = previous ?
              'opacity="0.50" stroke-width="2.2" stroke-dasharray="6 5"' :
              'stroke-width="2.4"';
            return `<polyline fill="none" stroke="${esc(color)}" ${stroke} ` +
              `stroke-linecap="round" stroke-linejoin="round" points="${points}" />`;
          }

          const lineLabels = categories.map(() => []);
          lines.forEach(item => {
            const itemColor = themedColor(item.color);
            const comparisonColor = themedColor(item.comparisonColor || item.color);
            const scale = item.axis === 'right' ? secondaryScale : primaryScale;
            const segments = pointSegments(item.values || [], scale);
            const comparisonSegments = !item.comparisonEnabled || item
              .showComparisonLine === false ? [] :
              pointSegments(item.comparisonValues || [], scale);
            comparisonSegments.forEach(segment => {
              marks += lineSegment(segment, comparisonColor, true);
            });
            const singletons = new Set();
            segments.forEach(segment => {
              if (segment.length === 1) singletons.add(segment[0].index);
              marks += lineSegment(segment, itemColor);
            });
            const points = segments.flat();
            const pointLabelIndices = valueLabelIndexSet(item.values || []);
            const labelOffset = Number.isFinite(Number(item.labelOffsetY)) ? Number(item
              .labelOffsetY) : -9;
            points.forEach(point => {
              const priority = pointLabelIndices[point.index];
              if (!singletons.has(point.index) && item.showMarkers !== false &&
                (categories.length <= 60 || priority === 2)) {
                marks += marker(point, itemColor);
              }
              if (presentation.labels.visible && item.showPointLabels !== false &&
                priority) {
                const pointText = numberText(point.value, item.format || data
                  .primaryFormat || 'integer', item.labelUnit !== undefined ? item
                  .labelUnit : item.unit || '');
                lineLabels[point.index].push({
                  point,
                  text: pointText,
                  color: itemColor,
                  offset: labelOffset,
                  priority
                });
              }
            });
          });

          // Размещаем подписи по ординате, сохраняя порядок при пересечении линий.
          // Освобождаем место для крайних точек и экстремумов до остальных значений.
          const ranked = lineLabels.map(labels => ({
            labels,
            rank: labels.reduce((max, label) => Math.max(max, label.priority), 0)
          }));
          ranked.sort((a, b) => b.rank - a.rank).forEach(({
            labels
          }) => {
            labels.sort((a, b) => a.point.y - b.point.y);
            const bottom = plot.top + plotHeight + 3;
            let nextY = 13;
            const positions = labels.map(label => {
              const y = Math.max(nextY, label.point.y + label.offset);
              nextY = y + 15;
              return y;
            });
            // У нижнего края сдвигаем всю группу вверх на доступное расстояние.
            const shift = Math.min(Math.max(0, (positions[positions.length - 1] || 0) -
                bottom),
              Math.max(0, (positions[0] || 13) - 13));
            let previousY = -Infinity;
            labels.forEach((label, index) => {
              let y = Math.max(positions[index] - shift, previousY + 15);
              const lastY = Math.min(bottom, label.point.y + 25);
              if (y < label.point.y - 32) y = label.point.y - 32;
              while (y <= lastY && !reserveLabel(label.point.x, y, label.text)) y +=
                15;
              if (y > lastY) return;
              previousY = y;
              valueLabels += labelAt(label.point.x, y, label.text, label.color);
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
          const grain = String(data.grain || '');
          const xLabelIndices = {};
          let previousRight = -Infinity;
          const xLabels = categories.map((category, index) => {
            if (!showCategoryLabels) return '';
            const x = centerAt(index);
            const rawLabel = String(category);
            let label = rawLabel;
            if (/^\d{4}-\d{2}-\d{2}/.test(rawLabel)) {
              const yy = rawLabel.slice(2, 4),
                mm = rawLabel.slice(5, 7),
                dd = rawLabel.slice(8, 10);
              if (grain === 'year') label = rawLabel.slice(0, 4);
              else if (grain === 'quarter') label =
                `Q${Math.ceil(Number(mm) / 3)} · ${yy}`;
              else label = grain === 'month' ? `${mm}.${yy}` : `${dd}.${mm}.${yy}`;
            }
            // Крайние метки не должны выходить за область SVG.
            const available = Math.max(0, 2 * Math.min(x - 2, width - x - 2));
            const capacity = Math.floor(available / 7.2);
            if (capacity < 2) return '';
            if (label.length > capacity) label = label.slice(0, capacity - 1) + '…';
            const halfWidth = label.length * 7.2 / 2;
            if (x - halfWidth < previousRight + 6) return '';
            previousRight = x + halfWidth;
            xLabelIndices[index] = true;
            return `<text x="${x}" y="${height - 7}" text-anchor="middle" ` +
              `font-family="Inter,Arial,sans-serif" font-size="12" fill="${theme.textSecondary}">` +
              `<title>${esc(rawLabel)}</title>${esc(label)}</text>`;
          }).join('');
          const xAxisY = plot.top + plotHeight;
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
          function legendKey(name, color, previous = false) {
            const swatch = previous ? 'border-top:2px dashed' : 'border-top:3px solid';
            const style = 'display:flex;align-items:center;gap:7px;max-width:100%;' +
              'font-size:14px;line-height:18px;color:' + theme.textSecondary;
            return `<div style="${style}">` +
              `<span style="flex:0 0 14px;${swatch} ${esc(themedColor(color))}"></span>` +
              `<span style="overflow-wrap:anywhere">${esc(name)}</span></div>`;
          }
          const legend = series.map(item => {
            const primary = legendKey(item.name, item.color);
            const comparison = item.comparisonEnabled && item.comparisonLegendName ?
              legendKey(item.comparisonLegendName, item.comparisonColor || item.color,
                true) : '';
            return primary + comparison;
          }).join('');
          const hoverZones = categories.map((_category, index) => {
            const x = index === 0 ? plot.left : (centerAt(index - 1) + centerAt(
              index)) / 2;
            const right = index === categories.length - 1 ? plot.left + plotWidth : (
              centerAt(index) + centerAt(index + 1)) / 2;
            const zoneWidth = (right - x).toFixed(2);
            const zoneHeight = (plotHeight + plot.bottom).toFixed(2);
            return `<rect x="${x.toFixed(2)}" y="${plot.top}" width="${zoneWidth}" ` +
              `height="${zoneHeight}" fill="#FFFFFF" opacity="0.001" pointer-events="all" ` +
              `data-id="combo-bucket-${index}" />`;
          }).join('');

          const legendStyle = 'display:flex;flex-wrap:wrap;gap:6px 18px;flex:none';
          const bannerStyle = 'padding:7px 9px;border-radius:10px;font-size:12px;' +
            'background:var(--g-color-base-warning-light,#FFF4E5);' +
            'color:var(--g-color-text-warning,#9A6700);font-weight:700';
          const canvas =
            'display:block;width:100%;height:100%;min-width:0;overflow:hidden;' +
            'background:' + theme.background;
          return `
          ${header()}
          ${data.banner ? `<div style="${bannerStyle}">${esc(data.banner)}</div>` : ''}
          ${showLegend ? `<div style="${legendStyle}">${legend}</div>` : ''}
          <div style="width:100%;flex:1 1 auto;min-height:0;overflow:hidden;">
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
        const messages = dataMessages(presentation.locale === 'en');
        const empty = !data.categories?.length || !data.series.length;
        const status = messages[data.state] || (empty ? messages.no_data : '');
        const body = status ? `<div role="status">${status}</div>` : renderCombo();
        const style =
          'box-sizing:border-box;width:100%;height:100%;min-width:0;min-height:0;' +
          'padding:4px 6px;font-family:Inter,Arial,sans-serif;display:flex;' +
          'flex-direction:column;gap:6px;overflow:hidden;' +
          `background:${theme.background};color:${theme.text}`;
        return Editor.generateHtml(`<div style="${style}">${body}</div>`);
      }
    }),
    tooltip: {
      renderer: Editor.wrapFn({
        args: [chartData, presentation],
        fn: function(event, data, presentation) {
          const id = event.target?.getAttribute('data-id') || '';
          const en = presentation.locale === 'en';
          const tooltip = presentation.tooltip;
          const options = tooltip.comparison;
          const ink = 'var(--g-color-text-primary,#111827)';
          const muted = 'var(--g-color-text-secondary,#667085)';
          const hint = 'var(--g-color-text-hint,#98A2B3)';
          const border = 'var(--g-color-line-generic,#EAECF0)';

          // @include displayNumber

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
                ' · ' + year;
            }
            return raw.slice(8, 10) + '.' + month + '.' + year.slice(2);
          }

          // Диапазон из одной даты сводим к одной метке.
          function range(value) {
            const [start, end] = String(value || '').split(' — ');
            const pair = end && start !== end;
            const dates = pair ? formatDate(start, true) + '–' + formatDate(end, true) :
              formatDate(start, false);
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
            return escapeHtml(grain + ' · ' + dates);
          }

          // Цвет зависит от смысла изменения. При неизвестном направлении оставляем нейтральный.
          function change(current, previous, item) {
            if (current === null || previous === null || !options.relative_delta) return '';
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
            const text = (relative > 0 ? '+' : '') + displayNumber(relative, presentation,
              'percent');
            const label = en ? 'Change' : 'Изменение';
            return `<div style="margin-top:3px;font-size:11px;color:${color}">` +
              `${label} · ${escapeHtml(text)}</div>`;
          }

          // Единицы и точность в подсказке совпадают с подписями графика.
          function cell(label, value, item) {
            const format = item.format || data.primaryFormat || 'integer';
            const text = displayNumber(value, presentation, format, item.unit || '');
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
          // Одиночный ноль оставляем, в нескольких рядах учитываем и сравниваемое значение.
          function metricRow(item, index) {
            const current = observation(item.values[index]);
            const compare = item.comparisonEnabled && options.values;
            const previous = compare ? observation(item.comparisonValues?.[index]) : null;
            const skipZero = tooltip.hide_zero_multi && data.series.length > 1;
            if (tooltip.hide_null && current === null && previous === null) return '';
            if (skipZero && current === 0 && (previous === 0 || previous === null))
              return '';
            const layout = 'margin-top:4px;display:grid;gap:12px;grid-template-columns:' +
              (compare ? '1fr 1fr' : '1fr');
            const currentLabel = compare ? (en ? 'Current' : 'Текущий') : '';
            const previousLabel = en ? 'Previous' : 'Предыдущий';
            const tone = /^#[a-f0-9]{6}$/i.test(item.color) ? item.color : muted;
            return `<div style="padding-top:8px;margin-top:8px;border-top:1px solid ${border}">` +
              `<span style="color:${tone}">● </span>${escapeHtml(item.name)}` +
              `<div style="${layout}">` + cell(currentLabel, current, item) +
              (compare ? cell(previousLabel, previous, item) : '') +
              '</div>' + change(current, previous, item) + '</div>';
          }

          let body = '';
          if (id === 'chart-hint') {
            body = escapeHtml(data.subtitle);
          } else if (/^combo-bucket-\d+$/.test(id)) {
            const index = Number(id.slice('combo-bucket-'.length));
            if (index >= data.categories.length) return null;
            const current = data.currentRanges?.[index] || data.categories[index];
            const previous = data.comparisonRanges?.[index] || data.comparisonCategories?.[
              index
            ];
            const compare = options.dates && data.series.some(item => item
              .comparisonEnabled);
            body = range(current) + (compare && previous ? ' / ' + range(previous) : '') +
              data.series.map(item => metricRow(item, index)).join('');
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
