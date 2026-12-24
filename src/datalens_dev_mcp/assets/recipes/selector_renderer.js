// Значение принадлежит параметру. При очистке фильтр можно снять без сброса соседних полей.
module.exports = function renderSelector(options, config) {
  const selector = config.selector;
  const en = config.locale === 'en';
  const label = selector.show_title === false ? '' : config.visible_title.text;
  const common = {
    param: selector.param_name,
    updateOnChange: !selector.apply,
    label: label || ''
  };

  // Двоичный параметр DataLens хранит строки true и false. Для списка сохраняем все ключи.
  const control = selector.type === 'switch' ? {
    ...common,
    type: 'switch'
  } : {
    ...common,
    type: 'select',
    labelPlacement: selector.title_placement || 'left',
    content: options.map(option => ({
      title: option.title,
      value: option.value
    })),
    multiselect: selector.mode === 'multi',
    searchable: selector.searchable !== false,
    required: !selector.clear,
    // Кнопки получают свою ширину от DataLens. Остаток распределяет сам контейнер.
    ...(!selector.apply && !selector.reset ? {
      width: '99%'
    } : {})
  };
  const controls = [control];
  if (selector.apply) {
    controls.push({
      type: 'button',
      label: en ? 'Apply' : 'Применить',
      updateOnChange: true,
      onClick: {
        action: 'setParams',
        mode: 'merge',
        args: {}
      }
    });
  }
  if (selector.reset) {
    controls.push({
      type: 'button',
      label: en ? 'Reset' : 'Сбросить',
      onClick: {
        action: 'setInitialParams'
      }
    });
  }
  return {
    controls
  };
};
