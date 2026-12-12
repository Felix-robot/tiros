/* Runs before the app (a plain script in index.html's head, so it is allowed by the CSP):
   1. the colour scheme of the loading screen follows the user's theme setting (core/prefs.ts "tiros-ui");
   2. preload the chunks this first screen needs (the list is written into index.html at build time by
      vite.config.ts routePreload): the app for a signed-in visit to /, the welcome or sign-in page otherwise;
   3. live builds (TIROS_ASSET_BASE): the hashed files come from a CDN in mainland China ("base" in the list) and
      this script adds the app's own script and stylesheet ("entry"), so it can fall back to our own server, which
      serves the same files under the same paths:
      - the entry script (with its imports) or stylesheet fails to load from the CDN -> load it again from our
        server, and stay on our server for LOCAL_FOR (localStorage tiros-asset-local);
      - a chunk fails later (vite:preloadError) -> reload the page once with ?asset=local;
      - ?asset=local forces our server, ?asset=cdn goes back to the CDN.
      Built files refer to each other by relative URLs, so everything follows where the entry script came from. */
;(() => {
  try {
    const t = JSON.parse(localStorage.getItem("tiros-ui") || "{}").theme
    if (
      t === "dark" ||
      (t === "system" && matchMedia("(prefers-color-scheme: dark)").matches)
    )
      document.documentElement.classList.add("dk")
  } catch {}
  let m = {}
  try {
    const el = document.getElementById("tiros-preload")
    if (el) m = JSON.parse(el.textContent)
  } catch {}
  const KEY = "tiros-asset-local"
  const LOCAL_FOR = 6 * 3600 * 1000
  const stayLocal = () => {
    try {
      localStorage.setItem(KEY, String(Date.now()))
    } catch {}
  }
  let base = m.base || ""
  if (base) {
    try {
      const u = new URL(location.href)
      const q = u.searchParams.get("asset")
      if (q) {
        if (q === "local") stayLocal()
        else localStorage.removeItem(KEY)
        if (q === "local") base = ""
        u.searchParams.delete("asset")
        history.replaceState(history.state, "", u.pathname + u.search + u.hash)
      }
      if (Date.now() - Number(localStorage.getItem(KEY) || 0) < LOCAL_FOR)
        base = ""
    } catch {}
  }
  const add = (href, kind, from, fallback) => {
    const el = document.createElement(kind === "js" ? "script" : "link")
    el.crossOrigin = ""
    if (kind === "js") {
      el.type = "module"
      el.src = from + href
    } else {
      el.rel = kind
      if (kind === "preload") el.as = "style"
      el.href = from + href
    }
    if (fallback && from)
      el.onerror = () => {
        stayLocal()
        if (kind === "js") base = ""
        el.remove()
        add(href, kind, "", false)
      }
    document.head.appendChild(el)
  }
  try {
    const p = location.pathname
    const signedIn = !!localStorage.getItem("access_token")
    const k =
      p === "/"
        ? signedIn
          ? "app"
          : "welcome"
        : { "/welcome": "welcome", "/login": "login", "/signup": "signup" }[p]
    const e = m.entry
    if (e) {
      for (const h of e.css) add(h, "stylesheet", base, true)
      for (const h of [e.js, ...e.pre]) add(h, "modulepreload", base)
    }
    for (const h of m[k] || [])
      add(h, h.endsWith(".css") ? "preload" : "modulepreload", base)
    /* a script added from here runs as soon as it arrives: wait for the page (#root) to be parsed */
    if (e) {
      const go = () => add(e.js, "js", base, true)
      if (document.readyState === "loading")
        document.addEventListener("DOMContentLoaded", go, { once: true })
      else go()
    }
  } catch {}
  addEventListener("vite:preloadError", (ev) => {
    if (!base) return
    ev.preventDefault()
    stayLocal()
    const u = new URL(location.href)
    u.searchParams.set("asset", "local")
    location.replace(u.href)
  })
})()
