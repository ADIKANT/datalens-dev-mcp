// Если сокращение скрыло разницу, возвращаем только нужные знаки в пределах точности меры.
function distinctAmounts(values, options, format, unit, suffix) {
  const changed = new Map();
  const limit = displayPrecision(options, format, unit);
  if (!limit || format === 'percent' || format === 'fraction' || unit === '%' ||
    !(options.labels?.compact_millions || options.labels?.compact_volume)) return changed;
  const buckets = new Map();
  for (const n of new Set(values)) {
    if (!Number.isFinite(n)) continue;
    const full = displayNumber(n, options, format, suffix);
    const text = compactAmount(n, options, format, unit, suffix, full);
    if (text === full) continue;
    if (!buckets.has(text)) buckets.set(text, []);
    buckets.get(text).push(n);
  }
  for (const group of buckets.values()) {
    if (group.length < 2) continue;
    for (let d = 1; d <= limit; d++) {
      const labels = group.map(n => displayNumber(n, options, format, suffix, d));
      if (new Set(labels).size < group.length && d < limit) continue;
      group.forEach((n, i) => changed.set(n, labels[i]));
      break;
    }
  }
  return changed;
}
