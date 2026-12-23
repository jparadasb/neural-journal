// Keeps the interface available offline so activity recording can continue.
// API responses hold health and location data and are never cached here.
const CACHE = 'shell-v9'
const SHELL = ['/', '/i18n.js', '/portal.js', '/waves.js', '/activity.js', '/health.js', '/app.webmanifest', '/icon-192.png', '/icon-512.png']
const usable = r => r.ok && !r.redirected && r.type === 'basic'
self.addEventListener('install', e => {
  self.skipWaiting()
  e.waitUntil((async () => {
    const cache = await caches.open(CACHE)
    await Promise.all(SHELL.map(async path => { const r = await fetch(path, { cache: 'no-store' }); if (usable(r)) await cache.put(path, r) }))
  })())
})
self.addEventListener('activate', e => e.waitUntil((async () => {
  for (const key of await caches.keys()) if (key !== CACHE) await caches.delete(key)
  await self.clients.claim()
})()))
self.addEventListener('fetch', e => {
  const url = new URL(e.request.url)
  if (e.request.method !== 'GET' || url.origin !== location.origin || !SHELL.includes(url.pathname)) return
  e.respondWith((async () => {
    try {
      const r = await fetch(e.request)
      if (usable(r)) { const copy = r.clone(); e.waitUntil(caches.open(CACHE).then(c => c.put(url.pathname, copy))) }
      return r
    } catch (error) {
      const saved = await caches.match(url.pathname)
      if (saved) return saved
      throw error
    }
  })())
})
