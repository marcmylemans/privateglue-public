/* Install as an app: register the service worker and keep the colour of the app's title
   bar in step with the light or dark theme. */
(function () {
  var worker = document.querySelector('meta[name="pg-service-worker"]');
  // Browsers only allow a service worker over HTTPS (or on localhost).
  if (worker && window.isSecureContext && 'serviceWorker' in navigator) {
    navigator.serviceWorker.register(worker.content).catch(function () { /* the site works without it */ });
  }

  var colour = document.querySelector('meta[name="theme-color"]');
  if (!colour) return;
  var root = document.documentElement;
  function paint() {
    colour.content = root.getAttribute('data-bs-theme') === 'dark' ? '#0f1116' : '#f6f7fb';
  }
  paint();
  new MutationObserver(paint).observe(root, { attributes: true, attributeFilter: ['data-bs-theme'] });
})();
