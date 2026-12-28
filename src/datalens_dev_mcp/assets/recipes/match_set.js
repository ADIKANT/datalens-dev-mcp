// У справочника одна строка на ключ. Если нужен только признак попадания
// в выбранную группу, достаточно проверить ключ в наборе этой группы.
function dlMatchSet(sql, rule) {
  if (typeof sql !== 'string' || sql.length > 65536 || /;|--|\/\*|#|\\/.test(sql) ||
    !sql.endsWith(' SETTINGS join_use_nulls=1, prefer_column_name_to_alias=1')) return sql;
  const sections = sql.split('\nFROM (\nWITH ');
  if (sections.length !== 2) return sql;
  const parts = sections[1].split('\n)\nWHERE ');
  if (parts.length !== 2 || /\b(?:UNION|EXCEPT|INTERSECT|ARRAY JOIN|DISTINCT|QUALIFY|COLUMNS)\b/i
    .test(sql))
    return sql;
  const {
    label,
    alias,
    definition,
    base,
    join,
    expression,
    key,
    valueColumn,
    lookup,
    left
  } = rule;
  const from = '\nFROM ' + base + ' LEFT JOIN ' + join + '\nWHERE ';
  const project = expression + ' AS \x60' + label + '\x60';
  const inside = parts[0].split('\nSELECT ');
  if (inside.length !== 2 || !inside[0].endsWith(',\n' + definition) ||
    inside[0].includes(' JOIN ') || !inside[1].includes(from) ||
    inside[1].split(project).length !== 2 || inside[1].split(from).length !== 2) return sql;
  const rest = inside[0].slice(0, -definition.length) + '\n' +
    inside[1].replace(from, '\n').replace(project, '');
  // Оба столбца справочника могут использоваться без префикса. Отбор
  // по псевдониму вычисленного поля также должен видеть исходные метки.
  const retained = [alias, key, valueColumn, label].join('|');
  if (new RegExp('\\b(?:' + retained + ')\\b', 'i').test(rest) ||
    /\b(?:JOIN|GROUP|HAVING|ORDER|LIMIT|OFFSET|SAMPLE|OVER|SELECT)\b|\*/i.test(rest.replace(
      /\x60[^\x60]*\x60/g, ' '))) return sql;
  const outer = sections[0] + '\n' + parts[1];
  const value = "(unhex\\('(?:[0-9A-Fa-f]{2}){1,2048}'\\))";
  const flag = new RegExp('\\bif\\(' + label + '=' + value + ',' + label +
    ",''\\) AS ([A-Za-z_]\\w*)(?=,|$)");
  const use = flag.exec(sections[0]);
  let header = sections[0];
  let target;
  if (use && !new RegExp('\\b' + label + '\\b').test(outer.replace(use[0], '')) &&
    !sections[0].includes('*')) {
    target = use[1];
    header = header.replace(use[0], () => label + ' AS ' + use[2]);
  } else {
    // Сохраняем исходное условие. Другие группы допустимо заменить
    // пустой строкой только при обязательном отборе по этому значению.
    const where = parts[1].split('\nGROUP BY ');
    if (where.length !== 2 || /\b(?:OR|XOR|CASE|SELECT|BETWEEN)\b|\n/i.test(where[0])) return sql;
    const last = new RegExp(' AND \\(' + label + '=' + value + '\\)$').exec(where[0]);
    if (!last) return sql;
    target = last[1];
  }
  const keys = 'SELECT ' + alias + '.' + key + ' FROM ' + lookup + ' AS ' + alias +
    ' WHERE isNotNull(' + alias + '.' + key + ') AND ' + expression + '=' + target;
  const selected = 'if(isNotNull(' + left + ') AND ' + left + ' IN (' + keys + '),' + target +
    ",'')";
  const updated = inside[1].replace(from, () => '\nFROM ' + base + '\nWHERE ')
    .replace(project, () => selected + ' AS \x60' + label + '\x60');
  return header + '\nFROM (\nWITH ' + inside[0] + '\nSELECT ' + updated + '\n)\nWHERE ' + parts[1];
}
