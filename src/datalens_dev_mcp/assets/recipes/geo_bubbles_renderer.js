// Координаты описывают положение объекта, площадь круга и цвет отвечают за разные меры.
module.exports = function geoBubbles(data, presentation) {
  // @include dataMessages
  // @include displayNumber
  // @include hintText
  const en = presentation.locale === 'en';
  const rows = data.rows || [];
  const [low, high] = data.thresholds || [];
  const unit = data.unit ?? '%';
  const direction = data.direction === 'lower_is_better' ? -1 : 1;
  const tones = ['#D43A56', '#CB8210', '#009D8A'];
  if (direction < 0) tones.reverse();
  // В темной теме одни и те же цвета должны различаться в легенде и на поле.
  const palette = tones.map(tone =>
    'color-mix(in srgb,' + tone + ' 76%,var(--g-color-text-primary,#18283C))');
  if (![low, high].every(Number.isFinite) || low >= high) {
    throw new Error('Expected two increasing geographic thresholds');
  }
  // Не подставляем нулевые координаты для пропусков в справочнике.
  const located = row => Number.isFinite(row.lat) && Math.abs(row.lat) <= 90 &&
    Number.isFinite(row.lon) && Math.abs(row.lon) <= 180 && Number.isFinite(row.size) && row
    .size > 0;
  // Сохраняем единицы при округлении величины на отметке.
  const label = n => displayNumber(n, presentation, 'decimal1', unit, Number.isInteger(n) ? 0 :
    1);
  const coordinate = n => displayNumber(n, presentation, 'decimal2').replace(/^-/, '−') + '°';
  const points = rows.filter(located).map(row => ({
    label: row.label,
    lat: row.lat,
    lon: row.lon,
    size: row.size,
    key: row.key,
    text: label(row.value),
    tone: !Number.isFinite(row.value) ? '#788497' : palette[row.value < low ? 0 : row
      .value < high ? 1 : 2]
  }));
  const names = en ? ['Latitude', 'Longitude'] : ['Широта', 'Долгота'];
  // Координаты доступны в подсказке, даже когда имя не помещается возле круга.
  const details = points.map(row => [
    [data.metric, row.text],
    [data.sizeLabel, displayNumber(row.size, presentation, 'decimal1')],
    [names[0], coordinate(row.lat)],
    [names[1], coordinate(row.lon)]
  ]);
  const scale = [(en ? 'Below ' : 'Ниже ') + label(low),
    (en ? 'From ' : 'От ') + label(low) + (en ? ' to ' : ' до ') + label(high),
    (en ? 'From ' : 'От ') + label(high)
  ];
  const status = dataMessages(en, data.coverage);
  const notice = status[data.state] || (!rows.length ? status.no_data : !points.length ?
    (en ? 'No coordinates with a positive size' : 'Нет координат с положительным объемом') : '');
  const skip = rows.length - points.length;
  const model = {
    en,
    points,
    notice,
    scale,
    palette,
    skip,
    metric: data.metric,
    caption: hintText(data.caption),
    sizeLabel: data.sizeLabel,
    visible: presentation.labels.visible,
    interactive: Boolean(data.action)
  };
  const chart = {
    render: Editor.wrapFn({
      args: [model],
      fn: function(options, model) {
        // @include displayNumber
        const {
          points,
          en
        } = model;
        // Передаем подписи в HTML как текст.
        const esc = value => String(value ?? '').replace(/&/g, '&amp;').replace(/</g,
            '&lt;')
          .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
        const ink = 'var(--g-color-text-primary,#18283C)';
        const muted = '__SECONDARY_INK__';
        const line = 'var(--g-color-line-generic,#D9E1E8)';
        const base = 'var(--g-color-base-background,#FFFFFF)';
        const outer =
          'box-sizing:border-box;width:100%;height:100%;overflow:auto;padding:6px 12px;' +
          'font:13px/1.4 Inter,Arial,sans-serif;color:' + ink;
        if (model.notice) return Editor.generateHtml('<div role="status" style="' +
          outer + '">' +
          esc(model.notice) + '</div>');
        const width = Math.max(310, (Number(options.width) || 640) - 34);
        const height = Math.max(260, (Number(options.height) || 390) - (width < 610 ?
          132 : 106));
        const plot = {
          left: 62,
          right: width - 14,
          top: 12,
          bottom: height - 54
        };
        const w = plot.right - plot.left,
          h = plot.bottom - plot.top;
        // Границы поля учитывают диаметр меток и место для подписи.
        function axis(key, extent, pad, limit) {
          const values = points.map(row => row[key]);
          const a = Math.min(...values),
            b = Math.max(...values);
          const extra = Math.max(.5, (b - a) * pad / Math.max(1, extent - 2 * pad));
          const min = Math.max(-limit, a - extra),
            max = Math.min(limit, b + extra);
          return {
            min,
            max,
            position: n => (n - min) / (max - min) * extent
          };
        }
        const xAxis = axis('lon', w, 52, 180);
        const yAxis = axis('lat', h, 40, 90);
        const x = p => plot.left + xAxis.position(p.lon);
        const y = p => plot.bottom - yAxis.position(p.lat);
        const largest = Math.max(...points.map(row => row.size));
        // Корень из отношения объемов задает радиус, поэтому площадь пропорциональна объему.
        const r = p => 17 * Math.sqrt(p.size / largest);
        let svg = '';
        // Округляем подписи делений, координаты точек сохраняем без изменений.
        function ticks(axis, n, vertical) {
          for (let i = 0; i < n; i++) {
            const t = (i + .5) / n;
            const v = axis.min + (axis.max - axis.min) * t;
            const text = displayNumber(v, {
              locale: en ? 'en' : 'ru'
            }, 'decimal1').replace(/^-/, '−') + '°';
            const a = vertical ? plot.left : plot.left + t * w;
            const b = vertical ? plot.bottom - t * h : plot.bottom;
            svg += '<line x1="' + a + '" y1="' + b + '" x2="' + (vertical ? plot.right :
                a) +
              '" y2="' + (vertical ? b : plot.top) + '" stroke="' + line +
              '" stroke-dasharray="4 3"/>';
            svg += '<text x="' + (vertical ? a - 9 : a) + '" y="' + (vertical ? b + 4 :
                b + 19) +
              '" text-anchor="' + (vertical ? 'end' : 'middle') + '" fill="' + muted +
              '" font-size="13">' + esc(text) + '</text>';
          }
        }
        ticks(xAxis, Math.max(2, Math.min(7, Math.floor(w / 92))), false);
        ticks(yAxis, Math.max(2, Math.min(5, Math.floor(h / 64))), true);
        svg += '<text x="' + (plot.left + w / 2) + '" y="' + (height - 7) +
          '" text-anchor="middle" fill="' + ink + '" font-size="14" font-weight="600">' +
          (en ? 'Longitude in degrees, east →' : 'Долгота в градусах, на восток →') +
          '</text>';
        const occupied = points.map(p => [x(p) - r(p), y(p) - r(p), x(p) + r(p), y(p) + r(
          p)]);
        // Отдаем приоритет крупным объектам. При нехватке места подпись доступна в подсказке.
        const order = points.map((p, i) => ({
          p,
          i
        })).sort((a, b) => b.p.size - a.p.size);
        const cursor = model.interactive ? 'pointer' : 'help';
        for (const {
            p,
            i
          }
          of order) {
          svg += '<circle data-id="datum-' + i + '" cx="' + x(p) + '" cy="' + y(p) +
            '" r="' +
            r(p) + '" stroke="' + base + '" stroke-width="1.5" fill="' + p.tone +
            '" style="cursor:' + cursor + '"/>';
        }
        if (model.visible)
          for (const {
              p,
              i
            }
            of order.slice(0, 150)) {
            const half = Math.max(23, String(p.label).length * 3.9, p.text.length * 4);
            const center = Math.max(plot.left + half, Math.min(plot.right - half, x(p)));
            for (const top of [y(p) + r(p) + 3, y(p) - r(p) - 39]) {
              const a = center - half,
                b = center + half;
              if (a < plot.left || b > plot.right || top < 0 || top + 35 > plot.bottom ||
                occupied.some(box => a < box[2] && b > box[0] && top < box[3] && top +
                  35 > box[1])) continue;
              occupied.push([a, top, b, top + 35]);
              const attr = ' data-id="datum-' + i + '" text-anchor="middle" fill="' +
                ink +
                '" x="' + center + '" style="cursor:' + cursor + '" font-size="13"';
              svg += '<rect x="' + a + '" y="' + top + '" width="' + (2 * half) +
                '" height="35" fill="' + base + '"/><text' + attr + ' y="' + (top + 13) +
                '">' +
                esc(p.label) + '</text><text' + attr + ' y="' + (top + 29) +
                '" font-weight="650">' + esc(p.text) + '</text>';
              break;
            }
          }
        const legend = model.scale.map((name, i) => '<span style="white-space:nowrap">' +
          '<span style="color:' + model.palette[i] + '">● </span>' + esc(name) +
          '</span>').join('');
        const meaning = model.caption || (en ? 'Area shows ' :
            'Площадь круга показывает ') +
          model.sizeLabel + (en ? ', color shows ' : ', цвет показывает ') + model.metric;
        return Editor.generateHtml('<div style="' + outer + '"><div>' + esc(meaning) +
          '</div>' +
          '<div style="display:flex;flex-wrap:wrap;gap:5px 16px;margin:6px 0 10px">' +
          legend +
          (model.skip ? '<span>' + (en ? 'Not plotted ' : 'Без отметки на графике ') +
            model.skip + '</span>' : '') +
          '</div><strong style="font-size:14px">' +
          (en ? 'Latitude in degrees, north ↑' : 'Широта в градусах, на север ↑') +
          '</strong><svg style="display:block" width="' + width + '" height="' +
          height +
          '" viewBox="0 0 ' + width + ' ' + height + '">' + svg + '</svg></div>');
      }
    }),
    tooltip: {
      renderer: Editor.wrapFn({
        args: [points.map(p => p.label), details],
        fn: function(event, labels, details) {
          // @include detailTip
          const hit = /^datum-(\d+)$/.exec(event.target?.getAttribute('data-id'));
          const i = hit ? Number(hit[1]) : -1;
          return details[i] ? detailTip(labels[i], '', details[i]) : null;
        }
      })
    }
  };
  if (data.action) {
    const params = Editor.getParams() || {};
    const selected = (params[data.action] || [])[0] || '';
    const token = JSON.stringify([params, data.action]);
    chart.events = {
      click: Editor.wrapFn({
        args: [points.map(p => p.key), data.action, selected, token],
        fn: function(event, keys, action, selected, token) {
          const hit = /^datum-(\d+)$/.exec(event.target?.getAttribute('data-id'));
          const key = hit && keys[Number(hit[1])];
          if (!key) return;
          const state = typeof Chart === 'undefined' ? {} : Chart.getState?.() || {};
          const previous = state.locationToken === token ? state.selectedKey : selected;
          const next = previous === key ? '' : key;
          const change = {
            [action]: next ? [next] : []
          };
          if (typeof Chart !== 'undefined' && Chart.updateActionParams) Chart
            .updateActionParams(change);
          else Editor.updateActionParams(change);
          if (typeof Chart !== 'undefined' && Chart.setState) {
            Chart.setState({
              ...state,
              locationToken: token,
              selectedKey: next
            });
          }
        }
      })
    };
  }
  return chart;
};
