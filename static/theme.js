'use strict';

// Run before the stylesheets load so a saved dark theme never flashes white.
(() => {
  const key = 'openclubmanager.theme';
  const system = window.matchMedia('(prefers-color-scheme: dark)');
  let preference = null;

  function readPreference() {
    try {
      const value = localStorage.getItem(key);
      return value === 'light' || value === 'dark' ? value : null;
    } catch {
      return null;
    }
  }

  function apply() {
    const theme = preference || (system.matches ? 'dark' : 'light');
    document.documentElement.dataset.theme = theme;
    document.querySelector('meta[name="theme-color"]').content =
      theme === 'dark' ? '#11151e' : '#f5f7fb';
    document.querySelectorAll('[data-theme-toggle]').forEach(button => {
      button.setAttribute('aria-pressed', String(theme === 'dark'));
      button.title = theme === 'dark' ? button.dataset.labelLight : button.dataset.labelDark;
    });
  }

  preference = readPreference();
  apply();
  system.addEventListener('change', () => { if (!preference) apply(); });
  window.addEventListener('storage', event => {
    if (event.key === key || event.key === null) {
      preference = readPreference();
      apply();
    }
  });
  document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('[data-theme-toggle]').forEach(button => {
      button.hidden = false;
      button.addEventListener('click', () => {
        preference = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
        // Only this display preference is stored, never account or club data.
        try { localStorage.setItem(key, preference); } catch { /* Private storage may be unavailable. */ }
        apply();
      });
    });
    apply();
  });
})();
