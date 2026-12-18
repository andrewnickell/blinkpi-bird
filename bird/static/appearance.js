(() => {
  const key = 'blinkybird-appearance';
  const system = matchMedia('(prefers-color-scheme: dark)');
  let preference = 'system';
  try { preference = localStorage.getItem(key) || 'system'; } catch {}
  function apply(value) {
    preference = ['dark', 'light'].includes(value) ? value : 'system';
    const dark = preference === 'system' ? system.matches : preference === 'dark';
    document.documentElement.dataset.theme = dark ? 'dark' : 'light';
    document.querySelector('meta[name=theme-color]').content = dark ? '#121c17' : '#f8f7f1';
    for (const button of document.querySelectorAll('[data-appearance]')) {
      button.setAttribute('aria-pressed', String(button.dataset.appearance === preference));
    }
  }
  apply(preference);
  system.addEventListener('change', () => apply(preference));
  window.addEventListener('storage', e => { if (e.key === key) apply(e.newValue); });
  document.addEventListener('DOMContentLoaded', () => {
    apply(preference);
    for (const button of document.querySelectorAll('[data-appearance]')) {
      button.onclick = () => {
        apply(button.dataset.appearance);
        try { localStorage.setItem(key, preference); } catch {}
      };
    }
  });
})();
