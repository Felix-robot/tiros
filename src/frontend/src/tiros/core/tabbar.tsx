/* TabBar (V9): four sections, icon only (each has an accessible name). The lens follows a drag; a tap just moves it. */
import { useLayoutEffect, useRef } from "react"
import type { GlisseSpring } from "../vendor/glisse"
import { Ico, type IconName } from "./icons"
import { Badge } from "./kit"
import { clamp01, reduce, SPRING, scaleF, spring } from "./motion"
import { type Tab, useNav, useNavState } from "./nav"

export const TABS: [Tab, IconName, string][] = [
  ["tiros", "star4", "Tiro"],
  ["feed", "compass", "发现"],
  ["msgs", "chat", "消息"],
  ["mine", "person", "我"],
]

export function TabBar({ counts }: { counts: Partial<Record<Tab, number>> }) {
  const nav = useNav()
  const s = useNavState()
  const navRef = useRef<HTMLElement>(null)
  const ctl = useRef<{
    xs: GlisseSpring
    ls: GlisseSpring
    slot: () => number
  } | null>(null)
  const first = useRef(true)
  const show = s.stack.length === 0

  useLayoutEffect(() => {
    const el = navRef.current
    if (!el) return
    const lens = el.querySelector<HTMLElement>(".tab-lens")
    const tabs = [...el.querySelectorAll<HTMLButtonElement>(".tab")]
    if (!lens || tabs.length < 2) return
    const st = { x: 0, lift: 0 }
    const slot = () => tabs[1].offsetLeft - tabs[0].offsetLeft
    const paint = () => {
      const w = lens.offsetWidth || 60
      const h = lens.offsetHeight || 48
      lens.style.transform = `translateX(${st.x}px) scale(${1 + (10 / w) * st.lift},${1 + (8 / h) * st.lift})`
      lens.style.setProperty("--lift", clamp01(st.lift).toFixed(3))
      el.toggleAttribute("data-lifted", st.lift > 0.02)
    }
    const xs = spring(0, SPRING.slide, (v) => {
      st.x = v
      paint()
    })
    const ls = spring(0, SPRING.lift, (v) => {
      st.lift = v
      paint()
    })
    ctl.current = { xs, ls, slot }
    let g: {
      id: number
      x: number
      anchor: number
      moved: boolean
      s: number
      to: number
    } | null = null
    let suppress = false
    const down = (e: PointerEvent) => {
      const t = (e.target as Element).closest(".tab")
      if (!t || !e.isPrimary || e.button !== 0) return
      const anchor = tabs.indexOf(t as HTMLButtonElement) * slot()
      g = {
        id: e.pointerId,
        x: e.clientX,
        anchor,
        moved: false,
        s: scaleF(),
        to: anchor,
      }
    }
    const move = (e: PointerEvent) => {
      if (!g || e.pointerId !== g.id) return
      const dx = (e.clientX - g.x) / g.s
      if (!g.moved) {
        if (Math.abs(dx) < 6) return
        g.moved = true
        el.setPointerCapture(e.pointerId)
        xs.tune(...SPRING.slideDrag)
        ls.tune(...SPRING.liftDrag)
        ls.set(1)
      }
      g.to = Math.max(0, Math.min(slot() * (tabs.length - 1), g.anchor + dx))
      xs.set(g.to)
    }
    const up = (e: PointerEvent) => {
      if (!g || e.pointerId !== g.id) return
      const moved = g.moved
      const i = moved
        ? Math.round(g.to / slot())
        : tabs.indexOf(
            (e.target as Element).closest(".tab") as HTMLButtonElement,
          )
      g = null
      xs.tune(...SPRING.slide)
      ls.tune(...SPRING.lift)
      ls.set(0)
      if (i < 0) return
      suppress = true
      window.setTimeout(() => (suppress = false), 0)
      nav.switchTab(TABS[i][0])
      if (moved) xs.set(TABS.findIndex((x) => x[0] === nav.tab) * slot())
    }
    const cancel = () => {
      if (!g) return
      g = null
      ls.set(0)
      xs.set(TABS.findIndex((x) => x[0] === nav.tab) * slot())
    }
    const click = (e: MouseEvent) => {
      const t = (e.target as Element).closest<HTMLButtonElement>(".tab")
      if (!t || suppress) return
      nav.switchTab(t.dataset.tab as Tab)
    }
    el.addEventListener("pointerdown", down)
    el.addEventListener("pointermove", move)
    el.addEventListener("pointerup", up)
    el.addEventListener("pointercancel", cancel)
    el.addEventListener("click", click)
    return () => {
      xs.stop()
      ls.stop()
      el.removeEventListener("pointerdown", down)
      el.removeEventListener("pointermove", move)
      el.removeEventListener("pointerup", up)
      el.removeEventListener("pointercancel", cancel)
      el.removeEventListener("click", click)
    }
  }, [nav])

  /* the lens goes under the current tab */
  useLayoutEffect(() => {
    const c = ctl.current
    if (!c) return
    const i = TABS.findIndex((x) => x[0] === s.tab)
    if (i >= 0) c.xs.set(i * c.slot(), first.current || reduce())
    first.current = false
  }, [s.tab])

  return (
    <div
      className={`tabdock${show || s.riding ? "" : " away"}`}
      inert={!(show || s.riding)}
    >
      <nav className="tabbar glass" aria-label="主导航" ref={navRef}>
        <span className="tab-lens" aria-hidden="true" />
        {TABS.map(([id, icon, label]) => {
          const n = counts[id] ?? 0
          const on = id === s.tab
          return (
            <button
              type="button"
              key={id}
              className={`tab${on ? " on" : ""}`}
              data-tab={id}
              aria-label={label + (n ? `，${n} 条未读` : "")}
              aria-current={on ? "page" : "false"}
              title={label}
            >
              <span className="ib">
                <Ico n={icon} />
                <Badge n={n} />
              </span>
            </button>
          )
        })}
      </nav>
    </div>
  )
}
