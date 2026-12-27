/* PrivateGlue service worker. It keeps no copy of any page: every page comes from your
   server. Only when a page cannot be loaded at all, it shows the message below. */
var OFFLINE_PAGE = {{ offline_page | tojson }};

self.addEventListener('install', function () { self.skipWaiting(); });
self.addEventListener('activate', function (event) { event.waitUntil(self.clients.claim()); });

self.addEventListener('fetch', function (event) {
  // Only opening a page. Forms, downloads of files by script and everything else go to the
  // network as if there were no service worker.
  if (event.request.mode !== 'navigate' || event.request.method !== 'GET') return;
  event.respondWith(fetch(event.request).catch(function () {
    return new Response(OFFLINE_PAGE, {
      status: 503,
      headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' }
    });
  }));
});
