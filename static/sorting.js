/* Progressive sorting for complete, local preview tables. Paginated tables use server links. */
(() => {
  const collator = new Intl.Collator(document.documentElement.lang || 'de', {numeric: true, sensitivity: 'base'});
  function value(cell, numeric) {
    if (!cell) return null;
    if (cell.dataset.sortNumber !== undefined) return Number(cell.dataset.sortNumber);
    if (cell.dataset.sortDate !== undefined) return cell.dataset.sortDate || null;
    if (cell.dataset.sortValue !== undefined) return cell.dataset.sortValue || null;
    const select = cell.querySelector('select');
    const text = (select ? select.selectedOptions[0]?.textContent : cell.textContent)?.trim() || '';
    if (!text || text === '—') return null;
    if (numeric) {
      let number = text.replace(/[^0-9,.-]/g, '');
      const decimal = number.lastIndexOf(',') > number.lastIndexOf('.') ? ',' : '.';
      number = decimal === ',' ? number.replaceAll('.', '').replace(',', '.') : number.replaceAll(',', '');
      if (number && Number.isFinite(Number(number))) return Number(number);
    }
    const date = text.match(/^(\d{2})\.(\d{2})\.(\d{2}|\d{4})(?:\s+(\d{2}):(\d{2}))?$/);
    if (date) {
      const year = date[3].length === 2 ? (Number(date[3]) <= 68 ? '20' : '19') + date[3] : date[3];
      return `${year}-${date[2]}-${date[1]}T${date[4] || '00'}:${date[5] || '00'}`;
    }
    return text;
  }
  document.querySelectorAll('table').forEach(table => {
    const head = table.tHead?.rows[0];
    const body = table.tBodies[0];
    if (!head || !body || head.querySelector('[data-server-sort]')) return;
    [...head.cells].forEach((th, column) => {
      if (th.classList.contains('selection-column') || th.classList.contains('action-column') ||
          th.querySelector('input, .sr-only') || !th.textContent.trim() || th.dataset.noSort !== undefined) return;
      const label = th.textContent.trim();
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'sort-button';
      button.append(document.createTextNode(label + ' '));
      const arrow = document.createElement('span');
      arrow.setAttribute('aria-hidden', 'true');
      arrow.textContent = '↕';
      button.append(arrow);
      th.replaceChildren(button);
      th.setAttribute('aria-sort', 'none');
      button.addEventListener('click', () => {
        const descending = th.getAttribute('aria-sort') === 'ascending';
        const rows = [...body.rows];
        if (rows.some(row => row.cells.length !== head.cells.length || row.cells[column].colSpan > 1)) return;
        const sorted = rows.map((row, index) => ({row, index, key: value(row.cells[column], /betrag|saldo|amount|total/i.test(label))}));
        sorted.sort((a, b) => {
          if (a.key === null || b.key === null) return a.key === b.key ? a.index - b.index : a.key === null ? 1 : -1;
          const result = typeof a.key === 'number' && typeof b.key === 'number' ? a.key - b.key : collator.compare(String(a.key), String(b.key));
          return (descending ? -result : result) || a.index - b.index;
        });
        // Moving existing nodes retains form fields, selections and event handlers.
        sorted.forEach(item => body.append(item.row));
        head.querySelectorAll('th[aria-sort]').forEach(other => {
          other.setAttribute('aria-sort', 'none');
          const icon = other.querySelector('.sort-button span');
          if (icon) icon.textContent = '↕';
        });
        th.setAttribute('aria-sort', descending ? 'descending' : 'ascending');
        arrow.textContent = descending ? '↓' : '↑';
      });
    });
  });
})();
