// При длинном списке сохраняем выбранные коды и соседние фильтры. Ошибки источника не скрываем.
module.exports = function selectorGroup(data, definitions, config) {
  const limited = data.state === 'incomplete' && data.coverage?.complete === false &&
    data.coverage.reason === 'source_row_limit';
  if (!Array.isArray(data.rows) || (!limited && data.state && !['ready', 'no_data'].includes(data
      .state))) {
    throw new Error('Check selector rows');
  }
  const params = Editor.getParams();
  const settings = config.selector;
  const en = config.locale === 'en';
  const limit = 200;
  // Поля диапазона передают две независимые границы. Для списка код и подпись могут отличаться.
  const controls = definitions.map(spec => {
    const common = {
      type: spec.type,
      label: settings.show_title === false ? '' : spec.label,
      labelPlacement: settings.title_placement,
      updateOnChange: !settings.apply
    };
    if (spec.type === 'range-datepicker') return {
      ...common,
      paramFrom: spec.name,
      paramTo: spec.param_to
    };
    const items = new Map();
    const values = spec.options || data.rows.map(row => {
      if (!Object.prototype.hasOwnProperty.call(row, spec.field)) {
        throw new Error('Missing selector field: ' + spec.field);
      }
      return {
        title: row[spec.title_field || spec.field],
        value: row[spec.field]
      };
    });
    for (const choice of values) {
      const raw = typeof choice === 'string' ? choice : choice.value;
      if (raw == null || raw === '') continue;
      const label = typeof choice === 'string' ? choice : choice.title;
      if (label == null) throw new Error('Missing selector label');
      items.set(String(raw), String(label));
    }
    const current = params[spec.name] ?? spec.default ?? [];
    const selection = Array.isArray(current) ? current : [current];
    const visible = new Map();
    for (const code of selection) {
      if (code == null || code === '') continue;
      const value = String(code);
      visible.set(value, items.get(value) || value);
    }
    for (const [value, title] of items) {
      if (visible.size >= limit) break;
      visible.set(value, title);
    }
    const partial = (limited && !spec.options) || items.size > limit ||
      Array.from(items.keys()).some(k => !visible.has(k));
    const hint = en ? 'Limited list. Narrow the filters' : 'Неполный список. Уточните отбор';
    return {
      ...common,
      param: spec.name,
      multiselect: Boolean(spec.multiple),
      searchable: true,
      required: !settings.clear,
      label: partial ? [common.label, hint].filter(Boolean).join('. ') : common.label,
      content: Array.from(visible, ([value, title]) => ({
        title,
        value
      }))
    };
  });
  if (settings.apply) controls.push({
    type: 'button',
    label: en ? 'Apply' : 'Применить',
    updateOnChange: true,
    onClick: {
      action: 'setParams',
      mode: 'merge',
      args: {}
    }
  });
  if (settings.reset) controls.push({
    type: 'button',
    label: en ? 'Reset' : 'Сбросить',
    onClick: {
      action: 'setInitialParams'
    }
  });
  return {
    controls
  };
};
