// Цвет ряда остается на метке. Мелкий текст получает оттенок основного текста темы.
function themeInk(accent, primary = 'var(--g-color-text-primary,#111827)', weight = 24) {
  return 'color-mix(in srgb,' + accent + ' ' + weight + '%,' + primary + ')';
}
