// Строка и период дают контекст. Название и значение каждой меры читаются в одной строке.
function detailTip(title, subtitle, lines) {
  const escape = v => String(v ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  const muted = '__SECONDARY_INK__';
  const style = '__TIP_STYLE__';
  const box = style + ';font:13px/18px Inter,Arial,sans-serif;max-width:min(340px,95vw);' +
    'overflow-wrap:anywhere;font-variant-numeric:tabular-nums';
  const line = 'display:flex;justify-content:space-between;gap:16px;margin-top:7px;' +
    'padding-top:7px;border-top:1px solid var(--g-color-line-generic,#E5E7EB)';
  const rows = lines.map(pair => '<div style="' + line + '"><span>' + escape(pair[0]) +
    '</span><strong>' + escape(pair[1]) + '</strong></div>').join('');
  const when = subtitle ? '<div style="color:' + muted + '">' + escape(subtitle) + '</div>' : '';
  return Editor.generateHtml('<div style="' + box + '"><b>' + escape(title) + '</b>' +
    when + rows + '</div>');
}
