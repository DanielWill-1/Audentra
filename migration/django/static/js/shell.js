(() => {
  if (window.__audentraShellEventsBound) return;
  window.__audentraShellEventsBound = true;

  const focusableSelector = [
    'a[href]', 'area[href]', 'button:not([disabled])', 'input:not([disabled])',
    'select:not([disabled])', 'textarea:not([disabled])', '[tabindex]:not([tabindex="-1"])',
  ].join(',');

  const focusables = (dialog) => Array.from(dialog.querySelectorAll(focusableSelector))
    .filter((element) => !element.hidden && element.getAttribute('aria-hidden') !== 'true');
  document.querySelectorAll('[data-local-datetime]').forEach((element) => {
    if (!(element instanceof HTMLTimeElement)) return;
    const date = new Date(element.dateTime);
    if (!Number.isNaN(date.getTime())) element.textContent = date.toLocaleString();
  });
  // Pages wait on a remote database, so show at once that a click was received.
  let navigationTimer = 0;
  const stopNavigating = () => {
    window.clearTimeout(navigationTimer);
    document.documentElement.classList.remove('is-navigating');
  };
  const startNavigating = (event) => {
    window.setTimeout(() => {
      if (event.defaultPrevented) return;
      document.documentElement.classList.add('is-navigating');
      window.clearTimeout(navigationTimer);
      navigationTimer = window.setTimeout(stopNavigating, 15000);
    }, 0);
  };
  window.addEventListener('pageshow', stopNavigating);
  document.addEventListener('click', (event) => {
    const link = event.target instanceof Element ? event.target.closest('a[href]') : null;
    if (!link || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey
        || event.altKey || link.target === '_blank' || link.hasAttribute('download')) return;
    const url = new URL(link.href, window.location.href);
    const samePage = url.pathname === window.location.pathname && url.search === window.location.search;
    const isFile = /(^|[?&=])(download|export)/.test(url.search);
    if (url.origin === window.location.origin && !samePage && !isFile) startNavigating(event);
  });
  document.addEventListener('submit', (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement) || form.target === '_blank') return;
    const data = new FormData(form, event.submitter);
    if (!['download', 'export'].includes(String(data.get('action')))) startNavigating(event);
  });

  const clearNativeKeyboardFocus = () => {
    document.querySelectorAll('.keyboard-focus-visible').forEach((element) => {
      element.classList.remove('keyboard-focus-visible');
    });
  };

  document.addEventListener('pointerdown', clearNativeKeyboardFocus, true);
  document.addEventListener('focusout', (event) => {
    if (event.target instanceof HTMLElement) event.target.classList.remove('keyboard-focus-visible');
  }, true);
  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Tab') return;
    window.setTimeout(() => {
      clearNativeKeyboardFocus();
      const active = document.activeElement;
      if (active instanceof HTMLInputElement && ['date', 'time'].includes(active.type)) {
        active.classList.add('keyboard-focus-visible');
      }
    }, 0);
  }, true);

  document.addEventListener('click', (event) => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;

    const navigationLink = target.closest('#mobile-navigation a[href]');
    const navigationDialog = navigationLink?.closest('dialog[data-shell-dialog]');
    if (navigationDialog instanceof HTMLDialogElement && navigationDialog.open) {
      navigationDialog.close();
    }

    const opener = target.closest('[data-modal-open]');
    if (opener) {
      const dialog = document.getElementById(opener.getAttribute('data-modal-open'));
      if (dialog instanceof HTMLDialogElement && !dialog.open) {
        dialog.__audentraReturnFocus = opener;
        dialog.__audentraOpener = opener;
        opener.setAttribute('aria-expanded', 'true');
        if (!opener.hasAttribute('aria-controls')) opener.setAttribute('aria-controls', dialog.id);
        dialog.showModal();
        const initial = dialog.querySelector('[data-modal-initial-focus]') || focusables(dialog)[0];
        if (initial instanceof HTMLElement) requestAnimationFrame(() => initial.focus());
      }
      return;
    }

    const closer = target.closest('[data-modal-close]');
    if (closer) {
      const dialog = closer.closest('dialog[data-shell-dialog]');
      if (dialog instanceof HTMLDialogElement && dialog.open) dialog.close();
      return;
    }

    if (target instanceof HTMLDialogElement && target.matches('[data-shell-dialog]') && target.open) {
      const bounds = target.getBoundingClientRect();
      if (event.clientX < bounds.left || event.clientX > bounds.right
          || event.clientY < bounds.top || event.clientY > bounds.bottom) target.close();
    }
  });

  document.addEventListener('keydown', (event) => {
    const dialog = document.querySelector('dialog[data-shell-dialog][open]');
    if (!(dialog instanceof HTMLDialogElement) || event.key !== 'Tab') return;
    const items = focusables(dialog);
    if (!items.length) {
      event.preventDefault();
      dialog.focus();
      return;
    }
    const first = items[0];
    const last = items[items.length - 1];
    if (event.shiftKey && (document.activeElement === first || !dialog.contains(document.activeElement))) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && (document.activeElement === last || !dialog.contains(document.activeElement))) {
      event.preventDefault();
      first.focus();
    }
  });

  document.addEventListener('close', (event) => {
    const dialog = event.target;
    if (!(dialog instanceof HTMLDialogElement) || !dialog.matches('[data-shell-dialog]')) return;
    const opener = dialog.__audentraOpener;
    if (opener instanceof HTMLElement) {
      opener.setAttribute('aria-expanded', 'false');
      if (opener.isConnected) opener.focus();
    }
    dialog.__audentraOpener = null;
    dialog.__audentraReturnFocus = null;
  }, true);
})();
