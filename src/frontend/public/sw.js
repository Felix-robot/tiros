/* Tiros service worker: makes a repeat visit fast on slow links (the server is in Hong Kong; from mainland
   China a few KB/s at busy hours). Registered from src/main.tsx when the browser supports it.
   - /assets/* (hashed, immutable) and /vendor/, /fonts/: cache first. Live builds load the hashed files from a
     CDN (CDN, filled in at build time by vite.config.ts): those are cached first too.
   - pages (the app shell, index.html) and /boot.js: stale-while-revalidate. A cached copy answers at once (the
     HTML round trip to Hong Kong, 1–2.5 s from mainland China, is off the critical path) and the network copy
     replaces it in the cache for the next load. A new release is still picked up: src/lib/appUpdate.ts checks
     /version.json right after load and moves to the new build at the next navigation (or the next open, since
     the fresh shell is in the cache by then). Nothing cached yet (first visit): the network, as before.
   - /api/* and anything not GET or from another origin (except the CDN's /assets/): never touched (nor
     /version.json, which the page fetches no-store to learn about a new release).
   Releases: BUILD (filled in at build time by vite.config.ts) changes with every build, so the browser installs
   the new worker. It waits until a page tells it to take over ("tiros-activate", sent by src/lib/appUpdate.ts
   on a freshly loaded page or right before an update reload), or until every page of the old one is closed.
   The page shell lives in ONE cache for all releases (SHELL has no build id): installing puts the new page and
   boot.js in it. It used to be one cache per build, deleted when the new worker activated; on the first open
   after a release the new worker activated at that very navigation, the old worker's cache vanished under it
   and the page came from Hong Kong (about 1 s more, 12-12). Hashed files are kept across releases (a tab still
   open on the old release may need them), trimmed by count.
   Pictures (emoji and sticker art, about 270 files) have their own cache (PICS): sharing one count limit with
   the code meant opening the emoji panel pushed the app's own chunks out, and the next open downloaded them
   again (12-12).
   Bump VERSION to drop every cache on the next activation. */
const VERSION = "v1"
const BUILD = ""
const SHELL = `tiros-shell-${VERSION}`
/* referenced so the build id stays in the file: a new id makes the browser install the new worker */
self.TIROS_BUILD = BUILD
const STATIC = `tiros-static-${VERSION}`
const STATIC_MAX = 300
const PICS = `tiros-pics-${VERSION}`
const PICS_MAX = 600
const isPic = (url) => /\.(webp|png|jpe?g|gif|svg|avif)$/i.test(url.pathname)
const cacheFor = (url) =>
  isPic(url)
    ? caches.open(PICS).then((c) => [c, PICS_MAX])
    : caches.open(STATIC).then((c) => [c, STATIC_MAX])
const CDN = ""

self.addEventListener("install", (e) => {
  e.waitUntil(
    caches
      .open(SHELL)
      /* boot.js too: it is a blocking script in the page's head, and the new page needs the new copy; without
         it the first open on a new release waited one round trip to Hong Kong for it (12-12) */
      .then((c) =>
        c.addAll([
          new Request("/", { cache: "no-cache" }),
          new Request("/boot.js", { cache: "no-cache" }),
        ]),
      )
      .catch(() => undefined)
      /* take over at once instead of waiting: activating at the next open's navigation held that navigation
         for about 1 s (measured 12-12). Safe because every release's worker treats every release's files the
         same way and the shell cache is shared. */
      .then(() => self.skipWaiting()),
  )
})

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter(
              (k) =>
                k.startsWith("tiros-") &&
                k !== SHELL &&
                k !== STATIC &&
                k !== PICS,
            )
            .map((k) => caches.delete(k)),
        ),
      )
      .then(() => self.clients.claim()),
  )
})

/* the page sends the assets it already loaded, so the first visit fills the cache without downloading again */
self.addEventListener("message", (e) => {
  const d = e.data
  if (d?.type === "tiros-activate") {
    e.waitUntil(self.skipWaiting())
    return
  }
  if (d?.type !== "tiros-warm" || !Array.isArray(d.urls)) return
  e.waitUntil(
    (async () => {
      for (const u of d.urls) {
        const url = new URL(u, self.location.origin)
        if (!isStatic(url)) continue
        const [c, max] = await cacheFor(url)
        if (await c.match(u, { ignoreVary: true })) continue
        try {
          const r = await fetch(u)
          const html = (r.headers.get("content-type") || "").includes(
            "text/html",
          )
          if (r.ok && !html) await c.put(u, r)
        } catch {
          /* next visit */
        }
        await trim(c, max)
      }
    })(),
  )
})

const isStatic = (url) =>
  (url.origin === self.location.origin &&
    (url.pathname.startsWith("/assets/") ||
      url.pathname.startsWith("/vendor/") ||
      url.pathname.startsWith("/fonts/"))) ||
  isCdn(url)

const isCdn = (url) =>
  !!CDN && url.origin === CDN && url.pathname.startsWith("/assets/")

async function trim(c, max) {
  const keys = await c.keys()
  for (let i = 0; i < keys.length - max; i++) await c.delete(keys[i])
}

self.addEventListener("fetch", (e) => {
  const req = e.request
  if (req.method !== "GET") return
  const url = new URL(req.url)
  if (isCdn(url)) {
    e.respondWith(cacheFirst(e, req))
    return
  }
  if (url.origin !== self.location.origin || url.pathname.startsWith("/api/"))
    return
  if (req.mode === "navigate") {
    e.respondWith(shell(e))
    return
  }
  if (url.pathname === "/boot.js") {
    e.respondWith(staleWhileRevalidate(e, req, SHELL))
    return
  }
  if (isStatic(url)) e.respondWith(cacheFirst(e, req))
})

async function cacheFirst(e, req) {
  const [c, max] = await cacheFor(new URL(req.url))
  const hit = await c.match(req, { ignoreVary: true })
  if (hit) return hit
  /* a CDN failure is passed on as it is: answering with our own server's copy would give a module a different
     base URL (a second copy of the app); public/boot.js reloads the page from our own server instead */
  const r = await fetch(req)
  const html = (r.headers.get("content-type") || "").includes("text/html")
  if (r.ok && !html && (r.type === "basic" || r.type === "cors"))
    e.waitUntil(c.put(req, r.clone()).then(() => trim(c, max)))
  return r
}

/* the page itself: every app route is the same index.html, kept under "/" */
function shell(e) {
  return staleWhileRevalidate(e, e.request, SHELL, "/")
}

async function staleWhileRevalidate(e, req, name, key = req) {
  const c = await caches.open(name)
  const net = fetch(req).then((r) => {
    const html = (r.headers.get("content-type") || "").includes("text/html")
    if (r.ok && (key !== "/" || html)) e.waitUntil(c.put(key, r.clone()))
    return r
  })
  e.waitUntil(net.catch(() => undefined))
  const cached = await c.match(key)
  return cached ?? net
}
