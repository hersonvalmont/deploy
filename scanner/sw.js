// Rede primeiro, cache como reserva: atualiza sozinho e abre sem internet
const NAME = 'scanner-v2';
const FILES = ['./', 'manifest.json', 'icon.svg', 'icon-192.png', 'apple-touch-icon.png'];
self.addEventListener('install', e => e.waitUntil(caches.open(NAME).then(c => c.addAll(FILES)).then(() => self.skipWaiting())));
self.addEventListener('activate', e => e.waitUntil(caches.delete('scanner-v1').then(() => self.clients.claim())));
self.addEventListener('fetch', e => {
  if (e.request.method !== 'GET' || !e.request.url.startsWith(self.registration.scope)) return;
  // Leitor de texto: grande e de versão fixa, baixa uma vez só
  if (e.request.url.includes('/ocr/')) return e.respondWith(caches.open('scanner-ocr-1').then(async c => {
    const hit = await c.match(e.request); if (hit) return hit;
    const r = await fetch(e.request); if (r.ok) await c.put(e.request, r.clone()); return r;
  }));
  e.respondWith(fetch(e.request).then(r => {
    if (r.ok) { const copy = r.clone(); e.waitUntil(caches.open(NAME).then(c => c.put(e.request, copy))); }
    return r;
  }).catch(() => caches.match(e.request, { ignoreSearch: true })));
});
