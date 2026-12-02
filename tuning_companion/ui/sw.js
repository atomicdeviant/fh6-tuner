'use strict';
const CACHE = 'apex-offline-v7';
const FALLBACK = '/offline.html';
const ASSETS = [FALLBACK, '/pwa.css', '/offline.js', '/fonts/VT323-Regular.ttf',
  '/icons/apex-mondwest.svg', '/icons/apex-mondwest-192.png', '/icons/apex-mondwest-512.png',
  '/icons/apex-192.png', '/icons/apex-512.png', '/icons/apex-flag-192.png', '/icons/apex-flag-512.png'];

self.addEventListener('install', event => {
  event.waitUntil(caches.open(CACHE).then(cache => cache.addAll(ASSETS)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys
    .filter(key => key.startsWith('apex-offline-') && key !== CACHE)
    .map(key => caches.delete(key)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', event => {
  const request = event.request;
  const url = new URL(request.url);
  // Telemetry, tokens, scans, exports and every write stay network-only.
  // There is no cached tuning session and no action queue to replay later.
  if (request.method !== 'GET' || url.origin !== self.location.origin) return;
  // Old Advanced bookmarks use the offline help page until Drive is reachable.
  if (request.mode === 'navigate' && ['/', '/advanced', FALLBACK].includes(url.pathname)) {
    event.respondWith(fetch(request).catch(async () =>
      (await caches.match(FALLBACK)) || Response.error()));
    return;
  }
  if (ASSETS.includes(url.pathname) && !url.search) {
    event.respondWith(fetch(request).catch(async () =>
      (await caches.match(request)) || Response.error()));
  }
});
