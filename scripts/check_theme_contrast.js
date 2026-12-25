// Synthetic fixtures only. Use the browser's CSS parser for theme variables,
// color-mix and opacity. This checks painted text, not an entire accessibility audit.
() => {
  const cache = new Map();
  const ctx = document.createElement('canvas').getContext('2d', {willReadFrequently: true});
  function sample(color) {
    if (!cache.has(color)) {
      ctx.clearRect(0, 0, 1, 1);
      ctx.fillStyle = color;
      ctx.fillRect(0, 0, 1, 1);
      cache.set(color, [...ctx.getImageData(0, 0, 1, 1).data]);
    }
    return cache.get(color);
  }
  const mix = (fg, bg, alpha = 1) =>
    bg.map((v, i) => v + (fg[i] - v) * alpha * fg[3] / 255);
  const lum = rgb => .05 + rgb.map(v => v / 255)
    .map(x => x <= .04045 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4)
    .reduce((sum, n, i) => sum + n * [.2126, .7152, .0722][i], 0);

  function inspect(root) {
    const backgrounds = new Map();
    function background(el) {
      if (!el) return [255, 255, 255];
      if (!backgrounds.has(el)) {
        let base = mix(sample(getComputedStyle(el).backgroundColor), background(el.parentElement));
        // A matrix draws the status tint as a sibling beneath its label.
        const tint = el.firstElementChild;
        if (tint?.getAttribute('aria-hidden') === 'true' && getComputedStyle(tint).position === 'absolute') {
          base = mix(sample(getComputedStyle(tint).backgroundColor), base);
        }
        backgrounds.set(el, base);
      }
      return backgrounds.get(el);
    }

    const stats = {labels: 0, marks: 0, failures: []};
    const nodes = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    while (nodes.nextNode()) {
      const n = nodes.currentNode, el = n.parentElement;
      if (!n.textContent.trim() || el.closest('style,title,desc,defs,script,[aria-hidden=true]')) continue;
      const r = el.getBoundingClientRect(), css = getComputedStyle(el);
      if (!r.width || !r.height || css.visibility !== 'visible') continue;
      let back = background(el);
      const svg = el.ownerSVGElement;
      if (svg) {
        const x = r.left + r.width / 2, y = r.top + r.height / 2;
        if (css.stroke !== 'none' && css.paintOrder.startsWith('stroke') && parseFloat(css.strokeWidth) >= 2) {
          back = mix(sample(css.stroke), back);
        } else {
          for (const rect of svg.querySelectorAll('rect')) {
            if (!(rect.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING)) continue;
            const t = rect.getBoundingClientRect();
            if (x < t.left || x > t.right || y < t.top || y > t.bottom) continue;
            const bar = getComputedStyle(rect);
            if (bar.fill !== 'none') back = mix(sample(bar.fill), back, +bar.fillOpacity * +bar.opacity);
          }
        }
      }
      const fg = sample(svg ? css.fill : css.color);
      let ink = mix(fg, back, svg ? +css.fillOpacity : 1);
      // Opacity composites the group, including any backing behind the glyph.
      for (let p = el; p; p = p.parentElement) {
        const alpha = +getComputedStyle(p).opacity;
        if (alpha === 1) continue;
        const under = background(p.parentElement);
        ink = mix([...ink, 255], under, alpha);
        back = mix([...back, 255], under, alpha);
      }
      const ratio = Math.max(lum(ink), lum(back)) / Math.min(lum(ink), lum(back));
      const size = parseFloat(css.fontSize), bold = Number(css.fontWeight) >= 700;
      const dot = n.textContent.trim() === '●';
      const threshold = dot || size >= 24 || (bold && size >= 14 * 96 / 72) ? 3 : 4.5;
      stats[dot ? 'marks' : 'labels']++;
      if (ratio < threshold) {
        stats.failures.push({key: el.closest('section')?.id, text: n.textContent.slice(0, 16),
          ratio, threshold, ink: ink.map(Math.round), back: back.map(Math.round)});
      }
    }
    return stats;
  }
  window.themeCheck = inspect;
  window.inspectTables = sources => {
    const shell = document.createElement('section');
    document.body.append(shell);
    shell.style.color = 'var(--g-color-text-primary)';
    const control = document.createElement('div');
    control.style.cssText = 'background:white;color:#777;font:14px Arial';
    control.innerHTML = '<span>small</span><span style="font-size:24px">large</span>' +
      '<span style="opacity:.2"><b style="color:black">faded</b></span>';
    shell.append(control);
    const known = inspect(shell);
    if (known.labels !== 3 || known.failures.map(x => x.text).join() !== 'small,faded') {
      throw Error('The reference labels must distinguish small, large and translucent text');
    }
    control.remove();
    let bars = 0, tables = 0;
    for (const source of Object.values(sources)) {
      const module = {};
      Function('module', 'Editor', source)(module, {setRawData: () => {}});
      const {head, rows, footer} = module.exports;
      if (!rows.length) throw Error('Empty table fixture');
      tables++;
      // Apply the generated cell style to both ends of the bar, including a negative delta.
      for (const cell of [...head, ...[...rows, ...footer].flatMap(row => row.cells)]) {
        const el = document.createElement('div');
        Object.assign(el.style, cell.css);
        el.textContent = cell.formattedValue ?? cell.value ?? cell.name;
        shell.append(el);
        if (cell.barColor) {
          const bar = el.cloneNode(true);
          bar.style.backgroundColor = cell.barColor;
          shell.append(bar);
          bars++;
        }
      }
    }
    const result = inspect(shell);
    shell.remove();
    return {...result, tables, bars};
  };
  window.inspectTip = html => {
    const pop = document.createElement('div');
    pop.style.cssText = 'position:fixed;top:0;left:0;pointer-events:none;background:var(--g-color-base-float)';
    pop.innerHTML = html;
    document.body.append(pop);
    const stats = inspect(pop);
    // A positive change must stay greener than red after blending, and vice versa.
    stats.changes = [...pop.querySelectorAll('strong')].slice(1).map(el => {
      const [r, g] = sample(getComputedStyle(el).color);
      return [el.textContent[0], Math.sign(g - r)];
    });
    pop.remove();
    return stats;
  };
}
