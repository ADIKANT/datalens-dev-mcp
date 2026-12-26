// Форматируем только пояснения. Значения, единицы и названия остаются исходными.
function hintText(value) {
  if (typeof value !== 'string' || !value.includes('.')) return value;
  const unit = /^(?:__ABBREVIATIONS__)$/i;
  const lines = value.split('\n');
  let fenced = false;
  return lines.map((line, index) => {
    if (/^\s*(?:```|~~~)/.test(line)) {
      fenced = !fenced;
      return line;
    }
    if (fenced || lines[index + 1]?.trim()) return line;
    const text = line.trimEnd();
    // В JavaScript граница слова не учитывает кириллицу.
    const last = text.match(/(?:^|[^\wа-я\u0451])([a-zа-я]+|[a-z]\.[a-z])\.$/i);
    if (!text.endsWith('.') || text.endsWith('..') || text.includes('://') ||
      (last && unit.test(last[1])) ||
      /^(?:    |\t)/.test(text)) return line;
    return text.slice(0, -1) + line.slice(text.length);
  }).join('\n');
}
