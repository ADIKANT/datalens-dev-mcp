// Близкие оттенки плохо различимы у соседних столбцов и в точке пересечения линий.
function nearSwatch(a, b) {
  return [1, 3, 5].every(i =>
    Math.abs(parseInt(a.slice(i, i + 2), 16) - parseInt(b.slice(i, i + 2), 16)) < 36);
}
// Сначала закрепляем цвета общего справочника, затем распределяем свободные оттенки.
// Порядок строк запроса не влияет на цвет. Для одинаковых цветов при разных отборах
// передайте общий план с полным списком категорий.
function seriesColors(plan, keys, reserved = []) {
  const dimension = plan.series_dimension;
  const known = (dimension ? plan.dimensions[dimension] : plan.measures) || {};
  // Зеленый и красный оставляем для оценки результата относительно цели.
  const palette = __SERIES_PALETTE__;
  const colors = new Map(Object.entries(known));
  const signals = Object.values({
    ...__SIGNAL_COLORS__,
    ...plan.signals
  }).map(v => v.toUpperCase());
  const fallback = palette.filter(v => !signals.includes(v));
  const used = new Set([...colors.values(), ...signals, ...reserved].map(v => String(v)
    .toUpperCase()));
  for (const key of Array.from(new Set(keys.map(String))).sort()) {
    if (colors.has(key)) continue;
    let slot = 0;
    for (const c of key) slot = (Math.imul(31, slot) + c.codePointAt(0)) >>> 0;
    let first;
    for (let i = 0; i < palette.length; i++) {
      const candidate = palette[(slot + i * 5) % palette.length];
      if (used.has(candidate)) continue;
      first = first || candidate;
      if (Array.from(used).some(other => nearSwatch(candidate, other))) continue;
      first = candidate;
      break;
    }
    const selected = first || fallback[slot % fallback.length];
    colors.set(key, selected);
    used.add(selected);
  }
  return key => colors.get(String(key)) || palette[0];
}
