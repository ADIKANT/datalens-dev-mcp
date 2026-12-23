// Причина отсутствия результата приходит от источника. По пустому массиву ее не угадываем.
function dataMessages(english, coverage) {
  const result = Object.create(null);
  const pairs = {
    loading: ['Загрузка…', 'Loading…'],
    error: ['Данные недоступны', 'Data unavailable'],
    no_data: ['Нет данных', 'No data'],
    invalid: ['Размеры таблицы не совпадают', 'Invalid heatmap dimensions'],
    incomplete: ['Неполные данные', 'Incomplete data'],
    totals: ['Нужны итоги, рассчитанные в источнике', 'Source-computed totals required'],
    source_missing: ['Источник отсутствует', 'Source missing'],
    permission_denied: ['Нет доступа к источнику', 'Source access denied'],
    source_empty: ['Источник пуст', 'Empty source'],
    stale: ['Данные устарели', 'Stale data'],
    extract_stale: ['Экстракт отстает', 'Extract behind published data'],
    missing_fields: ['Недостаточно полей для расчета', 'Missing fields for calculation'],
    limit_exceeded: ['Превышен лимит данных', 'Data limit exceeded'],
    unsupported_version: ['Версия API не позволяет проверить данные', 'Cannot verify on this API']
  };
  for (const key of Object.keys(pairs)) result[key] = pairs[key][english ? 1 : 0];
  if (coverage?.complete === false && coverage.reason === 'source_row_limit') {
    result.incomplete = english ? 'Row limit reached. Narrow the filters.' :
      'Лимит строк достигнут. Сузьте отбор.';
  }
  return result;
}
