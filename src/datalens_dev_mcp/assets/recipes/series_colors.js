// Сначала закрепляем цвета общего справочника, затем распределяем свободные оттенки.
// Порядок строк запроса не влияет на цвет. Для одинаковых цветов при разных отборах
// передайте общий план с полным списком категорий.
function seriesColors(plan, keys) {
  const dimension = plan.series_dimension;
  const known = (dimension ? plan.dimensions[dimension] : plan.measures) || {};
  // Зеленый и красный оставляем для оценки результата относительно цели.
  const palette = ['#2866B2', '#7554AB', '#128197', '#DD922A', '#A64F99', '#46A4BE',
    '#6666C2', '#5799DF', '#A482D3', '#235078', '#D174A9', '#58677F'
  ];
  const colors = new Map(Object.entries(known));
  const assigned = [...colors.values(), ...Object.values(plan.signals || {})];
  const used = new Set(assigned.map(v => String(v).toUpperCase()));
  for (const key of Array.from(new Set(keys.map(String))).sort()) {
    if (colors.has(key)) continue;
    let slot = 0;
    for (const c of key) slot = (Math.imul(31, slot) + c.charCodeAt(0)) >>> 0;
    for (let i = 0; i < palette.length; i++) {
      const candidate = palette[(slot + i * 5) % palette.length];
      if (used.has(candidate)) continue;
      colors.set(key, candidate);
      used.add(candidate);
      break;
    }
    if (!colors.has(key)) colors.set(key, palette[slot % palette.length]);
  }
  return key => colors.get(String(key)) || palette[0];
}
