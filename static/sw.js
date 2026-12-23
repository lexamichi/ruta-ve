/* RUTA VE — service worker
   - Archivos estáticos: primero la caché.
   - Páginas públicas y API de consulta: primero la red; sin conexión, la última copia.
   - Nunca guarda páginas con sesión (cuenta, administración, formularios). */
const CACHE = 'rutave-v4';
const BASICOS = ['/offline', '/', '/rutas', '/tarifas', '/avisos',
  '/static/css/estilos.css', '/static/js/comun.js', '/static/js/detalles.js',
  '/static/vendor/leaflet/leaflet.css', '/static/vendor/leaflet/leaflet.js',
  '/static/img/icono.svg'];
const PAGINAS_PUBLICAS = /^\/($|rutas(\/[^/]+)?$|tarifas$|avisos$)/;
const API_LECTURA = /^\/api\/(rutas|paradas|avisos)/;

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => Promise.all(BASICOS.map((u) => c.add(u).catch(() => null)))));
  self.skipWaiting();
});

self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k)))));
  self.clients.claim();
});

self.addEventListener('message', (e) => {
  if (e.data === 'limpiar') {
    e.waitUntil(caches.open(CACHE).then((c) => c.keys().then((ks) =>
      Promise.all(ks.filter((r) => !new URL(r.url).pathname.startsWith('/static/')).map((r) => c.delete(r))))));
  }
});

async function redPrimero(req, esPagina) {
  const cache = await caches.open(CACHE);
  try {
    const resp = await fetch(req);
    if (resp.ok && !resp.redirected) cache.put(req, resp.clone());
    return resp;
  } catch (err) {
    const guardada = await cache.match(req, { ignoreSearch: false });
    if (guardada) return guardada;
    if (esPagina) return (await cache.match('/offline')) || Response.error();
    return Response.error();
  }
}

self.addEventListener('fetch', (e) => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;

  if (url.pathname.startsWith('/static/')) {
    // Primero la red (así CSS y JS nuevos llegan juntos); sin conexión, la copia guardada.
    e.respondWith(fetch(req).then((r) => {
      if (r.ok) { const copia = r.clone(); caches.open(CACHE).then((cache) => cache.put(req, copia)); }
      return r;
    }).catch(() => caches.match(req, { ignoreSearch: true })));
    return;
  }
  if (API_LECTURA.test(url.pathname)) { e.respondWith(redPrimero(req, false)); return; }
  if (req.mode === 'navigate' && PAGINAS_PUBLICAS.test(url.pathname)) { e.respondWith(redPrimero(req, true)); return; }
  if (req.mode === 'navigate') {
    e.respondWith(fetch(req).catch(() => caches.match('/offline')));
  }
});
