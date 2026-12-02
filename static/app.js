'use strict';
const passwordLogin = document.getElementById('password-login');
if (passwordLogin) {
  const password = passwordLogin.elements.password;
  if (password.autofocus && (document.activeElement === document.body || document.activeElement === password)) {
    password.focus();
    const end = password.value.length;
    password.setSelectionRange(end, end);
  }
  passwordLogin.addEventListener('focusin', ({ target }) => {
    if (target.name === 'email' || target.name === 'password') {
      passwordLogin.elements.focus_field.value = target.name;
    }
  });
}
document.querySelectorAll('.language-switch select[name="language"]').forEach(select => {
  select.addEventListener('change', () => select.form.requestSubmit());
});
const menu = document.getElementById('menu-button');
const closeMenu = document.getElementById('menu-close');
function hideMenu() {
  if (!menu) return;
  menu.setAttribute('aria-expanded', 'false');
  document.getElementById('sidebar').classList.remove('is-open');
  menu.focus();
}
if (closeMenu) closeMenu.addEventListener('click', hideMenu);
if (menu) menu.addEventListener('click', () => {
  const open = menu.getAttribute('aria-expanded') !== 'true';
  menu.setAttribute('aria-expanded', String(open));
  document.getElementById('sidebar').classList.toggle('is-open', open);
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && menu) {
    hideMenu();
  }
});
document.querySelectorAll('[data-copy]').forEach(button => {
  button.addEventListener('click', async () => {
    const input = document.getElementById(button.dataset.copy);
    try {
      await navigator.clipboard.writeText(input.value);
      button.textContent = button.dataset.labelCopied;
    } catch {
      input.focus(); input.select(); button.textContent = button.dataset.labelCopyFallback;
    }
  });
});
const token = document.querySelector('#signup-form input[name="token"]');
if (token && window.location.hash.length > 1) {
  token.value = window.location.hash.slice(1);
  history.replaceState(null, '', window.location.pathname);
}
// Deliberately no service worker: confidential views are never cached offline.
document.querySelectorAll('[data-select-contributions]').forEach(button => {
  button.addEventListener('click', () => {
    document.querySelectorAll('input[name="payments"]:not(:disabled)').forEach(input => {
      input.checked = button.dataset.selectContributions === 'all';
    });
  });
});
