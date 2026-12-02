'use strict';

// This tiny synchronous head script paints the saved shell theme before CSS.
// It has no storage or native capability; only the three appearance values exist.
(() => {
  window.applyBootTheme = (theme) => {
    if (['light', 'dark', 'system'].includes(theme)) document.documentElement.dataset.theme = theme;
  };
  window.applyBootTheme(new URLSearchParams(window.location.search).get('theme') || 'system');
})();
