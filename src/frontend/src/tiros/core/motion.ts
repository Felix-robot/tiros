/* Motion from the Tiros V9 prototype: Glisse's spring integrator, the spring tiers, and a small animate helper.
   Springs are critically damped (no overshoot) unless a gesture throws them. */

import type { GlisseSpring } from "../vendor/glisse"
import { createSpring } from "../vendor/glisse-spring.js"
import { getPrefs } from "./prefs"

export const SPRING = {
  slide: [1024, 58.9],
  lift: [676, 47.8],
  slideDrag: [2500, 94],
  liftDrag: [576, 44.2],
  settle: [380, 39],
  thrown: [380, 33],
  drawer: [420, 41],
  swipe: [520, 46],
  menuOpen: [600, 46],
  menuClose: [340, 36],
  dialog: [520, 38],
  pop: [560, 42],
} as const satisfies Record<string, readonly [number, number]>

export type SpringTier = readonly [number, number]

export const reduce = () =>
  !getPrefs().motion ||
  window.matchMedia("(prefers-reduced-motion: reduce)").matches

export const clamp01 = (v: number) => Math.min(1, Math.max(0, v))
export const lerp = (a: number, b: number, t: number) => a + (b - a) * t
export const sleep = (ms: number) =>
  new Promise<void>((r) => window.setTimeout(r, ms))

/** Glisse's spring; with motion off it lands at once, as the system setting does. */
export function spring(
  v: number,
  [k, d]: SpringTier,
  paint: (v: number) => void,
): GlisseSpring {
  const sp = createSpring(v, k, d, paint)
  const set = sp.set.bind(sp)
  sp.set = (t: number, instant?: boolean, vel?: number) =>
    set(t, !!instant || reduce(), vel)
  return sp
}

/** one-shot spring: resolves when it lands */
export function springValue(
  from: number,
  to: number,
  onUpdate: (v: number) => void,
  o: { k?: number; d?: number } = {},
): Promise<void> {
  return new Promise((res) => {
    if (reduce()) {
      onUpdate(to)
      res()
      return
    }
    const sp = spring(from, [o.k ?? 300, o.d ?? 32], (v) => {
      onUpdate(v)
      if (v === to) res()
    })
    sp.set(to)
  })
}

type Frames = Partial<Record<"x" | "y" | "scale" | "opacity", [number, number]>>

const tf = (k: { x?: number; y?: number; scale?: number }) =>
  `translate(${k.x ?? 0}px,${k.y ?? 0}px) scale(${k.scale ?? 1})`

/** Animate transform/opacity on a spring (k stiffness, d damping) or, with css, a short eased tween. */
export function anim(
  el: HTMLElement | null | undefined,
  frames: Frames,
  o: {
    k?: number
    d?: number
    css?: boolean
    dur?: number
    delay?: number
  } = {},
): Promise<void> {
  if (!el) return Promise.resolve()
  const from: Record<string, number> = {}
  const to: Record<string, number> = {}
  for (const [key, pair] of Object.entries(frames)) {
    if (!pair) continue
    from[key] = pair[0]
    to[key] = pair[1]
  }
  const moves = ["x", "y", "scale"].some((k) => k in to)
  if (reduce()) {
    if ("opacity" in to) el.style.opacity = String(to.opacity)
    el.style.transform = moves ? tf(to) : ""
    return Promise.resolve()
  }
  if (o.css) {
    const kf: Keyframe[] = [{}, {}]
    if (moves) {
      kf[0].transform = tf(from)
      kf[1].transform = tf(to)
    }
    if ("opacity" in from) {
      kf[0].opacity = from.opacity
      kf[1].opacity = to.opacity
    }
    const a = el.animate(kf, {
      duration: o.dur ?? 240,
      delay: o.delay ?? 0,
      easing: "cubic-bezier(.23,1,.32,1)",
      fill: "forwards",
    })
    return a.finished.then(
      () => {
        if ("opacity" in to) el.style.opacity = String(to.opacity)
        if (moves) el.style.transform = tf(to)
        a.cancel()
      },
      () => {},
    )
  }
  const paint = (t: number) => {
    const cur: Record<string, number> = {}
    for (const key of Object.keys(to)) cur[key] = lerp(from[key], to[key], t)
    if (moves) el.style.transform = tf(cur)
    if ("opacity" in cur) el.style.opacity = String(clamp01(cur.opacity))
  }
  paint(0)
  const run = () =>
    Promise.race([
      springValue(0, 1, paint, { k: o.k ?? 420, d: o.d ?? 36 }),
      sleep(1200),
    ]).then(() => paint(1))
  return o.delay ? sleep(o.delay).then(run) : run()
}

/** The framed desktop view scales the phone down; pointer deltas are divided by this. */
export function scaleF(): number {
  if (window.matchMedia("(max-width:760px)").matches) return 1
  const ph = document.querySelector<HTMLElement>(".phone")
  const s = ph ? getComputedStyle(ph).getPropertyValue("--fs") : ""
  return Number.parseFloat(s) || 1
}

/** element rect in the phone's own (unscaled) coordinates */
export function phoneRect(el: Element) {
  const ph = document.querySelector(".phone")
  const pr = ph?.getBoundingClientRect() ?? { left: 0, top: 0 }
  const s = scaleF()
  const a = el.getBoundingClientRect()
  return {
    x: (a.left - pr.left) / s,
    y: (a.top - pr.top) / s,
    w: a.width / s,
    h: a.height / s,
  }
}
