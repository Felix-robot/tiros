/* The Tiros app shell: the phone surface (framed on a desktop, full screen on a phone), the screen stack,
   the tab bar, overlays and toasts. Everything under `/` after sign-in renders here. */
import { useQueryClient } from "@tanstack/react-query"
import {
  type ReactNode,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
} from "react"
import {
  setResumeSnapshot,
  takeResume,
  updateOnNavigate,
} from "@/lib/appUpdate"
import { isIOSWeChat } from "@/lib/platform"
import { useMe } from "./api/me"
import { openDrawer, SB } from "./core/drawer"
import { installGlass } from "./core/glass"
import { InstallHint } from "./core/installHint"
import { shell } from "./core/kit"
import {
  closeLayer,
  gesture,
  LayerHost,
  layerKind,
  ToastHost,
} from "./core/layers"
import { clamp01, reduce, scaleF } from "./core/motion"
import {
  asTab,
  Nav,
  NavProvider,
  type Route,
  Stage,
  type Tab,
  useNav,
  useNavState,
} from "./core/nav"
import { getPrefs, usePrefs } from "./core/prefs"
import { fitPhone, loadFallbackFonts, TirosSurface } from "./core/surface"
import { TabBar } from "./core/tabbar"
import { applyTheme } from "./core/theme"
import "./screens"
import { useNotifUnread } from "./api/notifs"
import { useMsgsUnread } from "./screens/msgs/rows"
import { Coach } from "./screens/tiros/coach"

/** the on-screen keyboard: docks ride above it, the tab bar steps aside */
function kbSync(phone: HTMLElement) {
  const vv = window.visualViewport
  if (!vv) return
  const kb = Math.max(
    0,
    Math.round(window.innerHeight - vv.height - vv.offsetTop),
  )
  const on = kb > 120 && window.matchMedia("(pointer:coarse)").matches
  phone.classList.toggle("kb", on)
  phone.style.setProperty("--kb", on ? `${kb}px` : "0px")
}

/** once the first screen is up and the page is idle: download (without running) the other screen groups,
    so the first tap on another tab or page doesn't wait for the network (build lists them in index.html) */
function prefetchScreens() {
  let id = 0
  const go = () => {
    try {
      const m = JSON.parse(
        document.getElementById("tiros-preload")?.textContent || "{}",
      ) as { groups?: string[] }
      for (const p of m.groups ?? []) {
        /* from where this chunk came from: the CDN in live builds, or our own server (vite.config.ts) */
        const h = new URL(p.replace(/^\/assets\//, "./"), import.meta.url).href
        if (document.querySelector(`link[href="${h}"]`)) continue
        const l = document.createElement("link")
        /* always CORS, like Vite's own loads of the same file: a no-cors copy in the HTTP cache has no
           Access-Control-Allow-Origin and makes Vite's later crossorigin load of it fail */
        l.crossOrigin = ""
        if (h.endsWith(".css")) {
          l.rel = "preload"
          l.as = "style"
        } else l.rel = "modulepreload"
        l.href = h
        document.head.append(l)
      }
    } catch {
      /* only a head start */
    }
  }
  const t = window.setTimeout(() => {
    if (typeof window.requestIdleCallback === "function")
      id = window.requestIdleCallback(go, { timeout: 3000 })
    else go()
  }, 1500)
  return () => {
    window.clearTimeout(t)
    if (id) window.cancelIdleCallback?.(id)
  }
}

function Counts() {
  const msgs = useMsgsUnread()
  const me = useMe()
  /* 新关注 counts on 消息, 互动 (comments, replies) on 发现 (12-12 CTO) */
  const n = useNotifUnread(!!me.id).data
  return (
    <TabBar counts={{ msgs: msgs + (n?.social ?? 0), feed: n?.posts ?? 0 }} />
  )
}

/** browser back / the Android back gesture: closes an overlay or goes back one page, never leaves the app.
    Not on iOS WeChat: the history entry it adds makes WeChat show its back/forward toolbar at the bottom for
    good (main.tsx). There the app's own back buttons go back; an edge swipe closes the page instead. */
function useBackTrap(nav: Nav) {
  useEffect(() => {
    if (isIOSWeChat) return
    let trapped = false
    let ignore = false
    const want = () => nav.stack.length > 0
    const sync = () => {
      if (want() && !trapped) {
        window.history.pushState(
          { ...(window.history.state ?? {}), tirosTrap: true },
          "",
        )
        trapped = true
      } else if (!want() && trapped && !layerKind()) {
        trapped = false
        ignore = true
        window.history.back()
      }
    }
    const onPop = () => {
      if (ignore) {
        ignore = false
        return
      }
      if (!trapped) return
      trapped = false
      if (layerKind()) void closeLayer()
      else if (nav.stack.length) void nav.pop()
      window.setTimeout(sync, 450)
    }
    window.addEventListener("popstate", onPop)
    const unsub = nav.subscribe(() => window.setTimeout(sync, 0))
    return () => {
      window.removeEventListener("popstate", onPop)
      unsub()
    }
  }, [nav])
}

/** a link that arrived before sign-in (shared post, profile, group code) opens once the app is up */
function usePendingLinks() {
  const nav = useNav()
  useEffect(() => {
    const take = (k: string) => {
      const v = sessionStorage.getItem(k)
      if (v) sessionStorage.removeItem(k)
      return v
    }
    const code = take("tiros.pendingInviteCode")
    const post = take("tiros.pendingPost")
    const profile = take("tiros.pendingProfile")
    take("tiros.pendingInvite")
    const r: Route | null = code
      ? { n: "joincode", id: code }
      : post
        ? { n: "post", id: post }
        : profile
          ? { n: "person", id: profile }
          : null
    if (r) {
      Coach.hold(2500)
      window.setTimeout(() => void nav.push(r), 300)
    }
  }, [nav])
}

function Shell({ children }: { children: ReactNode }) {
  const nav = useNav()
  const prefs = usePrefs()
  const phoneRef = useRef<HTMLDivElement>(null)
  const qc = useQueryClient()
  useNavState()
  usePendingLinks()
  useBackTrap(nav)

  useLayoutEffect(() => {
    const ph = phoneRef.current
    if (ph) applyTheme(ph, prefs, reduce())
  }, [prefs])

  useEffect(() => {
    const ph = phoneRef.current
    if (!ph) return
    const off = installGlass(ph)
    const fit = () => fitPhone(ph)
    fit()
    window.addEventListener("resize", fit)
    const kb = () => kbSync(ph)
    window.visualViewport?.addEventListener("resize", kb)
    window.visualViewport?.addEventListener("scroll", kb)
    const mq = window.matchMedia("(prefers-color-scheme: dark)")
    const scheme = () => applyTheme(ph, getPrefs(), reduce())
    mq.addEventListener?.("change", scheme)
    /* a drag just ended: swallow the click it would make */
    const click = (e: MouseEvent) => {
      if (gesture.suppressClick) {
        e.stopPropagation()
        e.preventDefault()
      }
    }
    ph.addEventListener("click", click, true)
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || layerKind()) return
      if (nav.stack.length) void nav.pop()
    }
    window.addEventListener("keydown", key)
    /* edge swipe on a root page opens the drawer; the gesture is tracked, then handed to the spring */
    let edge: {
      id: number
      x0: number
      y0: number
      drag: boolean
      t: number
      p?: number
      v?: number
    } | null = null
    const down = (e: PointerEvent) => {
      if (layerKind() || nav.stack.length || !e.isPrimary || e.button !== 0)
        return
      if ((e.target as Element).closest?.(".chbar-in")) return
      const r = ph.getBoundingClientRect()
      const s = scaleF()
      const x = (e.clientX - r.left) / s
      if (x > 20 || (e.clientY - r.top) / s < 100) return
      edge = {
        id: e.pointerId,
        x0: e.clientX,
        y0: e.clientY,
        drag: false,
        t: performance.now(),
      }
    }
    const move = (e: PointerEvent) => {
      if (!edge || edge.id !== e.pointerId) return
      const s = scaleF()
      const dx = (e.clientX - edge.x0) / s
      const dy = (e.clientY - edge.y0) / s
      if (!edge.drag) {
        if (Math.abs(dy) > 10 && Math.abs(dy) > Math.abs(dx)) {
          edge = null
          return
        }
        if (dx < 10) return
        edge.drag = true
        openDrawer({ from: 0 })
      }
      if (SB) {
        const p = clamp01(dx / SB.W)
        SB.sp.stop()
        SB.paint(p)
        SB.sp.set(p, true)
        edge.p = p
        edge.v = dx / Math.max(1, performance.now() - edge.t)
      }
    }
    const up = (e: PointerEvent) => {
      if (!edge || edge.id !== e.pointerId) return
      const g = edge
      edge = null
      if (!g.drag || !SB) return
      gesture.suppressClick = true
      window.setTimeout(() => (gesture.suppressClick = false), 60)
      if ((g.p ?? 0) > 0.35 || (g.v ?? 0) > 0.5) SB.sp.set(1)
      else void closeLayer()
    }
    document.addEventListener("pointerdown", down, true)
    document.addEventListener("pointermove", move, true)
    document.addEventListener("pointerup", up, true)
    return () => {
      off()
      window.removeEventListener("resize", fit)
      window.visualViewport?.removeEventListener("resize", kb)
      window.visualViewport?.removeEventListener("scroll", kb)
      mq.removeEventListener?.("change", scheme)
      ph.removeEventListener("click", click, true)
      window.removeEventListener("keydown", key)
      document.removeEventListener("pointerdown", down, true)
      document.removeEventListener("pointermove", move, true)
      document.removeEventListener("pointerup", up, true)
    }
  }, [nav])

  useEffect(() => {
    /* the app came back to the foreground: fresh data */
    const vis = () => {
      if (document.visibilityState === "visible")
        void qc.invalidateQueries({
          queryKey: ["tiros"],
          refetchType: "active",
        })
    }
    document.addEventListener("visibilitychange", vis)
    return () => document.removeEventListener("visibilitychange", vis)
  }, [qc])

  return (
    <main className="app-stage">
      <div className="phone-frame">
        <div className="phone" ref={phoneRef}>
          {children}
          <InstallHint />
        </div>
      </div>
    </main>
  )
}

/** after an update reload (src/lib/appUpdate.ts): the tab, top page and drafts the page had */
const RESUMED = takeResume()

/** a new release is out: the next tab switch or page change loads the new build in full, keeping where the
    person was going and what they had typed */
function useUpdateOnNav(nav: Nav) {
  useEffect(() => {
    setResumeSnapshot(() => ({
      tab: nav.tab,
      top: nav.stack[nav.stack.length - 1],
      drafts: nav.drafts,
    }))
    /* switchTab loads the screen group first if it isn't in yet */
    /* asTab: a tab saved by an older build (通讯录 was "contacts") maps to its current id */
    const tab = asTab(RESUMED?.tab)
    const top = RESUMED?.top as Route | undefined
    if (RESUMED) RESUMED.tab = RESUMED.top = undefined
    if (tab && (tab !== nav.tab || top?.n))
      nav.switchTab(tab, top?.n ? top : undefined)
    let prev = nav.get()
    return nav.subscribe(() => {
      const s = nav.get()
      const moved = s.tab !== prev.tab || s.stack !== prev.stack
      prev = s
      if (moved) updateOnNavigate()
    })
  }, [nav])
}

export function TirosApp({ initialTab = "tiros" }: { initialTab?: Tab }) {
  const nav = useMemo(() => {
    const n = new Nav(asTab(initialTab) ?? "tiros")
    if (RESUMED?.drafts) Object.assign(n.drafts, RESUMED.drafts)
    return n
  }, [initialTab])
  useUpdateOnNav(nav)
  loadFallbackFonts()
  useEffect(() => prefetchScreens(), [])
  useEffect(() => {
    nav.closeLayer = (now) => void closeLayer(now)
    shell.openDrawer = () => openDrawer()
    /* test hook: with localStorage tiros-debug=1, scripts can drive the stack (window.__tirosNav.push({...})) */
    if (localStorage.getItem("tiros-debug") === "1")
      (window as unknown as { __tirosNav?: Nav }).__tirosNav = nav
    /* the admin pages load Tailwind's base styles, which would restyle the app: start clean once */
    if (
      getComputedStyle(document.documentElement)
        .getPropertyValue("--color-sidebar")
        .trim()
    )
      window.location.reload()
  }, [nav])
  return (
    <NavProvider nav={nav}>
      <Shell>
        <Stage />
        <Counts />
        <LayerHost />
        <ToastHost />
      </Shell>
    </NavProvider>
  )
}

export { prefetchHome } from "./api/prefetch"
export { TirosSurface }
