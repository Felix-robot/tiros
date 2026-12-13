/* First-run guide (V9 Coach marks): one spotlight that lives through the whole guide.
   A single window (the hole of one dim layer) starts as the whole screen, closes onto the first target, then travels
   from target to target, changing position, size and corner radius on the way (geometry interpolation with a light
   overshoot). Text comes after the window has settled. The layer takes every touch, so nothing underneath can be
   triggered; the touch indicator only shows how a control is used. State: idle → entering → focus → moving → leaving.

   Shown once per account on this device (localStorage, keyed by user id), after the Tiros page has laid out. When the
   user's own profile is still empty, the last card leads to 编辑资料 (「去完善资料」 / 「以后再说」).
   Styles: .coach / .co-* in styles/tiros.css (V9, unchanged). */
import type { PublicProfileView } from "@/client"
import { authFetch } from "../../api/base"
import { layerKind } from "../../core/layers"
import { reduce, scaleF, sleep } from "../../core/motion"
import type { Nav, Route } from "../../core/nav"

interface Step {
  t: string
  d: string
  sel: string[]
  pad: number
  tap?: boolean
  round?: boolean
}
interface Geo {
  x: number
  y: number
  w: number
  h: number
  r: number
}

const STEPS: Step[] = [
  {
    t: "告诉 Tiro 你缺什么人",
    d: "用一句话说清楚想做的事和缺的角色，Tiro 会从公开的主页里找合适的人。",
    sel: [".tiros-scr .dock .inbox"],
    pad: 6,
  },
  {
    t: "你的 Tiro",
    d: "点它进入资料页：编辑形象和名称，查看它的人设和记忆。",
    sel: [".tiros-scr .pa-head .agent-av"],
    pad: 10,
    tap: true,
    round: true,
  },
  {
    t: "对话记录",
    d: "右上角是过去的对话和你发出去的需求。",
    sel: [".tiros-scr .hdr-side.r .circle"],
    pad: 6,
  },
  {
    t: "发现、消息和我",
    d: "底部切换：发现里看大家在做什么，消息里是私聊和群聊，「我」里是你的主页、关注、通知和设置。",
    sel: [".tab[data-tab=feed]", ".tab[data-tab=msgs]", ".tab[data-tab=mine]"],
    pad: 4,
  },
  {
    t: "菜单",
    d: "个人主页、收藏、设置和帮助中心都在这里。",
    sel: [".tiros-scr .menu-btn"],
    pad: 6,
    tap: true,
    round: true,
  },
]
/* the last step when the profile is still empty: same target, it leads on to 编辑资料 */
const PROFILE_STEP = {
  t: "菜单和你的资料",
  d: "个人主页、收藏、设置和帮助中心都在这里。先花一分钟写一句话介绍和简介，Tiro 找人时能更准确地介绍你，别人也更容易找到你。",
}

/** a profile counts as not filled in when there is no public page yet, or it has neither a headline nor a bio */
export const profileIncomplete = (p: PublicProfileView | null | undefined) =>
  p === null || (!!p && !p.headline?.trim() && !p.bio?.trim())

const doneKey = (uid: string) => `tiros.guide.done.${uid}`
export function guideDone(uid: string) {
  try {
    return !!localStorage.getItem(doneKey(uid))
  } catch {
    return true
  }
}
/** remember on the account too (12-12): WeChat PC's browser keeps no storage, so a new login replayed the guide */
export function markGuideDone(uid: string) {
  setDone(uid, true)
  void authFetch("/privacy/me/guide-done", { method: "POST" }).catch(() => {})
}
function setDone(uid: string, v: boolean) {
  try {
    if (v) localStorage.setItem(doneKey(uid), String(Date.now()))
    else localStorage.removeItem(doneKey(uid))
  } catch {
    /* private mode: the guide may show again */
  }
}

const phone = () => document.querySelector<HTMLElement>(".phone")

class CoachCtl {
  st: "idle" | "entering" | "focus" | "moving" | "leaving" = "idle"
  /* a link opened before sign-in (group QR, shared post) is about to push its page: don't start under it */
  private holdUntil = 0
  hold(ms: number) {
    this.holdUntil = performance.now() + ms
  }
  /* where to go when the guide ends (the group a new account just joined); also used if the guide can't start */
  private after: Route | null = null
  afterGuide(nav: Nav, r: Route) {
    this.nav = nav
    this.after = r
    /* the guide never started (profile still loading, page covered): open the group anyway */
    window.setTimeout(() => this.st === "idle" && this.leave(), 7000)
  }
  private leave() {
    const r = this.after
    this.after = null
    if (r) void this.nav?.push(r)
  }
  i = 0
  el: HTMLDivElement | null = null
  hole!: HTMLDivElement
  card!: HTMLDivElement
  touch!: HTMLSpanElement
  anims: Animation[] = []
  uid = ""
  nav: Nav | null = null
  profile = false
  private offKeys: (() => void) | null = null

  private steps(): Step[] {
    if (!this.profile) return STEPS
    const last = STEPS[STEPS.length - 1]
    return [...STEPS.slice(0, -1), { ...last, ...PROFILE_STEP }]
  }

  private rectOf(step: Step): Geo | null {
    const ph = phone()
    if (!ph) return null
    const P = ph.getBoundingClientRect()
    const k = scaleF()
    let x0 = 1e9
    let y0 = 1e9
    let x1 = -1e9
    let y1 = -1e9
    let n = 0
    for (const s of step.sel) {
      const e = document.querySelector(s)
      if (!e) continue
      const r = e.getBoundingClientRect()
      if (!r.width) continue
      n++
      x0 = Math.min(x0, r.left)
      y0 = Math.min(y0, r.top)
      x1 = Math.max(x1, r.right)
      y1 = Math.max(y1, r.bottom)
    }
    if (!n) return null
    const p = step.pad || 6
    const g = {
      x: (x0 - P.left) / k - p,
      y: (y0 - P.top) / k - p,
      w: (x1 - x0) / k + 2 * p,
      h: (y1 - y0) / k + 2 * p,
      r: 0,
    }
    g.r = step.round ? Math.min(g.w, g.h) / 2 : Math.min(22, g.h / 2)
    return g
  }
  private full(): Geo {
    const P = phone()
    return {
      x: 0,
      y: 0,
      w: P?.offsetWidth ?? 402,
      h: P?.offsetHeight ?? 874,
      r: 48,
    }
  }

  /** the Tiros page is the one on screen, laid out and not covered by an overlay */
  private ready() {
    const nav = this.nav
    return (
      !!nav &&
      performance.now() >= this.holdUntil &&
      nav.tab === "tiros" &&
      !nav.stack.length &&
      !nav.busy &&
      !layerKind() &&
      !!document.querySelector(".tiros-scr .dock .inbox")
    )
  }

  /** first run: called by the Tiros page once the account and its profile are known */
  start(nav: Nav, uid: string, profileIncomplete: boolean) {
    if (this.st !== "idle" || !uid || guideDone(uid)) return
    this.st = "entering"
    this.nav = nav
    this.uid = uid
    this.profile = profileIncomplete
    this.i = 0
    /* wait for the page to be laid out and still (fonts, first frames); give up quietly if another page is on top */
    const t0 = performance.now()
    const wait = () => {
      if (this.st !== "entering") return
      if (this.ready()) return void requestAnimationFrame(() => this.open())
      if (performance.now() - t0 > 4000) {
        this.st = "idle"
        this.leave()
        return
      }
      window.setTimeout(wait, 150)
    }
    window.setTimeout(wait, reduce() ? 60 : 420)
  }

  /** 重新查看新手引导 (settings / help): back to the Tiros page, then the guide from the first step */
  replay(nav: Nav, uid: string, profileIncomplete: boolean) {
    if (!uid) return
    setDone(uid, false)
    if (nav.tab !== "tiros" || nav.stack.length) nav.switchTab("tiros")
    this.start(nav, uid, profileIncomplete)
  }

  private open() {
    const ph = phone()
    if (!ph || this.st !== "entering") {
      this.st = "idle"
      return
    }
    /* once it is on screen it counts as seen, even if the page is closed halfway */
    markGuideDone(this.uid)
    const el = document.createElement("div")
    el.className = "coach"
    el.setAttribute("role", "dialog")
    el.setAttribute("aria-modal", "true")
    el.setAttribute("aria-label", "功能引导")
    const hole = document.createElement("div")
    hole.className = "co-hole"
    hole.append(document.createElement("i"))
    hole.firstElementChild?.setAttribute("class", "co-ring")
    const touch = document.createElement("span")
    touch.className = "co-touch"
    touch.setAttribute("aria-hidden", "true")
    touch.append(document.createElement("i"))
    const card = document.createElement("div")
    card.className = "co-card"
    card.setAttribute("role", "document")
    el.append(hole, touch, card)
    /* the layer eats input: no tap, scroll, edge swipe or key reaches the app while the guide is up */
    const eat = (e: Event) => {
      if (!this.el) return
      const t = e.target as Element | null
      if (t?.closest?.(".co-card button")) return
      e.preventDefault()
      e.stopPropagation()
    }
    const key = (e: KeyboardEvent) => {
      if (!this.el) return
      if (e.key === "Escape") {
        e.preventDefault()
        e.stopPropagation()
        void this.finish()
        return
      }
      const t = e.target as Element | null
      if (e.key === "Tab") {
        /* focus stays on the card's buttons */
        const bs = [...this.card.querySelectorAll<HTMLButtonElement>("button")]
        if (!bs.length) return e.preventDefault()
        const at = bs.indexOf(document.activeElement as HTMLButtonElement)
        e.preventDefault()
        bs[(at + (e.shiftKey ? bs.length - 1 : 1)) % bs.length]?.focus()
        return
      }
      if (!t?.closest?.(".co-card")) {
        e.preventDefault()
        e.stopPropagation()
      }
    }
    const evs = ["pointerdown", "touchstart", "wheel", "click"] as const
    for (const ev of evs)
      window.addEventListener(ev, eat, { capture: true, passive: false })
    window.addEventListener("keydown", key, true)
    this.offKeys = () => {
      for (const ev of evs)
        window.removeEventListener(ev, eat, { capture: true })
      window.removeEventListener("keydown", key, true)
    }
    el.addEventListener("click", (e) => {
      const b = (e.target as Element).closest<HTMLElement>("[data-co]")
      const k = b?.dataset.co
      if (k === "next") this.next()
      else if (k === "skip") void this.finish()
      else if (k === "profile") void this.finish(true)
    })
    ph.append(el)
    this.el = el
    this.hole = hole
    this.card = card
    this.touch = touch
    this.setGeo(this.full())
    this.hole.style.setProperty("--dim", "0")
    void this.dim(1, 500)
    void this.goto(0, true)
  }

  private setGeo(g: Geo) {
    Object.assign(this.hole.style, {
      left: `${g.x}px`,
      top: `${g.y}px`,
      width: `${g.w}px`,
      height: `${g.h}px`,
      borderRadius: `${g.r}px`,
    })
  }
  /* where the window is right now, even mid-flight: an interrupted move starts from here, never from a jump */
  private liveGeo(): Geo {
    const cs = getComputedStyle(this.hole)
    return {
      x: Number.parseFloat(cs.left),
      y: Number.parseFloat(cs.top),
      w: Number.parseFloat(cs.width),
      h: Number.parseFloat(cs.height),
      r: Number.parseFloat(cs.borderTopLeftRadius),
    }
  }
  private dim(v: number, ms: number) {
    const from = getComputedStyle(this.hole).getPropertyValue("--dim") || "0"
    const a = this.hole.animate(
      [{ "--dim": from }, { "--dim": String(v) }] as Keyframe[],
      {
        duration: reduce() ? 0 : ms,
        easing: "ease",
        fill: "forwards",
      },
    )
    this.hole.style.setProperty("--dim", String(v))
    return a.finished.catch(() => undefined)
  }
  private morph(to: Geo, ms = 560) {
    const from = this.liveGeo()
    for (const a of this.anims) a.cancel()
    const k = (f: Geo) => ({
      left: `${f.x}px`,
      top: `${f.y}px`,
      width: `${f.w}px`,
      height: `${f.h}px`,
      borderRadius: `${f.r}px`,
    })
    this.setGeo(to)
    if (reduce()) return Promise.resolve()
    const a = this.hole.animate([k(from), k(to)], {
      duration: ms,
      easing: "cubic-bezier(.3,1.18,.4,1)",
    })
    this.anims = [a]
    return a.finished.then(
      () => undefined,
      () => undefined,
    )
  }
  /* bring a target into view first when it is off screen (the scroll eases out, ~420ms) */
  private async reveal(step: Step) {
    const e = document.querySelector(step.sel[0])
    const sc = e?.closest(".scroll")
    if (!e || !sc) return
    const r = e.getBoundingClientRect()
    const s = sc.getBoundingClientRect()
    if (r.top >= s.top + 60 && r.bottom <= s.bottom - 60) return
    sc.scrollTo({
      top: sc.scrollTop + (r.top - s.top) - s.height / 3,
      behavior: reduce() ? "auto" : "smooth",
    })
    await sleep(reduce() ? 0 : 420)
  }

  private async goto(i: number, first = false): Promise<void> {
    if (!this.el) return
    const steps = this.steps()
    const step = steps[i]
    this.st = "moving"
    this.i = i
    if (!first) await this.hideCard()
    await this.reveal(step)
    const g = this.rectOf(step)
    if (!g)
      return i + 1 < steps.length ? this.goto(i + 1, first) : this.finish()
    this.hole.classList.remove("pulse")
    this.touch.classList.remove("on")
    const moved = this.morph(g, first ? 620 : 560)
    /* text follows the window: the card starts about 360ms after the window does */
    await sleep(reduce() ? 0 : 360)
    if (this.i !== i || !this.el) return
    this.showCard(step, g, i, steps.length)
    await moved
    if (this.i !== i || !this.el) return
    this.st = "focus"
    if (!reduce()) {
      this.hole.classList.add("pulse")
      /* the 26 px tap hint would sit on top of a small control's icon (the menu button): there the pulsing ring
         alone says "tap here" */
      if (step.tap && Math.min(g.w, g.h) >= 64) {
        Object.assign(this.touch.style, {
          left: `${g.x + g.w * 0.64}px`,
          top: `${g.y + g.h * 0.68}px`,
        })
        this.touch.classList.add("on")
      }
    }
  }

  private showCard(step: Step, g: Geo, i: number, n: number) {
    const last = i === n - 1
    const toProfile = last && this.profile
    const c = this.card
    const mk = <K extends keyof HTMLElementTagNameMap>(
      tag: K,
      cls: string,
      text = "",
    ) => {
      const x = document.createElement(tag)
      x.className = cls
      if (text) x.textContent = text
      return x
    }
    const prog = mk("div", "co-prog")
    prog.setAttribute("aria-label", `第 ${i + 1} 步，共 ${n} 步`)
    for (let k = 0; k < n; k++)
      prog.append(mk("i", k < i ? "done" : k === i ? "cur" : ""))
    const acts = mk("div", "co-acts")
    const skip = mk("button", "co-skip", toProfile ? "以后再说" : "跳过引导")
    skip.type = "button"
    skip.dataset.co = "skip"
    const next = mk(
      "button",
      "co-next press",
      toProfile ? "去完善资料" : last ? "开始使用" : "下一步",
    )
    next.type = "button"
    next.dataset.co = toProfile ? "profile" : "next"
    acts.append(skip, next)
    c.replaceChildren(
      mk("b", "co-t", step.t),
      mk("p", "co-d", step.d),
      prog,
      acts,
    )
    /* above or below the target, whichever has the room; the pointer nib sits over the target's centre */
    const PH = phone()?.offsetHeight ?? 874
    const ch = c.offsetHeight || 180
    const below = g.y + g.h + 14 + ch < PH - 34
    const topMin =
      Number.parseFloat(getComputedStyle(c).getPropertyValue("--ti")) || 54
    const top = below ? g.y + g.h + 14 : Math.max(topMin + 6, g.y - 14 - ch)
    c.style.top = `${top}px`
    c.dataset.side = below ? "below" : "above"
    c.style.setProperty(
      "--nib",
      `${Math.max(28, Math.min(c.offsetWidth - 28, g.x + g.w / 2 - 16 - c.offsetLeft))}px`,
    )
    c.classList.add("on")
    next.focus({ preventScroll: true })
    if (reduce()) return
    c.animate([{ opacity: 0 }, { opacity: 1 }], {
      duration: 220,
      easing: "ease-out",
    })
    c.animate(
      [
        { transform: `translateY(${below ? -10 : 10}px) scale(.96)` },
        { transform: "none" },
      ],
      { duration: 460, easing: "cubic-bezier(.3,1.18,.4,1)" },
    )
    ;[...c.children].forEach((x, k) => {
      x.animate(
        [
          { opacity: 0, transform: "translateY(4px)" },
          { opacity: 1, transform: "none" },
        ],
        {
          duration: 240,
          delay: 60 + k * 50,
          easing: "ease-out",
          fill: "backwards",
        },
      )
    })
  }

  private async hideCard() {
    const c = this.card
    this.touch.classList.remove("on")
    this.hole.classList.remove("pulse")
    if (!c.classList.contains("on")) return
    if (!reduce())
      await c
        .animate(
          [
            { opacity: 1, transform: "none" },
            { opacity: 0, transform: "scale(.97)" },
          ],
          { duration: 180, easing: "ease-in", fill: "forwards" },
        )
        .finished.catch(() => undefined)
    c.classList.remove("on")
    for (const a of c.getAnimations()) a.cancel()
  }

  next() {
    if (this.st === "leaving") return
    if (this.i >= this.steps().length - 1) return void this.finish()
    void this.goto(this.i + 1)
  }

  async finish(toProfile = false) {
    if (!this.el || this.st === "leaving") return
    this.st = "leaving"
    markGuideDone(this.uid)
    await this.hideCard()
    await Promise.all([this.morph(this.full(), 520), this.dim(0, 500)])
    this.offKeys?.()
    this.offKeys = null
    this.el?.remove()
    this.el = null
    this.st = "idle"
    if (toProfile) {
      this.after = null
      void this.nav?.push({ n: "editme" })
    } else this.leave()
  }
}

export const Coach = new CoachCtl()
