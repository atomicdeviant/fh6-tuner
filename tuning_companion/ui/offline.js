(() => {
  'use strict';
  const button = document.getElementById('reconnect');
  const start = document.getElementById('start-helper');
  const status = document.getElementById('reconnect-status');
  let checking = false;
  let timer;
  let launchRequestedAt = null;
  async function reconnect() {
    if (checking) return;
    clearTimeout(timer); checking = true; button.disabled = true;
    let connected = false;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 2500);
    try {
      const response = await fetch('/api/health', {cache:'no-store', signal:controller.signal});
      const health = response.ok && await response.json();
      if (health.app === 'fh6-tuning-companion') {
        connected = true; status.textContent = 'Connected. Opening APEX…';
        location.replace('/');
      }
    } catch { /* The launcher may still be starting. */ }
    finally {
      clearTimeout(timeout); checking = false; button.disabled = false;
      if (!connected) {
        status.textContent = launchRequestedAt !== null && Date.now() - launchRequestedAt < 12000
          ? 'Starting the local helper...' : 'Waiting for the local helper.';
        timer = setTimeout(reconnect, 3000);
      }
    }
  }
  button.addEventListener('click', reconnect);
  // A real user click opens the registered Windows handler. Polling never
  // launches native software or queues game actions.
  start.addEventListener('click', () => {
    launchRequestedAt = Date.now();
    status.textContent = 'Starting the local helper...';
    reconnect();
  });
  window.addEventListener('focus', reconnect);
  window.addEventListener('online', reconnect);
  reconnect();
})();
