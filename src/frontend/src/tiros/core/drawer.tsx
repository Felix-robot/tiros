/* Global Sidebar (V9 account drawer): slides in from the left edge; the page it came from moves aside by a third
   of the drawer and dims. One progress value p (0…1) drives the drawer, the page offset and the scrim, so a drag
   mid-way keeps them together. The page underneath is never re-rendered. */
import { useLayoutEffect, useRef } from "react"
import { useFollowSummary, useMe } from "../api/me"
import type { GlisseSpring } from "../vendor/glisse"
import { Ico, type IconName } from "./icons"
import { Av } from "./kit"
import {
  closeLayer,
  openLayer,
  registerLayerCtl,
  suppressNextClick,
} from "./layers"
import { clamp01, reduce, SPRING, scaleF, spring } from "./motion"
import { type Route, useNav } from "./nav"
import { setPrefs, usePrefs } from "./prefs"
import { isDark } from "./theme"

const rubber = (past: number, room: number) =>
  (1 - 1 / ((past * 0.55) / room + 1)) * room

/** the open drawer, for the edge swipe that is still driving it */
export let SB: {
  paint: (p: number) => void
  sp: GlisseSpring
  W: number
  t0: number
} | null = null

const fmtN = (n: number | undefined) =>
  n == null ? "–" : n >= 10000 ? `${(n / 10000).toFixed(1)}万` : String(n)

function DrawerBody() {
  const me = useMe()
  const nav = useNav()
  const prefs = usePrefs()
  const fol = useFollowSummary(me.id)
  const dark = isDark(prefs)
  const go = (r: Route) => {
    /* a second tap on the menu button lands where the account row appears: ignore taps in the first 300 ms */
    if (!SB || performance.now() - SB.t0 < 300 || nav.busy) return
    /* the destination replaces the page under the drawer at once, then the drawer retracts and reveals it */
    nav.jump(r, true)
    void closeLayer()
  }
  const row = (icon: IconName, label: string, r: Route) => (
    <button type="button" className="gsb-row" onClick={() => go(r)}>
      <Ico n={icon} />
      <span>{label}</span>
    </button>
  )
  return (
    <div className="gsb-in">
      <div className="gsb-top">
        <button
          type="button"
          className="gsb-who"
          aria-label={`${me.name}，个人主页`}
          onClick={() => go({ n: "me" })}
        >
          <Av name={me.name} src={me.avatarUrl} cls="lg" self />
          <span className="gsb-id">
            <b>{me.name}</b>
            {me.handle ? (
              <small className="gsb-handle">@{me.handle}</small>
            ) : null}
          </span>
        </button>
        <button
          type="button"
          className="circle bare gsb-qr"
          aria-label="我的二维码"
          onClick={() => go({ n: "qr" })}
        >
          <Ico n="qr" />
        </button>
      </div>
      <div className="fol gsb-fol">
        <button
          type="button"
          className="press"
          onClick={() =>
            go({ n: "follows", id: me.id, p: { which: "following" } })
          }
        >
          <b>{fmtN(fol.data?.following_count)}</b>
          <span>正在关注</span>
        </button>
        <button
          type="button"
          className="press"
          onClick={() =>
            go({ n: "follows", id: me.id, p: { which: "followers" } })
          }
        >
          <b>{fmtN(fol.data?.followers_count)}</b>
          <span>关注者</span>
        </button>
      </div>
      <nav className="gsb-nav" aria-label="账户">
        {row("bookmark", "收藏", { n: "saved" })}
        {row("gear", "设置", { n: "settings" })}
        {me.isAdmin ? row("shield", "管理后台", { n: "admin" }) : null}
      </nav>
      <footer className="gsb-foot">
        <button
          type="button"
          className="gsb-help"
          onClick={() => go({ n: "help" })}
        >
          <Ico n="help" />
          <span>帮助中心</span>
        </button>
        <button
          type="button"
          className="circle bare"
          aria-label={dark ? "切换到浅色" : "切换到深色"}
          onClick={() => setPrefs({ theme: dark ? "light" : "dark" })}
        >
          <Ico n={dark ? "sun" : "moon"} />
        </button>
      </footer>
    </div>
  )
}

function Drawer({ from = 0, v = 0 }: { from?: number; v?: number }) {
  const sideRef = useRef<HTMLElement>(null)
  const scrimRef = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const side = sideRef.current
    const scrim = scrimRef.current
    const stage = document.querySelector<HTMLElement>("#stage")
    const dock = document.querySelector<HTMLElement>(".phone .tabdock")
    if (!side || !scrim) return
    const W = side.offsetWidth
    const PUSH = W * 0.32
    const paint = (p: number) => {
      side.style.transform = `translateX(${(p - 1) * W}px)`
      const off = `translateX(${p * PUSH}px)`
      if (stage) stage.style.transform = off
      if (dock) dock.style.transform = off
      scrim.style.opacity = String(clamp01(p))
    }
    let done: (() => void) | null = null
    const sp = spring(from, SPRING.drawer, (p) => {
      paint(p)
      if (done && p <= 0.001) done()
    })
    paint(from)
    SB = { paint, sp, W, t0: performance.now() }
    sp.set(1, false, v)
    let g: {
      id: number
      x0: number
      y0: number
      drag: boolean
      p?: number
      samples: [number, number][]
    } | null = null
    const start = (e: PointerEvent, capture?: HTMLElement) => {
      if (!e.isPrimary) return
      g = {
        id: e.pointerId,
        x0: e.clientX,
        y0: e.clientY,
        drag: false,
        samples: [[performance.now(), e.clientX]],
      }
      if (capture)
        try {
          capture.setPointerCapture(e.pointerId)
        } catch {
          /* ignore */
        }
    }
    const move = (e: PointerEvent) => {
      if (!g || g.id !== e.pointerId) return
      const s = scaleF()
      const dx = (e.clientX - g.x0) / s
      const dy = (e.clientY - g.y0) / s
      if (!g.drag) {
        if (Math.abs(dx) > 8 && Math.abs(dx) > Math.abs(dy) * 1.2) {
          g.drag = true
          sp.stop()
          try {
            side.setPointerCapture(e.pointerId)
          } catch {
            /* ignore */
          }
        } else return
      }
      let p = 1 + dx / W
      if (p > 1) p = 1 + rubber((p - 1) * W, 40) / W
      paint(Math.max(0, p))
      sp.set(Math.max(0, p), true)
      g.p = p
      g.samples.push([performance.now(), e.clientX])
      if (g.samples.length > 6) g.samples.shift()
    }
    const up = (e: PointerEvent) => {
      if (!g || g.id !== e.pointerId) return
      const gg = g
      g = null
      if (!gg.drag) return
      suppressNextClick()
      const s = scaleF()
      const [t0, x0] = gg.samples[0]
      const [t1, x1] = gg.samples[gg.samples.length - 1]
      const vel = ((x1 - x0) / s / Math.max(1, t1 - t0) / W) * 1000
      if (((gg.p ?? 1) < 0.5 && vel < 1) || vel < -1.2)
        void closeLayer(false, vel)
      else sp.set(1, false, vel)
    }
    const sideDown = (e: PointerEvent) => start(e)
    const scrimDown = (e: PointerEvent) => start(e, scrim)
    side.addEventListener("pointerdown", sideDown)
    side.addEventListener("pointermove", move)
    side.addEventListener("pointerup", up)
    side.addEventListener("pointercancel", up)
    scrim.addEventListener("pointerdown", scrimDown)
    scrim.addEventListener("pointermove", move)
    scrim.addEventListener("pointerup", up)
    scrim.addEventListener("pointercancel", up)
    const ctl = {
      close: (vel?: number) =>
        new Promise<void>((res) => {
          done = () => {
            done = null
            res()
          }
          sp.set(0, false, vel ?? 0)
          if (reduce()) res()
        }),
      stop: () => sp.stop(),
      after: () => {
        sp.stop()
        if (stage) stage.style.transform = ""
        if (dock) dock.style.transform = ""
        SB = null
      },
    }
    registerLayerCtl(ctl)
    side.focus({ preventScroll: true })
    return () => {
      sp.stop()
      side.removeEventListener("pointerdown", sideDown)
      side.removeEventListener("pointermove", move)
      side.removeEventListener("pointerup", up)
      side.removeEventListener("pointercancel", up)
      scrim.removeEventListener("pointerdown", scrimDown)
      scrim.removeEventListener("pointermove", move)
      scrim.removeEventListener("pointerup", up)
      scrim.removeEventListener("pointercancel", up)
    }
  }, [from, v])
  return (
    <>
      {/* biome-ignore lint/a11y/noStaticElementInteractions lint/a11y/useKeyWithClickEvents: the scrim is a pointer target only; Escape closes every layer */}
      <div
        className="scrim sb-scrim"
        ref={scrimRef}
        onClick={() => void closeLayer()}
      />
      <aside
        className="gsb"
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-label="账户"
        ref={sideRef}
      >
        <DrawerBody />
      </aside>
    </>
  )
}

export function openDrawer(o: { from?: number; v?: number } = {}) {
  if (SB) return
  openLayer(<Drawer from={o.from} v={o.v} />, "sidebar")
}
