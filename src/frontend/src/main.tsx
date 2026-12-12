import "./platform/appShell"
import {
  MutationCache,
  QueryCache,
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query"
import {
  createBrowserHistory,
  createMemoryHistory,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router"
import { AxiosError } from "axios"
import { lazy, StrictMode, Suspense } from "react"
import ReactDOM from "react-dom/client"
import { client } from "./client/client.gen"
import { ThemeProvider } from "./components/theme-provider"
import { installAppUpdate, updateOnNavigate } from "./lib/appUpdate"
import { clearPersisted, persistQueries, restoreQueries } from "./lib/persist"
import { isIOSWeChat } from "./lib/platform"
import { routeTree } from "./routeTree.gen"

client.setConfig({
  baseURL: import.meta.env.VITE_API_URL ?? "",
  auth: () => localStorage.getItem("access_token") || "",
})

// 只有「登录态失效」才清令牌回登录页。业务上的 403（比如对方关注列表不公开）不能把人踢出去。
const SESSION_ENDED = new Set([
  "HTTP_403:Could not validate credentials",
  "HTTP_404:User not found",
  "HTTP_400:Inactive user",
])
const handleApiError = (error: Error) => {
  if (!(error instanceof AxiosError) || !error.response) return
  const data = error.response.data as
    | { code?: string; detail?: unknown }
    | undefined
  const ended =
    error.response.status === 401 ||
    SESSION_ENDED.has(`${data?.code}:${data?.detail}`)
  if (ended && localStorage.getItem("access_token")) {
    localStorage.removeItem("access_token")
    clearPersisted()
    /* replace: no history entry (iOS WeChat would show its back/forward toolbar for good) */
    window.location.replace("/login")
  }
}
const queryClient = new QueryClient({
  queryCache: new QueryCache({
    onError: handleApiError,
  }),
  mutationCache: new MutationCache({
    onError: handleApiError,
  }),
})
/* last visit's data first, the fresh data behind it (lib/persist.ts) */
restoreQueries(queryClient)
persistQueries(queryClient)

/* the admin pages' toasts (sonner + icons): fetched after the first screen, never on its path */
const Toaster = lazy(() =>
  import("./components/ui/sonner").then((m) => ({ default: m.Toaster })),
)

/* WeChat on iOS shows a back/forward toolbar at the bottom once the page has a history entry to go back to,
   and it never goes away. There every router navigation (welcome -> sign-up, sign-in -> home…) replaces the
   current entry instead of adding one, so the page keeps a single entry and the toolbar never appears. The
   app's own back buttons don't use the browser history, so they keep working. Trade-off: on iOS WeChat the
   edge swipe there can't go back one screen; it leaves the page (WeChat closes it). Android and other
   browsers are unchanged. */
/* ?wxdiag=1: a small overlay that shows what the page did to the history (to debug WeChat's toolbar on a phone) */
if (/[?&]wxdiag=1/.test(window.location.search)) {
  const log: string[] = []
  const h = window.history
  const len0 = h.length
  const wrap = (name: "pushState" | "replaceState") => {
    const orig = h[name]
    h[name] = function (this: History, ...a: Parameters<History["pushState"]>) {
      log.push(`${name} ${String(a[2] ?? "")}`)
      return orig.apply(this, a)
    } as History["pushState"]
  }
  wrap("pushState")
  wrap("replaceState")
  window.addEventListener("DOMContentLoaded", () => {
    const box = document.createElement("pre")
    box.style.cssText =
      "position:fixed;left:4px;right:4px;top:4px;z-index:99999;background:#000c;color:#0f0;font:11px/1.4 monospace;padding:6px;white-space:pre-wrap;pointer-events:none;margin:0"
    document.body.appendChild(box)
    const draw = () => {
      box.textContent = `build ${__TIROS_BUILD__}\niosWX ${isIOSWeChat}\nhist start ${len0} now ${h.length}\nurl ${window.location.href}\nref ${document.referrer || "-"}\n${log.slice(-6).join("\n")}\n${navigator.userAgent}`
    }
    draw()
    window.setInterval(draw, 1000)
  })
}
if (isIOSWeChat) {
  /* lowest level: nothing on the page can add an entry (the router, the admin pages, anything else) */
  const replace = window.history.replaceState
  window.history.pushState = function (data, unused, url) {
    replace.call(this, data, unused, url)
  }
}
/* iOS WeChat also shows the toolbar after URL changes made with replaceState / location.replace on some
   versions. There the router keeps its screens in memory and never touches the address bar; the current
   screen is kept in sessionStorage so a reload (pull-to-refresh, update) comes back to it. */
const PATH_KEY = "tiros.wxpath"
const history = isIOSWeChat
  ? createMemoryHistory({
      initialEntries: [
        sessionStorage.getItem(PATH_KEY) ||
          window.location.pathname +
            window.location.search +
            window.location.hash,
      ],
    })
  : createBrowserHistory()
if (isIOSWeChat) history.push = history.replace
const router = createRouter({ routeTree, history })
if (isIOSWeChat) {
  router.subscribe("onResolved", (e) => {
    try {
      sessionStorage.setItem(PATH_KEY, e.toLocation.href)
    } catch {}
  })
  /* same-site plain links (《用户协议》…) go through the router instead of loading a new page */
  document.addEventListener(
    "click",
    (e) => {
      const a = (e.target as Element | null)?.closest?.(
        "a[href]",
      ) as HTMLAnchorElement | null
      if (!a || a.target === "_blank" || e.defaultPrevented) return
      const url = new URL(a.href, window.location.href)
      if (
        url.origin !== window.location.origin ||
        url.pathname.startsWith("/api")
      )
        return
      e.preventDefault()
      void router.navigate({ to: url.pathname + url.search + url.hash })
    },
    true,
  )
}
/* a new release is out (src/lib/appUpdate.ts): the next navigation loads its target in full on the new build */
installAppUpdate()
router.subscribe("onBeforeNavigate", (e) => {
  if (e.fromLocation && e.hrefChanged) updateOnNavigate(e.toLocation.href)
})
// Signed in: start fetching the app itself right away instead of after the route chunk (one round trip
// less on slow links to the Hong Kong server). Signed out, the welcome and sign-in pages don't need it.
// Its first screen's data is asked for in one go as soon as that code is in (tiros/api/prefetch.ts).
if (localStorage.getItem("access_token"))
  void import("./tiros/App").then((m) => m.prefetchHome(queryClient))
/* Repeat visits: the service worker (public/sw.js) keeps the app's files on the device. Registered once the
   page has loaded, so it never competes with the first screen; skipped where unsupported (e.g. WeChat on iOS). */
if ("serviceWorker" in navigator && window.isSecureContext) {
  window.addEventListener("load", () => {
    window.setTimeout(() => {
      navigator.serviceWorker
        .register("/sw.js")
        .then(async (reg) => {
          const sw =
            reg.active ??
            (await navigator.serviceWorker.ready.then((r) => r.active))
          const urls = performance
            .getEntriesByType("resource")
            .map((e) => e.name)
            .filter((u) =>
              /\/(assets|vendor|fonts)\//.test(new URL(u).pathname),
            )
          sw?.postMessage({ type: "tiros-warm", urls })
        })
        .catch(() => undefined)
    }, 3000)
  })
}
declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router
  }
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ThemeProvider defaultTheme="dark" storageKey="vite-ui-theme">
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
        <Suspense fallback={null}>
          <Toaster richColors closeButton />
        </Suspense>
      </QueryClientProvider>
    </ThemeProvider>
  </StrictMode>,
)
