'use strict';
const bankChoices = [...document.querySelectorAll('.bank-row-selection')];
const bankAll = document.getElementById('bank-select-all');
const bankBulkSave = document.getElementById('bank-bulk-save');
const bankCount = document.getElementById('bank-selected-count');
function updateBankSelection() {
  const count = bankChoices.filter(input => input.checked).length;
  if (bankCount) bankCount.textContent = `${count} ausgewählt`;
  if (bankBulkSave) bankBulkSave.disabled = count === 0;
  if (bankAll) {
    bankAll.checked = count > 0 && count === bankChoices.length;
    bankAll.indeterminate = count > 0 && count < bankChoices.length;
  }
  bankChoices.forEach(input => input.closest('tr').classList.toggle('bank-row-selected', input.checked));
}
if (bankAll) {
  bankAll.hidden = false;
  bankAll.addEventListener('change', () => {
    bankChoices.forEach(input => { input.checked = bankAll.checked; });
    updateBankSelection();
  });
}
bankChoices.forEach(input => input.addEventListener('change', updateBankSelection));
updateBankSelection();

document.querySelectorAll('.bank-quick-form').forEach(form => {
  const select = form.querySelector('select');
  const status = document.getElementById('bank-save-status');
  let savedValue = select.value;
  const button = form.querySelector('.bank-quick-save');
  // Native selects and explicit Save remain usable without fetch/JavaScript.
  if (!window.fetch || !window.FormData) return;
  button.hidden = true;
  async function save(event) {
    event.preventDefault();
    if (!select.value || select.disabled) return;
    const payload = new FormData(form);
    select.disabled = true;
    status.textContent = 'Zuordnung wird gespeichert …';
    try {
      const response = await fetch(form.action, {method: 'POST', body: payload,
        headers: {'X-Requested-With': 'XMLHttpRequest'}, credentials: 'same-origin'});
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'Zuordnung konnte nicht gespeichert werden.');
      savedValue = select.value;
      const tags = form.closest('td').querySelector('.bank-tags');
      const tag = document.createElement('span');
      const colors = ['blue', 'green', 'teal', 'purple', 'pink', 'orange', 'red', 'gray'];
      const color = colors.includes(result.category.color) ? result.category.color : 'blue';
      tag.className = `bank-tag bank-tag--${color}`;
      tag.textContent = result.category.name;
      tags.replaceChildren(tag);
      status.textContent = result.message;
    } catch (error) {
      select.value = savedValue;
      status.textContent = error instanceof SyntaxError || error instanceof TypeError
        ? 'Speichern nicht bestätigt. Bitte die Seite neu laden und die Zuordnung prüfen.' : error.message;
    } finally { select.disabled = false; }
  }
  select.addEventListener('change', save);
  form.addEventListener('submit', save);
});
