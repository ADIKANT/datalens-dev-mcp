// Все переходы ведут на вкладки той же опубликованной страницы.
module.exports = function tabNavigation(menu, presentation) {
  const param = (Editor.getParams() || {})[menu.parameter];
  const id = Array.isArray(param) ? param[0] : param;
  const base = /^[A-Za-z0-9_-]+$/.test(String(id || '')) ? menu.origin + '/' + id : '';
  return {
    render: Editor.wrapFn({
      args: [menu, base, presentation.locale],
      fn: function(options, menu, base, locale) {
        const width = Number(options.width) || 680;
        const gap = width > 1300 ? 18 : 12;
        const ink = 'var(--g-color-text-primary,#142C41)';
        const link = 'color-mix(in srgb,#1489EA 54%,' + ink + ')';
        const bg = 'var(--g-color-base-background,#FFFFFF)';
        const muted = '__SECONDARY_INK__';
        const line = 'var(--g-color-line-generic,#D7E0EB)';
        const colors = ['#1C877B', '#346EB1', '#7357A6', '#A26824'];
        // Передаем подписи в HTML как текст.
        const esc = v => String(v || '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
          .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
        const grid = n => 'display:grid;grid-template-columns:repeat(' + n +
          ',minmax(0,1fr));gap:' + gap + 'px';
        const center = 'align-items:center;justify-content:center;text-align:center;';
        const card = 'border:1px solid ' + line + ';border-radius:12px;overflow:hidden;';
        const pale = 'background:color-mix(in srgb,' + link + ' 6%,' + bg + ');';
        // До привязки к дашборду показываем названия без переходов.
        const anchor = (row, extra) => {
          const style = 'display:flex;box-sizing:border-box;align-items:center;' +
            'text-decoration:none;min-width:0;color:' + link + ';' + extra;
          const text = '<span>' + esc(row.label) + '</span>';
          if (!row.tab || !base) return '<div style="' + style + '">' + text + '</div>';
          return '<a href="' + esc(base) + '?tab=' + encodeURIComponent(row.tab) +
            '" style="' + style + '">' + text + '</a>';
        };
        const blocks = [];
        if (!base) blocks.push('<div role="status">' + (locale === 'en' ?
          'Open this menu on the dashboard' : 'Откройте меню на дашборде') + '</div>');
        if (menu.parent) blocks.push(anchor(menu.parent, 'font-size:14px;font-weight:600'));
        if (menu.title) blocks.push('<div><div style="font-size:24px;font-weight:700">' +
          esc(menu.title) + '</div><div style="margin-top:6px;color:' + muted + '">' +
          esc(menu.intro) + '</div></div>');
        if (menu.tiles.length) {
          const n = Math.min(menu.tiles.length, width >= 790 ? 3 : width >= 460 ? 2 : 1);
          const tiles = menu.tiles.map(item => anchor(item, card + center + pale +
            'font-weight:650;font-size:' + (width > 1300 ? 20 : 17) +
            'px;min-height:72px;padding:10px 16px')).join('');
          blocks.push('<div style="' + grid(n) + '">' + tiles + '</div>');
        }
        if (menu.groups.length) {
          const n = Math.min(menu.groups.length, width >= 1000 ? 4 : width >= 510 ? 2 : 1);
          const groups = menu.groups.map((group, index) => {
            const tint = colors[index % colors.length];
            const header = anchor(group.heading, center +
              'font-weight:650;font-size:17px;' +
              'min-height:64px;padding:10px 14px;color:' + ink +
              ';background:color-mix(in srgb,' + tint + ' 12%,' + bg + ')');
            const items = group.links.map(row => anchor(row, 'padding:9px 18px;' +
              'min-height:43px;border-top:1px solid ' + line)).join('');
            return '<div style="' + card + 'background:' + bg + '">' +
              header + items + '</div>';
          }).join('');
          blocks.push('<div style="' + grid(n) + '">' + groups + '</div>');
        }
        if (menu.sections.length) {
          const sections = menu.sections.map(row => anchor(row, center +
            'padding:8px;min-height:44px;' + (!row.tab ? 'font-weight:650;color:' +
              ink : ''))).join('');
          blocks.push('<div style="' + grid(width < 650 ? 1 : Math.min(4, menu.sections
              .length)) +
            ';border-top:1px solid ' + line + ';padding-top:8px">' + sections + '</div>');
        }
        const style = 'height:100%;overflow:auto;box-sizing:border-box;padding:' + gap +
          'px;font:' + (width > 1340 ? 16 : 14) + 'px/1.4 Inter,Arial,sans-serif;color:' +
          ink + ';overflow-wrap:anywhere;display:grid;align-content:start;gap:' + gap +
          'px';
        return Editor.generateHtml('<div style="' + style + '">' + blocks.join('') +
          '</div>');
      }
    })
  };
};
