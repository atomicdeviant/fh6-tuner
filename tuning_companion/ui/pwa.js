(() => {
  'use strict';
  const button = document.getElementById('install-app');
  const standalone = matchMedia('(display-mode: standalone)');
  let installPrompt = null;
  let installed = false;
  const updateButton = () => { if (button) button.hidden = installed || standalone.matches; };
  const explain = text => {
    const notice = document.getElementById('notice');
    if (notice) { notice.textContent = text; notice.hidden = false; notice.classList.remove('error'); }
  };
  window.addEventListener('beforeinstallprompt', event => {
    event.preventDefault(); installPrompt = event; updateButton();
  });
  window.addEventListener('appinstalled', () => {
    installed = true; installPrompt = null; updateButton();
    explain('APEX installed. Open it from the Windows Start menu.');
  });
  standalone.addEventListener('change', updateButton);
  updateButton();
  button?.addEventListener('click', async () => {
    if (!installPrompt) {
      explain('In Chrome, open the browser menu: Cast, save, and share > Install page as app. Keep the APEX launcher running for telemetry and hotkeys.');
      return;
    }
    const prompt = installPrompt; installPrompt = null; button.disabled = true;
    try { await prompt.prompt(); await prompt.userChoice; }
    catch { explain('Use Chrome’s menu: Cast, save, and share > Install page as app.'); }
    finally { button.disabled = false; updateButton(); }
  });
  if ('serviceWorker' in navigator && window.isSecureContext) {
    navigator.serviceWorker.register('/sw.js', {scope:'/', updateViaCache:'none'}).catch(error => {
      console.warn('APEX offline startup is unavailable:', error.message);
    });
  }
})();
