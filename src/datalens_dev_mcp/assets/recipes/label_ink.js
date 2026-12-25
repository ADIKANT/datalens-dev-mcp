// На непрозрачной заливке выбираем более контрастный из черного и белого.
function labelInk(color) {
  const linear = [1, 3, 5].map(i => {
    const c = parseInt(color.slice(i, i + 2), 16) / 255;
    return c <= .04045 ? c / 12.92 : Math.pow((c + .055) / 1.055, 2.4);
  });
  const y = .2126 * linear[0] + .7152 * linear[1] + .0722 * linear[2] + .05;
  return y / .05 >= 1.05 / y ? '#000000' : '#FFFFFF';
}
