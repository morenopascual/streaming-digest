/* Service worker de la versión web (iPad, iPhone, Android y navegador).
   · Interfaz: se sirve desde caché y se renueva en segundo plano.
   · digest.json: siempre se intenta la red primero; sin conexión se usa la
     última copia, para poder leer las noticias en el metro o en un avión.
   · El resto (acceso, /api/…) va siempre a la red y nunca se guarda. */
const VERSION = "ac2ality-v2.4.0";
const SHELL = ["./", "styles.css", "app.js", "manifest.webmanifest",
  "icons/icon-192.png", "icons/icon-512.png", "icons/apple-touch-icon.png"];
const SHELL_URLS = new Set(SHELL.map((path) => new URL(path, self.registration.scope).href));
const DIGEST_URL = new URL("digest.json", self.registration.scope).href;

// Una respuesta redirigida es la página de acceso, no la interfaz: no se guarda.
async function save(key, response) {
  if (response.ok && !response.redirected) await (await caches.open(VERSION)).put(key, response);
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(VERSION)
      .then((cache) => cache.addAll(SHELL.map((path) => new Request(path, { cache: "reload" }))))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  if (event.request.method !== "GET") return;
  const url = new URL(event.request.url);
  const key = url.origin + url.pathname.replace(/\/index\.html$/, "/");

  if (key === DIGEST_URL) {
    event.respondWith(
      fetch(event.request)
        .then((response) => {
          event.waitUntil(save(DIGEST_URL, response.clone()));
          return response;
        })
        .catch(async () => (await caches.match(DIGEST_URL)) || Response.error())
    );
    return;
  }

  if (!SHELL_URLS.has(key)) return;
  const network = fetch(event.request).then((response) => {
    event.waitUntil(save(key, response.clone()));
    return response;
  });
  event.waitUntil(network.catch(() => {}));
  event.respondWith(caches.match(key).then((cached) => cached || network));
});
