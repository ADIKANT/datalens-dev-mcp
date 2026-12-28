// Объединяем только списки дат и календарных номеров из одной таблицы.
// Сначала удаляем повторы. Сортировка строк и лимит остаются у каждого списка.
function dlCalendarOptions(parts, allowed) {
  const original = () => parts.join(' UNION ALL ');
  if (parts.length < 2 || parts.length > 32) return original();
  const branch = new RegExp("^\\(SELECT '([\\w .-]+)' AS dim, toString\\((.+)\\) AS val " +
    'FROM ([\\w.]+) WHERE isNotNull\\(\\2\\) GROUP BY val ORDER BY val LIMIT ([1-9]\\d{0,5})\\)$');
  let table;
  const arrays = [];
  for (const sql of parts) {
    const m = typeof sql === 'string' && sql.length <= 1024 && branch.exec(sql);
    if (!m || (table && m[3] !== table)) return original();
    const [, name, expr, from, limit] = m;
    table = from;
    const field = /^\x60([A-Za-z_]\w*)\x60$/.exec(expr);
    const calendar = /^(toISOWeek|toDayOfWeek)\((YYYYMMDDToDate\(toUInt32\([A-Za-z_]\w*\)\))\)$/
      .exec(expr);
    const columns = allowed.find(row => row[0] === table);
    if (!columns || (!calendar && !(field && columns[1].includes(field[1])))) {
      return original();
    }
    // Для недели и дня недели собираем один набор уникальных дат.
    const date = calendar ? calendar[2] : expr;
    const values = 'groupUniqArrayIf(assumeNotNull(' + date + '), isNotNull(' + date + '))';
    const element = calendar ? calendar[1] + '(x)' : 'x';
    const labels = 'arrayMap(x -> toString(' + element + '), ' + values + ')';
    const strings = 'arraySort(' + (calendar ? 'arrayDistinct(' + labels + ')' : labels) + ')';
    arrays.push("arrayMap(v -> tuple('" + name + "', v), arraySlice(" + strings + ', 1, ' + limit +
      '))');
  }
  return '(SELECT tupleElement(pair, 1) AS dim, tupleElement(pair, 2) AS val ' +
    'FROM (SELECT arrayJoin(arrayConcat(' + arrays.join(', ') + ')) AS pair FROM ' + table + '))';
}
