/* Pages left open across a release. We release several times a day without downtime, so an open tab can be
   running the old build while the server already has the new one; the old build's lazy chunks and CSS then
   come from a mix of releases (or 404 on our own server, which only keeps the current release's files).

   - Each build has an id (vite.config.ts BUILD_ID): __TIROS_BUILD__ here, /version.json on our own server
     (no-store; never the CDN).
   - Check it when the page becomes visible or gets focus, every CHECK_EVERY while visible, and when a chunk or
     stylesheet fails to load.
   - A new build is applied by a full page load at a safe moment, never while someone is typing or a write
     (upload, sending) is still in flight:
       · the next navigation: a tab switch / page push in the app (src/tiros/App.tsx) or a router navigation
         (main.tsx) loads the target in full instead; the app's tab, top page and composer drafts are carried
         over in sessionStorage (takeResume);
       · coming back after HIDDEN_LONG in the background;
       · a chunk or stylesheet failed to load (the page would break otherwise).
   - Before reloading, a waiting service worker takes over and the cached page shell is dropped, so the reload
     gets the new index.html. After it, a small 「已更新到新版本」 note shows for a moment. */

import { isIOSWeChat } from "./platform"

const BUILD = __TIROS_BUILD__
const CHECK_EVERY = 5 * 60 * 1000
const HIDDEN_LONG = 10 * 60 * 1000
const HIDDEN_SWAP = 30 * 1000
const RESUME = "tiros-update-resume"
const DONE = "tiros-update-done"
/** the same target build is never reloaded into twice within this long (a stale cache must not loop) */
const LOOP_GUARD = 60 * 1000

export interface Resume {
  tab?: string
  top?: unknown
  drafts?: Record<string, string>
}

let latest = BUILD
let hiddenAt = 0
let lastCheck = 0
let writes = 0
let reloading = false
let snapshot: () => Resume = () => ({})

const pending = () => latest !== BUILD && BUILD !== "dev"

async function check(force = false): Promise<boolean> {
  if (BUILD === "dev") return false
  if (!force && Date.now() - lastCheck < 15_000) return pending()
  lastCheck = Date.now()
  try {
    const r = await fetch(`/version.json?t=${Date.now()}`, {
      cache: "no-store",
      credentials: "omit",
    })
    if (r.ok) {
      const id = ((await r.json()) as { id?: string }).id
      if (id) latest = id
    }
  } catch {
    /* offline: try again later */
  }
  if (pending()) {
    void navigator.serviceWorker?.getRegistration().then((g) => g?.update())
    warmNext()
  }
  return pending()
}

/* A new release is out: the files its first screen needs go into the service worker's cache while this page
   is idle, so the next open (which gets the new page from that cache) does not wait for them. Before, the
   first open after every release downloaded the new chunks from the CDN on the critical path (12-12). The
   list is what public/boot.js preloads: index.html's #tiros-preload (with the CDN base on live builds) and
   the page's own script / modulepreload / stylesheet tags. Hashed files of older releases stay on the CDN, so
   this page keeps working meanwhile. */
let warmed = ""
const WARM_AFTER = 8000
function warmNext() {
  const sw = navigator.serviceWorker
  if (warmed === latest || !sw?.controller) return
  warmed = latest
  const go = async () => {
    try {
      const r = await fetch("/", {
        cache: "no-store",
        credentials: "omit",
        headers: { accept: "text/html" },
      })
      if (!r.ok) return
      const html = await r.text()
      const files = new Set<string>()
      let base = ""
      const pre = /<script[^>]*id="tiros-preload"[^>]*>([^<]*)<\/script>/.exec(
        html,
      )
      if (pre) {
        const m = JSON.parse(pre[1]) as {
          base?: string
          entry?: { js: string; pre: string[]; css: string[] }
          app?: string[]
        }
        /* boot.js stays on our own server for a while after a CDN failure: so does this */
        const local =
          Date.now() - Number(localStorage.getItem("tiros-asset-local") || 0) <
          6 * 3600 * 1000
        base = local ? "" : (m.base ?? "")
        for (const h of [
          ...(m.entry ? [m.entry.js, ...m.entry.pre, ...m.entry.css] : []),
          ...(m.app ?? []),
        ])
          files.add(h)
      }
      for (const t of html.matchAll(/(?:src|href)="(\/assets\/[^"]+)"/g))
        files.add(t[1])
      const urls = [...files].map(
        (h) => new URL(base + h, window.location.origin).href,
      )
      if (urls.length) sw.controller?.postMessage({ type: "tiros-warm", urls })
    } catch {
      /* the next open downloads them, as before */
    }
  }
  const idle =
    window.requestIdleCallback ?? ((f: () => void) => window.setTimeout(f, 1))
  window.setTimeout(() => idle(() => void go()), WARM_AFTER)
}

/** someone is typing: a focused field with text in it */
function typing() {
  const el = document.activeElement as HTMLElement | null
  if (!el) return false
  if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement)
    return el.value.trim().length > 0
  return el.isContentEditable && (el.textContent ?? "").trim().length > 0
}

const busy = () => writes > 0

/** a loop would happen if the reload still gets the old build (a cache we didn't clear): reload once per build */
function guardOk() {
  try {
    const d = JSON.parse(sessionStorage.getItem(DONE) || "{}") as {
      to?: string
      at?: number
    }
    return !(d.to === latest && Date.now() - (d.at ?? 0) < LOOP_GUARD)
  } catch {
    return true
  }
}

async function activateWaitingWorker() {
  const sw = navigator.serviceWorker
  if (!sw) return
  try {
    const reg = await sw.getRegistration()
    const w = reg?.waiting ?? reg?.installing
    if (!w) return
    const done = new Promise<void>((res) => {
      sw.addEventListener("controllerchange", () => res(), { once: true })
      window.setTimeout(res, 1500)
    })
    w.postMessage({ type: "tiros-activate" })
    await done
  } catch {
    /* the reload still gets the page from the network */
  }
}

/** the service worker answers navigations from its copy first (stale-while-revalidate): drop it before an update reload */
async function dropShell() {
  try {
    for (const k of await caches.keys())
      if (k.startsWith("tiros-shell-")) await caches.delete(k)
  } catch {}
}

async function reload(href?: string) {
  if (reloading) return
  reloading = true
  try {
    sessionStorage.setItem(RESUME, JSON.stringify(snapshot()))
    sessionStorage.setItem(
      DONE,
      JSON.stringify({ from: BUILD, to: latest, at: Date.now() }),
    )
  } catch {}
  await activateWaitingWorker()
  await dropShell()
  /* iOS WeChat: no new history entry, or its back/forward toolbar appears (main.tsx) */
  if (isIOSWeChat) {
    /* no navigation at all there: reload in place, main.tsx reopens the screen kept in sessionStorage */
    try {
      if (href) sessionStorage.setItem("tiros.wxpath", href)
    } catch {}
    window.location.reload()
  } else if (href) window.location.assign(href)
  else window.location.reload()
}

/** a navigation is about to happen: if a new build is known and nothing is in flight, load the target in full.
    Returns true when the page is being reloaded (the caller may skip its own navigation). */
export function updateOnNavigate(href?: string): boolean {
  if (reloading) return true
  /* a tab switch or page push inside the app (no href) no longer reloads: that full load mid-use felt janky
     (12-12). Hashed files of older releases stay on the CDN, so the open page keeps working; the new build is
     applied while the page is in the background (HIDDEN_SWAP) or on the next open (the service worker already
     holds the new shell). Router navigations between top-level pages (href) still switch. */
  if (!href) return false
  if (!pending() || busy() || !guardOk()) return false
  void reload(href)
  return true
}

/** the app shell registers what to carry over a reload (tab, top page, drafts) */
export function setResumeSnapshot(f: () => Resume) {
  snapshot = f
}

/** read once at start: what the page had before an update reload */
export function takeResume(): Resume | null {
  try {
    const v = sessionStorage.getItem(RESUME)
    if (!v) return null
    sessionStorage.removeItem(RESUME)
    return JSON.parse(v) as Resume
  } catch {
    return null
  }
}

/** a chunk or stylesheet failed: if a new build is out, this page can't continue on the old one */
async function onLoadFailure() {
  if (reloading || BUILD === "dev") return
  if ((await check(true)) && guardOk()) void reload()
}

function countWrites() {
  const send = XMLHttpRequest.prototype.send
  XMLHttpRequest.prototype.send = function (
    this: XMLHttpRequest,
    body?: Document | XMLHttpRequestBodyInit | null,
  ) {
    if (body != null) {
      writes++
      this.addEventListener("loadend", () => writes--, { once: true })
    }
    return send.call(this, body)
  }
  const f = window.fetch
  window.fetch = (input: RequestInfo | URL, init?: RequestInit) => {
    const m = (
      init?.method ?? (input instanceof Request ? input.method : "GET")
    ).toUpperCase()
    if (m === "GET" || m === "HEAD") return f.call(window, input, init)
    writes++
    return f.call(window, input, init).finally(() => writes--)
  }
}

function showDone() {
  let d: { from?: string; to?: string } = {}
  try {
    d = JSON.parse(sessionStorage.getItem(DONE) || "{}")
  } catch {}
  if (!d.to || d.to !== BUILD || d.from === BUILD) return
  sessionStorage.setItem(DONE, JSON.stringify({ ...d, from: BUILD }))
  const el = document.createElement("div")
  el.textContent = "已更新到新版本"
  el.setAttribute("role", "status")
  el.style.cssText =
    "position:fixed;left:50%;bottom:calc(env(safe-area-inset-bottom,0px) + 88px);transform:translateX(-50%);" +
    "z-index:2147483000;padding:6px 12px;border-radius:999px;font:13px/1.4 system-ui,sans-serif;" +
    "background:rgba(20,20,24,.72);color:#fff;pointer-events:none;opacity:0;transition:opacity .3s"
  document.body.append(el)
  requestAnimationFrame(() => {
    el.style.opacity = "1"
  })
  window.setTimeout(() => {
    el.style.opacity = "0"
    window.setTimeout(() => el.remove(), 400)
  }, 2200)
}

export function installAppUpdate() {
  if (BUILD === "dev") return
  countWrites()
  window.setTimeout(showDone, 1200)

  /* a freshly loaded page runs the newest build: a waiting worker can take over now */
  window.addEventListener("load", () => {
    /* the service worker answers the page from its cache at once (public/sw.js), so this page may be the
       previous release: learn about a newer one right away, it is applied at the next navigation */
    window.setTimeout(() => void check(true), 2500)
    void navigator.serviceWorker
      ?.getRegistration()
      .then((g) => g?.waiting?.postMessage({ type: "tiros-activate" }))
      .catch(() => undefined)
  })

  /* a lazy chunk or its CSS failed (Vite's preload). On live builds with the CDN public/boot.js handles it
     first (reload from our own server) and marks the event handled. */
  window.addEventListener("vite:preloadError", (e) => {
    if (!e.defaultPrevented) void onLoadFailure()
  })
  /* a stylesheet added outside Vite's preload (boot.js, prefetch) failed */
  window.addEventListener(
    "error",
    (e) => {
      const t = e.target
      if (
        t instanceof HTMLLinkElement &&
        /stylesheet|preload|modulepreload/.test(t.rel) &&
        /\/assets\//.test(t.href)
      )
        void onLoadFailure()
    },
    true,
  )

  const onVisible = async () => {
    const away = hiddenAt ? Date.now() - hiddenAt : 0
    hiddenAt = 0
    const fresh = await check(away > 0)
    if (fresh && away > HIDDEN_LONG && !typing() && !busy() && guardOk())
      void reload()
  }
  /* in the background for HIDDEN_SWAP with a new build known: swap now, unseen, so coming back shows it */
  let swapT = 0
  document.addEventListener("visibilitychange", () => {
    window.clearTimeout(swapT)
    if (document.visibilityState === "hidden") {
      hiddenAt = Date.now()
      swapT = window.setTimeout(() => {
        if (
          document.visibilityState === "hidden" &&
          pending() &&
          !typing() &&
          !busy() &&
          guardOk()
        )
          void reload()
      }, HIDDEN_SWAP)
    } else void onVisible()
  })
  window.addEventListener("focus", () => void check())
  window.setInterval(() => {
    if (document.visibilityState === "visible") void check(true)
  }, CHECK_EVERY)
}
