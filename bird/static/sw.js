// Keep recordings, settings and API responses out of the service worker cache.
self.addEventListener('fetch', event => {
  if (event.request.mode !== 'navigate' || new URL(event.request.url).pathname !== '/') return;
  event.respondWith(fetch(event.request).catch(() => new Response(
    '<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><title>blinkybird</title><main style="margin:12vh auto;padding:24px;max-width:30rem;color:#264b32"><h1>blinkybird</h1><p>Your journal is out of reach. Check that the Pi is running and connect to its Wi-Fi network or Tailscale.</p><a href="/">Try again</a></main>',
    {headers: {'Content-Type': 'text/html; charset=utf-8'}}
  )));
});
