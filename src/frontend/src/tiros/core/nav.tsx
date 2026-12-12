/* Screen stack and tabs (V9 navigation): four root tabs; pages push from the right, `up` pages rise from the
   bottom, `fade` pages fade in. Only the top page (and, during a transition, the one under it) is mounted;
   scroll positions and composer drafts are kept per route, so a page comes back where it was left. */
import {
  Component,
  type ComponentType,
  type CSSProperties,
  createContext,
  type ErrorInfo,
  type ReactNode,
  useContext,
  useLayoutEffect,
  useSyncExternalStore,
} from "react"
import { anim, reduce, sleep } from "./motion"

export type Tab = "tiros" | "feed" | "msgs" | "mine"
export const ROOTS: Tab[] = ["tiros", "feed", "msgs", "mine"]
/** tab ids that were renamed: a tab id saved before the change (update reload, deep links) still lands right */
const TAB_ALIASES: Record<string, Tab> = { contacts: "mine" }
/** a saved or linked tab id → a current tab, or undefined when it is not one */
export function asTab(t: unknown): Tab | undefined {
  if (typeof t !== "string") return undefined
  const v = TAB_ALIASES[t] ?? t
  return (ROOTS as string[]).includes(v) ? (v as Tab) : undefined
}

export interface Route {
  /** screen name, a key of SCREENS */
  n: string
  /** the record the screen shows (person handle, room id, post id …) */
  id?: string
  /** anything else the screen needs; must be serialisable */
  p?: Record<string, unknown>
  up?: boolean
  fade?: boolean
}

export interface ScreenDef {
  C: ComponentType<{ r: Route }>
  /** extra class on the <section class="screen"> */
  cls?: (r: Route) => string
  /** opens scrolled to the end (chats, the agent conversation) */
  bottom?: boolean
}

export const SCREENS: Record<string, ScreenDef> = {}
export function defineScreens(defs: Record<string, ScreenDef>) {
  Object.assign(SCREENS, defs)
}

/* Screen groups that load on first use (screens/index.ts): navigating to a screen that is not registered yet
   waits for them, so a page never slides in empty. */
let lazyGroups: (() => Promise<unknown>) | null = null
let groupsLoad: Promise<boolean> | null = null
let groupsDone = false
export function setLazyScreens(load: () => Promise<unknown>) {
  lazyGroups = load
}
/** loads every lazy screen group; resolves false when the download failed (try again on the next tap) */
export function loadScreens(): Promise<boolean> {
  if (!lazyGroups || groupsDone) return Promise.resolve(true)
  groupsLoad ??= lazyGroups().then(
    () => {
      groupsDone = true
      return true
    },
    (e) => {
      console.error("screens failed to load", e)
      groupsLoad = null
      return false
    },
  )
  return groupsLoad
}
const missing = (n: string) => !SCREENS[n] && !!lazyGroups && !groupsDone

export const routeKey = (r: Route) => `${r.n}:${r.id ?? ""}`

interface Entry {
  uid: number
  r: Route
  root: boolean
  under?: boolean
  style?: CSSProperties
}

interface NavSnapshot {
  tab: Tab
  stack: Route[]
  entries: Entry[]
  /** the tab bar is riding with its root page during a push or pop */
  riding: boolean
  version: number
}

export interface PushOpts {
  up?: boolean
  fade?: boolean
}

export class Nav {
  snap: NavSnapshot
  pos: Record<string, number> = {}
  drafts: Record<string, string> = {}
  els = new Map<number, HTMLElement>()
  busy = false
  /** set by the layer host: closes any open overlay before navigating */
  closeLayer: (now?: boolean) => void = () => {}
  private seq = 0
  private subs = new Set<() => void>()
  private waiters: (() => void)[] = []

  constructor(tab: Tab = "tiros") {
    this.snap = {
      tab,
      stack: [],
      entries: [{ uid: ++this.seq, r: { n: tab }, root: true }],
      riding: false,
      version: 0,
    }
  }

  subscribe = (f: () => void) => {
    this.subs.add(f)
    return () => {
      this.subs.delete(f)
    }
  }
  get = () => this.snap
  private set(patch: Partial<NavSnapshot>) {
    this.snap = { ...this.snap, ...patch, version: this.snap.version + 1 }
    for (const f of this.subs) f()
  }
  /** resolves once React has committed the last change (called from the stage's layout effect) */
  flushCommit() {
    const w = this.waiters
    this.waiters = []
    for (const f of w) f()
  }
  private committed() {
    return Promise.race([
      new Promise<void>((r) => this.waiters.push(r)),
      sleep(600),
    ])
  }

  get tab() {
    return this.snap.tab
  }
  get stack() {
    return this.snap.stack
  }
  cur(): Route {
    const s = this.snap.stack
    return s.length ? s[s.length - 1] : { n: this.snap.tab }
  }
  private top(): Entry {
    const e = this.snap.entries
    return e[e.length - 1]
  }
  private phoneW() {
    return document.querySelector<HTMLElement>(".phone")?.offsetWidth || 402
  }
  private phoneH() {
    return document.querySelector<HTMLElement>(".phone")?.offsetHeight || 874
  }

  remember() {
    const t = this.top()
    const sc = this.els.get(t.uid)?.querySelector(".scroll")
    if (sc) this.pos[routeKey(t.r)] = sc.scrollTop
  }
  private restore(e: Entry) {
    const sc = this.els.get(e.uid)?.querySelector(".scroll")
    if (!sc) return
    const saved = this.pos[routeKey(e.r)]
    if (saved != null) sc.scrollTop = saved
    else if (SCREENS[e.r.n]?.bottom) sc.scrollTop = sc.scrollHeight
  }
  forget(r: Route) {
    delete this.pos[routeKey(r)]
  }

  /* the tab bar belongs to the root page: during a push or pop it rides with that page and is covered by the
     page on top (clipped at its edge), instead of fading over both */
  private trackDock(root?: HTMLElement, cover?: HTMLElement) {
    const dock = document.querySelector<HTMLElement>(".phone .tabdock")
    if (!dock || !root || !cover || reduce()) return () => {}
    const phone = document.querySelector(".phone")
    if (!phone) return () => {}
    const ph = phone.getBoundingClientRect()
    const s = ph.width / (phone as HTMLElement).offsetWidth || 1
    dock.style.transition = "none"
    this.set({ riding: true })
    let on = true
    const tick = () => {
      if (!on) return
      const rx = (root.getBoundingClientRect().left - ph.left) / s
      const cx = (cover.getBoundingClientRect().left - ph.left) / s
      dock.style.transform = `translateX(${rx}px)`
      dock.style.clipPath = `inset(0 ${Math.max(0, dock.offsetWidth - (cx - rx))}px 0 0)`
      requestAnimationFrame(tick)
    }
    tick()
    return () => {
      on = false
      dock.style.transform = ""
      dock.style.clipPath = ""
      this.set({ riding: false })
      requestAnimationFrame(() =>
        requestAnimationFrame(() => (dock.style.transition = "")),
      )
    }
  }

  async push(r: Route, o: PushOpts = {}) {
    if (missing(r.n) && !(await loadScreens())) return
    if (this.busy) return
    this.busy = true
    try {
      this.closeLayer(true)
      this.remember()
      const old = this.top()
      const fromRoot = this.snap.stack.length === 0 && !o.up
      const route: Route = {
        ...r,
        ...(o.up ? { up: true } : {}),
        ...(o.fade ? { fade: true } : {}),
      }
      const ent: Entry = { uid: ++this.seq, r: route, root: false }
      const slide = !o.up && !o.fade
      this.set({
        stack: [...this.snap.stack, route],
        entries: [{ ...old, under: slide }, ent],
      })
      await this.committed()
      const el = this.els.get(ent.uid)
      const oldEl = this.els.get(old.uid)
      this.restore(ent)
      const undock = fromRoot && !o.fade ? this.trackDock(oldEl, el) : () => {}
      if (o.up && el) {
        el.style.zIndex = "5"
        await anim(el, { y: [this.phoneH(), 0] }, { k: 380, d: 39 })
        el.style.zIndex = ""
      } else if (o.fade) {
        await anim(el, { opacity: [0, 1] }, { css: true, dur: 160 })
      } else {
        const W = this.phoneW()
        await Promise.all([
          anim(el, { x: [W, 0] }, { k: 380, d: 40 }),
          anim(oldEl, { x: [0, -110] }, { k: 380, d: 40 }),
        ])
      }
      undock()
      if (el) el.style.transform = ""
      this.set({ entries: [ent] })
    } finally {
      this.busy = false
    }
  }

  async pop(n = 1) {
    if (this.busy || !this.snap.stack.length) return
    this.busy = true
    try {
      this.closeLayer(true)
      const leaving = this.top()
      const stack = this.snap.stack.slice(
        0,
        Math.max(0, this.snap.stack.length - n),
      )
      const r = stack.length ? stack[stack.length - 1] : { n: this.snap.tab }
      const lr = leaving.r
      const ent: Entry = {
        uid: ++this.seq,
        r,
        root: stack.length === 0,
        style:
          lr.up || lr.fade ? undefined : { transform: "translateX(-110px)" },
      }
      this.set({ stack, entries: [ent, leaving] })
      await this.committed()
      const el = this.els.get(ent.uid)
      const lel = this.els.get(leaving.uid)
      this.restore(ent)
      const undock =
        stack.length === 0 && !lr.up ? this.trackDock(el, lel) : () => {}
      if (lr.up && lel) {
        lel.style.zIndex = "5"
        await anim(lel, { y: [0, this.phoneH()] }, { k: 420, d: 41 })
      } else if (lr.fade && lel) {
        lel.style.zIndex = "5"
        await anim(lel, { opacity: [1, 0] }, { css: true, dur: 140 })
      } else {
        await Promise.all([
          anim(lel, { x: [0, this.phoneW()] }, { k: 380, d: 40 }),
          anim(el, { x: [-110, 0] }, { k: 380, d: 40 }),
        ])
      }
      undock()
      if (el) el.style.transform = ""
      this.set({ entries: [{ ...ent, style: undefined }] })
    } finally {
      this.busy = false
    }
  }

  /** back to the root page of the current tab */
  popToRoot() {
    return this.pop(this.snap.stack.length)
  }

  /** navigation from the drawer or after finishing a flow: the page beneath is swapped in place, no slide */
  jump(r: Route, keepLayer = false) {
    if (missing(r.n)) {
      void loadScreens().then((ok) => ok && this.jump(r, keepLayer))
      return
    }
    this.remember()
    if (!keepLayer) this.closeLayer(true)
    const ent: Entry = { uid: ++this.seq, r, root: false }
    this.set({ stack: [...this.snap.stack, r], entries: [ent] })
    void this.committed().then(() => this.restore(ent))
  }

  /** replace the top page (e.g. a finished form turns into the thing it made) */
  replace(r: Route) {
    if (missing(r.n)) {
      void loadScreens().then((ok) => ok && this.replace(r))
      return
    }
    if (!this.snap.stack.length) return this.jump(r)
    this.closeLayer(true)
    const ent: Entry = { uid: ++this.seq, r, root: false }
    this.set({ stack: [...this.snap.stack.slice(0, -1), r], entries: [ent] })
    void this.committed().then(() => this.restore(ent))
  }

  /** tab switches: no animation, scroll position kept per tab; tapping the current tab scrolls to its start */
  switchTab(t: Tab, then?: Route) {
    if (missing(t) || (then && missing(then.n))) {
      void loadScreens().then((ok) => ok && this.switchTab(t, then))
      return
    }
    if (t === this.snap.tab && !this.snap.stack.length && !then) {
      const sc = this.els.get(this.top().uid)?.querySelector(".scroll")
      sc?.scrollTo({
        top: t === "tiros" ? sc.scrollHeight : 0,
        behavior: reduce() ? "auto" : "smooth",
      })
      return
    }
    if (this.busy) return
    this.remember()
    this.closeLayer(true)
    const root: Entry = { uid: ++this.seq, r: { n: t }, root: !then }
    if (then) {
      const ent: Entry = { uid: ++this.seq, r: then, root: false }
      this.set({ tab: t, stack: [then], entries: [ent] })
      void this.committed().then(() => this.restore(ent))
      return
    }
    this.set({ tab: t, stack: [], entries: [root] })
    void this.committed().then(() => this.restore(root))
  }
}

const NavCtx = createContext<Nav | null>(null)
const RouteCtx = createContext<Route>({ n: "tiros" })

export function NavProvider({
  nav,
  children,
}: {
  nav: Nav
  children: ReactNode
}) {
  return <NavCtx.Provider value={nav}>{children}</NavCtx.Provider>
}

export function useNav(): Nav {
  const n = useContext(NavCtx)
  if (!n) throw new Error("useNav outside NavProvider")
  return n
}

export function useNavState(): NavSnapshot {
  const nav = useNav()
  return useSyncExternalStore(nav.subscribe, nav.get)
}

/** the route of the page this component is rendered in */
export const useRoute = () => useContext(RouteCtx)

class ScreenBoundary extends Component<
  { children: ReactNode; onBack: () => void },
  { err: Error | null }
> {
  state = { err: null as Error | null }
  static getDerivedStateFromError(err: Error) {
    return { err }
  }
  componentDidCatch(err: Error, info: ErrorInfo) {
    console.error("screen error", err, info.componentStack)
  }
  render() {
    if (!this.state.err) return this.props.children
    return (
      <div className="scroll">
        <div className="blank">
          <b>这个页面出错了</b>
          请返回后重试。
          <div style={{ marginTop: 16 }}>
            <button
              type="button"
              className="btn gray sm"
              onClick={this.props.onBack}
            >
              返回
            </button>
          </div>
        </div>
      </div>
    )
  }
}

function Section({ ent, nav }: { ent: Entry; nav: Nav }) {
  const def = SCREENS[ent.r.n] ?? SCREENS.notfound ?? SCREENS.tiros
  const cls = `screen ${def?.cls ? def.cls(ent.r) : ""}${ent.root ? " has-tabs" : ""}${ent.under ? " under" : ""}`
  const C = def?.C
  return (
    <section
      ref={(el) => {
        if (el) nav.els.set(ent.uid, el)
        else nav.els.delete(ent.uid)
      }}
      className={cls}
      data-key={routeKey(ent.r)}
      style={ent.style}
      inert={ent.under || undefined}
    >
      <RouteCtx.Provider value={ent.r}>
        <ScreenBoundary
          onBack={() =>
            nav.stack.length ? void nav.pop() : nav.switchTab("tiros")
          }
        >
          {C ? <C r={ent.r} /> : null}
        </ScreenBoundary>
      </RouteCtx.Provider>
    </section>
  )
}

export function Stage() {
  const nav = useNav()
  const s = useNavState()
  // biome-ignore lint/correctness/useExhaustiveDependencies: run after every navigation commit (version changes)
  useLayoutEffect(() => {
    nav.flushCommit()
  }, [nav, s.version])
  return (
    <div id="stage">
      {s.entries.map((e) => (
        <Section key={e.uid} ent={e} nav={nav} />
      ))}
    </div>
  )
}
