// Network first, so the app is never stale. The cache is only used when offline.
// API calls (which carry personal data) are never stored.
const CACHE = 'shiftly-v1'

self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()))

self.addEventListener('fetch', e => {
  const url = new URL(e.request.url)
  if (e.request.method !== 'GET' || url.origin !== location.origin || url.pathname.startsWith('/api/')) return
  e.respondWith(
    fetch(e.request).then(response => {
      if (response.ok) {
        const copy = response.clone()
        caches.open(CACHE).then(c => c.put(e.request, copy))
      }
      return response
    }).catch(() => caches.match(e.request).then(hit => hit || Response.error())),
  )
})
