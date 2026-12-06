// MeshFu's worker: keeps the page's own files so the app opens at once and without the server.
// It never keeps anything from /api or /ws: what the mesh says always comes fresh from the server.
const CACHE = 'meshfu-page-v2'

// at install: the page and the built files it names, so the very first visit is enough to open without the server later
self.addEventListener('install', (e) => {
  self.skipWaiting()
  e.waitUntil(caches.open(CACHE).then(async (c) => {
    const page = await fetch('/', { cache: 'no-store' })
    const files = [...new Set((await page.clone().text()).match(/\/assets\/[^"']+/g) || [])]
    await c.put('/', page)
    await c.addAll([...files, '/icon.svg', '/logo.svg', '/manifest.webmanifest'])
  }))
})
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((names) => Promise.all(names.filter((n) => n !== CACHE).map((n) => caches.delete(n)))).then(() => self.clients.claim()))
})
self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url)
  if (e.request.method !== 'GET' || url.origin !== location.origin || url.pathname.startsWith('/api') || url.pathname.startsWith('/ws')) return
  if (url.pathname.startsWith('/assets/')) {
    // built files carry their content in their name, so a kept one is always right
    e.respondWith(caches.open(CACHE).then(async (c) => (await c.match(e.request)) || fetch(e.request).then((r) => { if (r.ok) c.put(e.request, r.clone()); return r })))
    return
  }
  // the page itself and its icons: the server's copy when it answers, the kept one when it does not
  e.respondWith(fetch(e.request).then((r) => { if (r.ok) caches.open(CACHE).then((c) => c.put(e.request, r.clone())); return r.clone() }).catch(() => caches.match(e.request).then((r) => r || caches.match('/'))))
})
