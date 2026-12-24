// Одна сетка для всех строк. Короткие названия оставляют место шкале.
function barColumns(labels, amounts, reserved = 0) {
  // Длинную фразу переносим, не сужая соседние полосы до нуля.
  const longest = values => values.reduce((max, value) =>
    Math.max(max, String(value).length), 0);
  const value = Math.max(48, longest(amounts) * 8 + 5);
  const room = Math.max(230, width) - value - reserved - 24;
  const preferred = longest(labels) * 7.5 + 6;
  const title = Math.ceil(Math.max(32, Math.min(preferred, width * 0.36, room - 65)));
  return {
    track: Math.max(65, room - title),
    grid: title + 'px minmax(65px,1fr) ' + value + 'px'
  };
}
