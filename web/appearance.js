(() => {
  const storageKey = 'prisma.appearance';
  const modes = ['system', 'light', 'dark'];
  const palettes = ['cobalt', 'teal', 'iris', 'amber', 'rose'];
  const system = matchMedia('(prefers-color-scheme: dark)');
  const root = document.documentElement;

  function restore() {
    try {
      const saved = JSON.parse(localStorage.getItem(storageKey));
      return {
        mode: modes.includes(saved?.mode) ? saved.mode : 'system',
        palette: palettes.includes(saved?.palette) ? saved.palette : 'cobalt',
      };
    } catch {
      return {mode: 'system', palette: 'cobalt'};
    }
  }

  let preferences = restore();
  function apply() {
    const {mode, palette} = preferences;
    root.dataset.theme = mode === 'system' ? (system.matches ? 'dark' : 'light') : mode;
    root.dataset.palette = palette;
  }

  // Apply the saved scheme before the stylesheet and page content load.
  apply();
  system.addEventListener('change', apply);

  document.addEventListener('DOMContentLoaded', () => {
    const dialog = document.getElementById('appearance-dialog');
    const trigger = document.getElementById('appearance-open');
    function syncControls() {
      const {mode, palette} = preferences;
      dialog.querySelector(`[name="appearance-mode"][value="${mode}"]`).checked = true;
      dialog.querySelector(`[name="appearance-palette"][value="${palette}"]`).checked = true;
    }

    trigger.addEventListener('click', () => {
      syncControls();
      dialog.showModal();
      dialog.querySelector('[name="appearance-mode"]:checked').focus();
    });
    dialog.addEventListener('change', ({target}) => {
      if (target.name === 'appearance-mode') preferences.mode = target.value;
      else if (target.name === 'appearance-palette') preferences.palette = target.value;
      else return;
      apply();
      try { localStorage.setItem(storageKey, JSON.stringify(preferences)); }
      catch { /* The current tab can still change appearance if storage is unavailable. */ }
    });
    window.addEventListener('storage', ({key}) => {
      if (key !== null && key !== storageKey) return;
      preferences = restore();
      apply();
      if (dialog.open) syncControls();
    });
  });
})();
