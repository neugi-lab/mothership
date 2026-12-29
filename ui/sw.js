/* NeuGI MotherShip PWA shell cache (offline app shell only).
 *
 * Allowlist only (C-09): the fetch handler intercepts exactly the
 * shell paths below, same-origin GET, no Authorization header.
 * Everything else — /api/, gateway, any future live endpoint —
 * goes straight to the network and is never cached. Responses
 * with Cache-Control: no-store/private are never stored either.
 * Server contract (lane B performa, 21 Dec 2026): shell
 * assets are served cacheable -- HTML/sw.js "no-cache",
 * other assets "max-age=3600, must-revalidate", both with a
 * strong ETag (304 on revalidate) and gzip for text -- so
 * cacheable() below accepts shell refreshes and the runtime
 * cache really updates. API responses stay no-store and are
 * never intercepted. A 304 is never stored (status !== 200).
 *
 * Shell files (HTML, JS data, CSS, manifest) are network-first so
 * a page and its data.js can never skew versions within one load;
 * the cache is only the offline fallback. Images/icons are
 * stale-while-revalidate. Install caches each shell file
 * individually, so one missing file cannot fail the whole install.
 */
/* Cache name carries the product version (reaudit v0.9.6,
 * 20 Dec 2026): a fixed shell-N name meant sw.js bytes never
 * changed between releases, so the browser kept the old
 * worker and could serve a stale shell after a server
 * restart (connected UI, chat rejecting the token, fragment
 * not scrubbed). Bump with version.py every release; the
 * static guard test pins CACHE to __version__. */
const CACHE = "neugi-mothership-shell-v0.11.1-beta";
const SHELL = [
  "./app.html", "./editor.html", "./mothership-app.js", "./theme.css", "./theme.js", "./index.html", "./feed.html", "./workspace.html",
  "./inspector.html", "./v050.html", "./memory.html",
  "./meter.html", "./styles.css", "./app-shell.css", "./app.js", "./data.js",
  "./proof-live.js", "./inspector-data.js", "./v050-data.js", "./memory-data.js",
  "./meter-data.js", "./manifest.webmanifest",
  "./assets/fonts/archivo-black.woff2",
  "./assets/fonts/space-grotesk.woff2",
  "./assets/mothership-header-64.png",
  "./assets/mothership-header-96.png",
  "./assets/mothership-black-monogram-header-96.png",
  "./assets/mothership-white-monogram-header-96.png",
  "./assets/mothership-header-dot-pixel.webm",
  "./neugi-mothership-logo.webp",
  "./neugi-mothership-icon-192.png",
  "./neugi-mothership-icon-512.png",
  "./favicon.ico",
  "./neugi-mothership-icon-16.png",
  "./neugi-mothership-icon-32.png",
  "./neugi-mothership-icon-180.png",
  "./images/IMG-01.png", "./images/IMG-02.png",
  "./images/IMG-03.png", "./images/IMG-04.png",
  "./images/IMG-05.png", "./images/IMG-06.png",
  "./images/IMG-07.png", "./images/IMG-08.png",
];
const SHELL_PATHS = new Set(SHELL.map(
  (p) => new URL(p, self.location.href).pathname));
// Server aliases / and /app serve app.html (audit #4):
// intercept them too or root navigation bypasses the SW.
const ROOT_PATHS = new Set(["/", "/app"]);
const CORE = ["./app.html", "./editor.html", "./theme.js",
  "./mothership-app.js"];
const OFFLINE_FALLBACK = "./app.html";

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) =>
    // cache:"reload" (v0.6.7 lane B): a plain cache.add may be
    // satisfied from the HTTP cache, seeding the offline shell
    // with a stale page/data pair at install time.
    // Audit v0.10.21 #4/#9: core shell files MUST land or
    // install fails and the previous cache keeps serving;
    // a holed new cache must never evict a whole old one.
    Promise.all(CORE.map((url) =>
      cache.add(new Request(url, {cache: "reload"}))))
    .then(() => Promise.allSettled(SHELL
      .filter((url) => !CORE.includes(url))
      .map((url) =>
        cache.add(new Request(url, {cache: "reload"}))))))
    .then(() => self.skipWaiting()));
});
self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys().then((keys) => Promise.all(
    keys.filter((k) => k.startsWith("neugi-mothership-")
      && k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim())
    .then(() => self.clients.matchAll(
      {type: "window", includeUncontrolled: true}))
    .then((clients) => clients.forEach((client) =>
      client.postMessage(
        {type: "ms-sw-activated", cache: CACHE}))));
});

function cacheable(response) {
  // 206 partial responses must never reach cache.put (it
  // throws); the logo server answers 200 today, this keeps
  // a future Range-capable server from breaking playback.
  if (!response || response.status !== 200) return false;
  const control = (response.headers.get("Cache-Control") || "")
    .toLowerCase();
  // v0.6.4 lane B: a Set-Cookie (personalized) shell response
  // or Vary:* must never be stored and replayed offline.
  if (response.headers.get("Set-Cookie")) return false;
  const vary = (response.headers.get("Vary") || "").trim();
  if (vary === "*") return false;
  return !control.includes("no-store")
    && !control.includes("private");
}

// One cache entry per shell path: query variants (?x=1, ?x=2...)
// must not mint unbounded cache entries (v0.6.4 lane B).
function cacheKey(request) {
  const url = new URL(request.url);
  if (ROOT_PATHS.has(url.pathname)) {
    return new URL("./app.html",
      self.location.href).href;
  }
  return url.origin + url.pathname;
}

function isImage(url) {
  return /\.(png|webp|ico|jpg|jpeg|gif|svg)$/.test(url.pathname);
}

async function networkFirst(request) {
  const cache = await caches.open(CACHE);
  try {
    // Audit #4: a hung server must not hang navigation
    // while a good shell sits in cache; 404/5xx during an
    // upgrade falls back to cache instead of blank IDE.
    const fresh = await fetch(request, {
      cache: "reload",
      signal: AbortSignal.timeout(
        request.mode === "navigate" ? 3000 : 10000)});
    if (fresh.status === 404 || fresh.status >= 500) {
      const hit = await cache.match(cacheKey(request));
      if (hit) return hit;
    }
    if (cacheable(fresh)) {
      await cache.put(cacheKey(request), fresh.clone());
    }
    return fresh;
  } catch (error) {
    const hit = await cache.match(cacheKey(request));
    if (hit) return hit;
    if (request.mode === "navigate"
        && ROOT_PATHS.has(new URL(request.url).pathname)) {
      const fallback = await cache.match(OFFLINE_FALLBACK);
      if (fallback) return fallback;
    }
    throw error;
  }
}

async function staleWhileRevalidate(request, event) {
  const cache = await caches.open(CACHE);
  const hit = await cache.match(cacheKey(request));
  const refresh = fetch(request, {cache: "reload"}).then(async (fresh) => {
    if (cacheable(fresh)) {
      await cache.put(cacheKey(request), fresh.clone());
    }
    return fresh;
  }).catch(() => hit);
  if (hit) {
    event.waitUntil(refresh);
    return hit;
  }
  return refresh;
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  if (request.headers.has("Authorization")) return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  // Allowlist: only exact shell paths are ever intercepted or
  // cached. API/live/private same-origin traffic is untouched.
  if (!SHELL_PATHS.has(url.pathname)
      && !ROOT_PATHS.has(url.pathname)) return;
  if (isImage(url)) {
    event.respondWith(staleWhileRevalidate(request, event));
  } else {
    event.respondWith(networkFirst(request));
  }
});
