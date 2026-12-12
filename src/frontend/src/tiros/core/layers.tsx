/* Overlays (V9 layers): one layer at a time in #layer — sheets, dialogs, prompts, menus, popovers — plus toasts.
   Each overlay is a React component that runs the V9 spring choreography on its own DOM in a layout effect and
   registers how it leaves (ctl.close) so closeLayer() can animate it out. */
import {
  type FormEvent,
  type ReactNode,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from "react"
import { Ico, type IconName } from "./icons"
import {
  anim,
  clamp01,
  phoneRect,
  reduce,
  SPRING,
  scaleF,
  spring,
} from "./motion"

/* ---------------- store ---------------- */
interface LayerCtl {
  close?: (v?: number) => Promise<void>
  stop?: () => void
  after?: () => void
}
interface LayerState {
  node: ReactNode
  kind: string
  key: number
}
let state: LayerState | null = null
let ctl: LayerCtl | null = null
let onDismiss: (() => void) | null = null
let seq = 0
const subs = new Set<() => void>()
const notify = () => {
  for (const f of subs) f()
}

/** a drag just ended: the click that follows it is swallowed (installed by the app shell) */
export const gesture = { suppressClick: false }
export function suppressNextClick() {
  gesture.suppressClick = true
  window.setTimeout(() => (gesture.suppressClick = false), 60)
}

export const layerKind = () => state?.kind ?? null

export function openLayer(
  node: ReactNode,
  kind = "layer",
  dismiss?: () => void,
) {
  closeLayer(true)
  state = { node, kind, key: ++seq }
  onDismiss = dismiss ?? null
  notify()
}

function setCtl(c: LayerCtl) {
  ctl = c
}
/** an overlay built elsewhere (the drawer) registers how it leaves */
export const registerLayerCtl = setCtl

export async function closeLayer(now = false, v?: number) {
  if (!state) return
  const key = state.key
  const c = ctl
  ctl = null
  if (!now && !reduce() && c?.close) await c.close(v)
  else c?.stop?.()
  c?.after?.()
  if (!state || state.key !== key) return
  const d = onDismiss
  onDismiss = null
  state = null
  notify()
  d?.()
}

export function LayerHost() {
  const s = useSyncExternalStore(
    (f) => {
      subs.add(f)
      return () => subs.delete(f)
    },
    () => state,
  )
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && state) void closeLayer()
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [])
  return (
    <div id="layer" data-kind={s?.kind ?? undefined}>
      {s ? <LayerKey key={s.key}>{s.node}</LayerKey> : null}
    </div>
  )
}
function LayerKey({ children }: { children: ReactNode }) {
  return <>{children}</>
}

/* ---------------- Sheet ---------------- */
const CLOSE = 0.25
const FLICK = 0.4
const SLOP = 4
const rubber = (past: number, room: number) =>
  (1 - 1 / ((past * 0.55) / room + 1)) * room

export interface SheetProps {
  title: string
  /** left header button; default 取消 (closes); null for none */
  left?: { label: string; onClick?: () => void } | null
  right?: {
    label: string
    onClick?: () => void
    form?: string
    disabled?: boolean
  } | null
  lead?: ReactNode
  foot?: ReactNode
  /** rest heights as fractions of the screen, lowest first; left out, it rests at its own height */
  snaps?: number[]
  dismissible?: boolean
  cls?: string
  children?: ReactNode
}

/** Glisse Sheet: slides up, follows a drag, snaps, flicks closed */
export function Sheet({
  title,
  left,
  right,
  lead,
  foot,
  snaps,
  dismissible = true,
  cls = "",
  children,
}: SheetProps) {
  const ref = useRef<HTMLDivElement>(null)
  const scrimRef = useRef<HTMLDivElement>(null)
  // biome-ignore lint/correctness/useExhaustiveDependencies: the sheet measures itself once, when it opens; dismissible is fixed for its lifetime
  useLayoutEffect(() => {
    const sheet = ref.current
    const scrim = scrimRef.current
    const P = document.querySelector<HTMLElement>(".phone")
    if (!sheet || !scrim || !P) return
    const body = sheet.querySelector<HTMLElement>(".sheet-body")
    const footEl = sheet.querySelector<HTMLElement>(".sheet-foot")
    const PH = P.offsetHeight
    const basePad = body
      ? Number.parseFloat(getComputedStyle(body).paddingBottom) || 0
      : 0
    if (snaps) sheet.style.height = `${Math.round(Math.max(...snaps) * PH)}px`
    const H = sheet.offsetHeight
    const rests = (snaps ?? [H / PH])
      .map((f) => Math.max(0, H - f * PH))
      .sort((a, b) => b - a)
    const closed = H + 40
    let at = 0
    const paint = (y: number) => {
      sheet.style.transform = `translateY(${y}px)`
      scrim.style.opacity = String(clamp01(1 - y / Math.min(closed, PH * 0.6)))
      if (footEl && body) {
        const sh = Math.max(0, Math.min(y, rests[0]))
        footEl.style.transform = `translateY(${-sh}px)`
        body.style.paddingBottom = `${sh + footEl.offsetHeight + 12}px`
      } else if (body && rests.length > 1) {
        // a lower snap leaves part of the sheet below the screen: pad the body by that much so
        // its last controls can still be scrolled into view
        const sh = Math.max(0, Math.min(y, rests[0]))
        body.style.paddingBottom = `${basePad + sh}px`
      }
    }
    let done: (() => void) | null = null
    const sp = spring(closed, SPRING.settle, (y) => {
      paint(y)
      if (done && y >= closed - 1) done()
    })
    paint(closed)
    sp.set(rests[at])
    const currentY = () => {
      const m = /translateY\(([-\d.]+)px\)/.exec(sheet.style.transform)
      return m ? +m[1] : 0
    }
    let g: {
      id: number
      y0: number
      start: number
      drag: boolean
      head: boolean
      samples: [number, number][]
    } | null = null
    const down = (e: PointerEvent) => {
      const t = e.target as Element
      if (
        !e.isPrimary ||
        e.button !== 0 ||
        t.closest("input,textarea,select,.wheel")
      )
        return
      const fromHead = !!t.closest(".grab,.sh,.lead")
      if (!fromHead && body && body.scrollTop > 0) return
      g = {
        id: e.pointerId,
        y0: e.clientY,
        start: currentY(),
        drag: false,
        head: fromHead,
        samples: [[performance.now(), e.clientY]],
      }
    }
    const move = (e: PointerEvent) => {
      if (!g || e.pointerId !== g.id) return
      const dy = (e.clientY - g.y0) / scaleF()
      if (!g.drag) {
        if (Math.abs(dy) < SLOP) return
        if (!g.head && dy < 0) {
          g = null
          return
        }
        g.drag = true
        sheet.setPointerCapture(e.pointerId)
        sp.stop()
      }
      let y = g.start + dy
      const low = rests[rests.length - 1]
      if (y < low) y = low - rubber(low - y, 60)
      if (!dismissible && y > rests[0]) y = rests[0] + rubber(y - rests[0], 80)
      paint(y)
      sp.set(y, true)
      g.samples.push([performance.now(), e.clientY])
      if (g.samples.length > 6) g.samples.shift()
    }
    const release = (e: PointerEvent) => {
      if (!g || e.pointerId !== g.id) return
      const gg = g
      g = null
      if (!gg.drag) return
      suppressNextClick()
      const [t0, y0] = gg.samples[0]
      const [t1, y1] = gg.samples[gg.samples.length - 1]
      const v = (y1 - y0) / scaleF() / Math.max(1, t1 - t0)
      const y = currentY()
      const nearest = rests.reduce((p, c) =>
        Math.abs(c - y) < Math.abs(p - y) ? c : p,
      )
      let to: number | "closed"
      if (Math.abs(v) > FLICK) {
        const idx = rests.indexOf(nearest)
        to =
          v > 0
            ? idx > 0
              ? idx - 1
              : "closed"
            : Math.min(rests.length - 1, idx + 1)
      } else {
        to = rests.indexOf(nearest)
        if (y - rests[0] > CLOSE * (closed - rests[0])) to = "closed"
      }
      if (to === "closed" && dismissible) {
        void closeLayer()
        return
      }
      if (to === "closed") to = 0
      at = to
      sp.tune(...SPRING.thrown)
      sp.set(rests[at], false, v * 1000)
    }
    sheet.addEventListener("pointerdown", down)
    sheet.addEventListener("pointermove", move)
    sheet.addEventListener("pointerup", release)
    sheet.addEventListener("pointercancel", release)
    setCtl({
      close: () =>
        new Promise<void>((res) => {
          done = () => {
            done = null
            res()
          }
          sp.tune(...SPRING.settle)
          sp.set(closed)
          if (reduce()) res()
        }),
      stop: () => sp.stop(),
    })
    const f = sheet.querySelector<HTMLElement>("[autofocus],[data-autofocus]")
    const timer = f ? window.setTimeout(() => f.focus(), reduce() ? 0 : 260) : 0
    return () => {
      window.clearTimeout(timer)
      sp.stop()
      sheet.removeEventListener("pointerdown", down)
      sheet.removeEventListener("pointermove", move)
      sheet.removeEventListener("pointerup", release)
      sheet.removeEventListener("pointercancel", release)
    }
    // the sheet measures itself once, when it opens
  }, [])
  const l = left === undefined ? { label: "取消" } : left
  return (
    <>
      {/* biome-ignore lint/a11y/noStaticElementInteractions lint/a11y/useKeyWithClickEvents: the scrim is a pointer target only; Escape closes every layer */}
      <div className="scrim" ref={scrimRef} onClick={() => void closeLayer()} />
      <div
        ref={ref}
        className={`sheet ${cls}${snaps ? " snapped" : ""}`}
        role="dialog"
        aria-modal="true"
        aria-label={title}
      >
        <div className="grab" aria-hidden="true" />
        <div className="sh">
          {l ? (
            <button
              type="button"
              className="l"
              onClick={() => (l.onClick ? l.onClick() : void closeLayer())}
            >
              {l.label}
            </button>
          ) : (
            <span className="sh-gap" />
          )}
          <h2>{title}</h2>
          {right ? (
            <button
              type={right.form ? "submit" : "button"}
              form={right.form}
              className="r"
              disabled={right.disabled}
              id="sheet-ok"
              onClick={
                right.form
                  ? undefined
                  : () => (right.onClick ? right.onClick() : void closeLayer())
              }
            >
              {right.label}
            </button>
          ) : (
            <span className="sh-gap" />
          )}
        </div>
        {lead ? <p className="lead">{lead}</p> : null}
        <div className="sheet-body">{children}</div>
        {foot != null ? <div className="sheet-foot">{foot}</div> : null}
      </div>
    </>
  )
}

export function openSheet(props: SheetProps, dismiss?: () => void) {
  openLayer(<Sheet {...props} />, "sheet", dismiss)
}

/* ---------------- Dialog / Modal ---------------- */
/** dialogs and modals settle into place from slightly larger, scrim fading with them; they leave smaller */
function usePopIn(
  card: React.RefObject<HTMLElement | null>,
  scrim: React.RefObject<HTMLElement | null>,
) {
  useLayoutEffect(() => {
    const c = card.current
    const s = scrim.current
    if (!c) return
    const sp = spring(0, SPRING.dialog, (v) => {
      c.style.transform =
        v >= 0.999 && v <= 1.001 ? "" : `scale(${1.08 - 0.08 * v})`
      c.style.opacity = String(clamp01(v * 1.6))
      if (s) s.style.opacity = String(clamp01(v))
    })
    sp.set(1)
    if (reduce()) sp.set(1, true)
    setCtl({
      close: () =>
        new Promise<void>((res) => {
          sp.stop()
          void anim(c, { opacity: [1, 0], scale: [1, 0.95] }, { k: 600, d: 44 })
          void anim(
            s,
            { opacity: [Number(s?.style.opacity) || 1, 0] },
            { k: 500, d: 44 },
          ).then(res)
        }),
      stop: () => sp.stop(),
    })
    return () => sp.stop()
  }, [card, scrim])
}

export interface AlertButton {
  label: string
  onClick?: () => void
  /** '' gray, 'primary', 'danger' */
  style?: string
}

export function Alert({
  title,
  msg,
  buttons,
}: {
  title: string
  msg?: ReactNode
  buttons: AlertButton[]
}) {
  const card = useRef<HTMLDivElement>(null)
  const scrim = useRef<HTMLDivElement>(null)
  usePopIn(card, scrim)
  useEffect(() => {
    card.current
      ?.querySelector<HTMLElement>(".d-btn:last-child")
      ?.focus({ preventScroll: true })
  }, [])
  return (
    <>
      <div className="scrim" ref={scrim} />
      <div className="center-host">
        <div
          className="dialog glass ovl"
          role="alertdialog"
          aria-modal="true"
          aria-label={title}
          ref={card}
        >
          <h3>{title}</h3>
          {msg ? <p>{msg}</p> : null}
          <div className={`d-acts ${buttons.length > 2 ? "stack" : ""}`}>
            {buttons.map((b) => (
              <button
                type="button"
                key={b.label}
                className={`d-btn ${b.style ?? ""}`}
                onClick={() => {
                  void closeLayer()
                  b.onClick?.()
                }}
              >
                {b.label}
              </button>
            ))}
          </div>
        </div>
      </div>
    </>
  )
}

export function openAlert(
  title: string,
  msg: ReactNode | undefined,
  buttons: AlertButton[],
) {
  openLayer(<Alert title={title} msg={msg} buttons={buttons} />, "alert")
}

/** a yes/no question; resolves true only when the confirming button is pressed */
export function confirmDialog(o: {
  title: string
  msg?: ReactNode
  ok?: string
  cancel?: string
  danger?: boolean
}) {
  return new Promise<boolean>((resolve) => {
    let answered = false
    openLayer(
      <Alert
        title={o.title}
        msg={o.msg}
        buttons={[
          {
            label: o.cancel ?? "取消",
            onClick: () => {
              answered = true
              resolve(false)
            },
          },
          {
            label: o.ok ?? "确定",
            style: o.danger ? "danger" : "primary",
            onClick: () => {
              answered = true
              resolve(true)
            },
          },
        ]}
      />,
      "alert",
      () => {
        if (!answered) resolve(false)
      },
    )
  })
}

/** a centred card (QR codes, small forms): the caller's content inside the V9 modal glass */
export function Modal({
  label,
  cls = "",
  children,
}: {
  label: string
  cls?: string
  children: ReactNode
}) {
  const card = useRef<HTMLDivElement>(null)
  const scrim = useRef<HTMLDivElement>(null)
  usePopIn(card, scrim)
  return (
    <>
      {/* biome-ignore lint/a11y/noStaticElementInteractions lint/a11y/useKeyWithClickEvents: the scrim is a pointer target only; Escape closes every layer */}
      <div className="scrim" ref={scrim} onClick={() => void closeLayer()} />
      <div className="center-host">
        <div
          className={`modal glass ovl ${cls}`}
          role="dialog"
          aria-modal="true"
          aria-label={label}
          ref={card}
        >
          {children}
        </div>
      </div>
    </>
  )
}

export interface PromptOpts {
  title: string
  value?: string
  placeholder?: string
  multiline?: boolean
  max?: number
  ok?: string
  hint?: string
  /** suggestions under the field, filtered as you type */
  suggest?: (q: string) => string[]
  /** return an error message to keep the prompt open */
  validate?: (v: string) => string | null
}

function Prompt({ o, done }: { o: PromptOpts; done: (v: string) => void }) {
  const card = useRef<HTMLFormElement>(null)
  const scrim = useRef<HTMLDivElement>(null)
  const [v, setV] = useState(o.value ?? "")
  const [err, setErr] = useState<string | null>(null)
  usePopIn(card, scrim)
  useEffect(() => {
    const t = window.setTimeout(
      () => {
        const f = card.current?.querySelector<
          HTMLInputElement | HTMLTextAreaElement
        >("[name=v]")
        f?.focus()
        f?.select?.()
      },
      reduce() ? 0 : 60,
    )
    return () => window.clearTimeout(t)
  }, [])
  const opts = o.suggest && v.trim() ? o.suggest(v).slice(0, 6) : []
  const submit = (e: FormEvent) => {
    e.preventDefault()
    const val = v.trim()
    const bad = o.validate?.(val) ?? null
    if (bad) {
      setErr(bad)
      return
    }
    done(val)
    void closeLayer()
  }
  return (
    <>
      {/* biome-ignore lint/a11y/noStaticElementInteractions lint/a11y/useKeyWithClickEvents: the scrim is a pointer target only; Escape closes every layer */}
      <div className="scrim" ref={scrim} onClick={() => void closeLayer()} />
      <div className="center-host top">
        <form
          className="modal glass ovl"
          role="dialog"
          aria-modal="true"
          aria-label={o.title}
          ref={card}
          onSubmit={submit}
        >
          <header className="md-h">
            <h3>{o.title}</h3>
            {o.hint ? <p>{o.hint}</p> : null}
          </header>
          <div className="md-b">
            {o.multiline ? (
              <textarea
                className="input"
                name="v"
                maxLength={o.max ?? 40}
                placeholder={o.placeholder}
                rows={3}
                aria-label={o.title}
                value={v}
                onChange={(e) => setV(e.target.value)}
              />
            ) : (
              <div className="combo">
                <input
                  className="input"
                  name="v"
                  value={v}
                  maxLength={o.max ?? 40}
                  placeholder={o.placeholder}
                  autoComplete="off"
                  aria-label={o.title}
                  onChange={(e) => {
                    setV(e.target.value)
                    setErr(null)
                  }}
                />
                {opts.length ? (
                  <div className="cb-list" role="listbox">
                    {opts.map((x) => (
                      <button
                        type="button"
                        key={x}
                        className="cb-opt"
                        role="option"
                        aria-selected="false"
                        onClick={() => setV(x)}
                      >
                        {x}
                      </button>
                    ))}
                  </div>
                ) : null}
              </div>
            )}
            {err ? <p className="hintline err">{err}</p> : null}
          </div>
          <footer className="md-f">
            <button
              type="button"
              className="btn gray"
              onClick={() => void closeLayer()}
            >
              取消
            </button>
            <button type="submit" className="btn primary">
              {o.ok ?? "保存"}
            </button>
          </footer>
        </form>
      </div>
    </>
  )
}

/** a one-field form; resolves with the trimmed text, or null when dismissed */
export function openPrompt(o: PromptOpts): Promise<string | null> {
  return new Promise((resolve) => {
    let answered = false
    openLayer(
      <Prompt
        o={o}
        done={(v) => {
          answered = true
          resolve(v)
        }}
      />,
      "alert",
      () => {
        if (!answered) resolve(null)
      },
    )
  })
}

/* ---------------- Action sheet and picker ---------------- */
export interface ActionBtn {
  label: string
  onClick?: () => void
  style?: string
}
export function openActions(
  title: string,
  msg: ReactNode | undefined,
  btns: ActionBtn[],
) {
  openSheet({
    title,
    left: null,
    cls: "actions",
    children: (
      <>
        {msg ? <p className="as-msg">{msg}</p> : null}
        <div className="as-btns">
          {btns.map((b) => (
            <button
              type="button"
              key={b.label}
              className={`as-btn ${b.style ?? ""}`}
              onClick={() => {
                void closeLayer()
                b.onClick?.()
              }}
            >
              {b.label}
            </button>
          ))}
        </div>
      </>
    ),
  })
}

export interface PickOpt<T extends string = string> {
  id: T
  label: string
  sub?: string
  icon?: IconName
}
export function PickRows<T extends string>({
  opts,
  value,
  onPick,
}: {
  opts: PickOpt<T>[]
  value: T | null
  onPick: (id: T) => void
}) {
  return (
    <>
      {opts.map((o) => (
        // biome-ignore lint/a11y/useSemanticElements: a styled row that acts as one option of a radio group
        <button
          type="button"
          key={o.id}
          className="row press pk"
          role="radio"
          aria-checked={o.id === value}
          onClick={() => onPick(o.id)}
        >
          {o.icon ? (
            <span className="gi">
              <Ico n={o.icon} />
            </span>
          ) : null}
          <span className="tx">
            <b>{o.label}</b>
            {o.sub ? <small>{o.sub}</small> : null}
          </span>
          <span className="tick" aria-hidden="true">
            <Ico n="check" />
          </span>
        </button>
      ))}
    </>
  )
}
/** choose one; resolves with the id, or null when dismissed */
export function openPicker<T extends string>(
  title: string,
  opts: PickOpt<T>[],
  value: T | null,
  o: { note?: string } = {},
) {
  return new Promise<T | null>((resolve) => {
    let picked = false
    openSheet(
      {
        title,
        left: null,
        cls: "picker",
        children: (
          <>
            <div className="glist pick" role="radiogroup" aria-label={title}>
              <PickRows
                opts={opts}
                value={value}
                onPick={(id) => {
                  picked = true
                  resolve(id)
                  void closeLayer()
                }}
              />
            </div>
            {o.note ? <p className="foot">{o.note}</p> : null}
          </>
        ),
      },
      () => {
        if (!picked) resolve(null)
      },
    )
  })
}

/* ---------------- Menu (glass drop grows out of the trigger) ---------------- */
export type MenuItem =
  | { icon: IconName; label: string; onClick: () => void; danger?: boolean }
  | "sep"

function MenuRows({ items }: { items: MenuItem[] }) {
  return (
    <>
      {items.map((it, i) =>
        it === "sep" ? (
          // biome-ignore lint/a11y/useSemanticElements: a drawn divider inside the menu card, not a document rule
          <div key={`sep${i}`} className="m-sep" role="separator" />
        ) : (
          <button
            type="button"
            key={it.label}
            role="menuitem"
            className={`m-item ${it.danger ? "danger" : ""}`}
            onClick={() => {
              void closeLayer()
              it.onClick()
            }}
          >
            <span className="m-ic">
              <Ico n={it.icon} />
            </span>
            <span>{it.label}</span>
          </button>
        ),
      )}
    </>
  )
}

const FALL = [
  0, 0.02, 0.07, 0.13, 0.21, 0.3, 0.38, 0.47, 0.56, 0.65, 0.73, 0.82, 0.89,
  0.95, 0.99, 1, 0.98, 0.92, 0.78, 0.5, 0,
]
const INSET = [
  0, 0.07, 0.24, 0.46, 0.69, 0.88, 1, 0.98, 0.89, 0.8, 0.72, 0.64, 0.57, 0.52,
  0.42, 0.31, 0.21, 0.1, 0, 0, 0,
]
const TILT = [
  0, 0.4, 0.8, 4.5, 9.5, 11.1, 10.1, 8.4, 6.8, 4.9, 2.9, 1.9, 1.1, 0.2, 0, 0, 0,
  0, 0, 0, 0,
]
const LEAN = Math.max(...TILT)
const curve = (pts: number[], at: number) => {
  const i = Math.min(pts.length - 2, Math.floor(at * (pts.length - 1)))
  return pts[i] + (pts[i + 1] - pts[i]) * (at * (pts.length - 1) - i)
}

function MorphMenu({
  anchor,
  items,
  label,
}: {
  anchor: HTMLElement
  items: MenuItem[]
  label: string
}) {
  const cardRef = useRef<HTMLDivElement>(null)
  const glyphHTML = anchor.querySelector("svg")?.outerHTML ?? ""
  useLayoutEffect(() => {
    const card = cardRef.current
    const P = document.querySelector<HTMLElement>(".phone")
    if (!card || !P) return
    const surface = card.querySelector<HTMLElement>(".m-surface")
    const glyph = card.querySelector<HTMLElement>(".m-glyph")
    const content = card.querySelector<HTMLElement>(".m-content")
    if (!surface || !glyph || !content) return
    const { x: ax, y: ay, w: aw, h: ah } = phoneRect(anchor)
    const PW = P.offsetWidth
    const PH = P.offsetHeight
    const trailing = ax + aw / 2 > PW / 2
    const to = { width: card.offsetWidth, height: card.offsetHeight }
    const from = { width: aw, height: ah }
    const up = ay + to.height > PH - 40
    card.style.left = `${Math.max(8, Math.min(PW - 8 - to.width, trailing ? ax + aw - to.width : ax))}px`
    card.style.top = `${up ? ay + ah - to.height : ay}px`
    const radius =
      Number.parseFloat(getComputedStyle(card).borderTopLeftRadius) || 28
    const side = (trailing ? 1 : -1) * (up ? -1 : 1)
    const drop = Math.min(
      1.85 * from.height,
      0.3 * Math.max(0, to.height - from.height),
    )
    glyph.style.width = `${from.width}px`
    glyph.style.height = `${from.height}px`
    content.style.transformOrigin = "0 0"
    let leaving = false
    let done: (() => void) | null = null
    const paint = (value: number) => {
      const t = clamp01(value)
      const settled = t === 1
      const dip = t < 0.4 ? Math.sin((Math.PI * t) / 0.4) ** 2 : 0
      const grown = clamp01((t - 0.27) / 0.73) ** 1.45
      const width =
        from.width * (1 - 0.32 * dip) + (to.width - from.width) * grown
      const fall = drop * curve(FALL, t)
      const tall = Math.min(
        width * (1 + 0.45 * clamp01(t / 0.18) * clamp01((0.9 - t) / 0.4)),
        to.height - fall,
      )
      const height = Math.max(
        from.height * (1 - 0.2 * dip) + (to.height - from.height) * grown,
        tall,
      )
      const left = trailing
        ? to.width - width - 0.41 * from.width * curve(INSET, t)
        : 0.41 * from.width * curve(INSET, t)
      const top = up ? to.height - fall - height : fall
      const lean = side * curve(TILT, t)
      const round = Math.min(width, height) / 2
      const corner = round + (radius - round) * clamp01((t - 0.9) / 0.09) ** 2
      const egg = curve(TILT, t) / LEAN
      const head = corner + ((up ? 0.38 : 0.62) * height - corner) * egg
      const foot = corner + ((up ? 0.62 : 0.38) * height - corner) * egg
      const corners = (by: number) =>
        `${corner / by}px / ${head / by}px ${head / by}px ${foot / by}px ${foot / by}px`
      const x = left + width / 2
      const y = top + height / 2
      surface.style.width = settled ? "" : `${width}px`
      surface.style.height = settled ? "" : `${height}px`
      surface.style.transform = settled
        ? ""
        : `translate(${left}px,${top}px) rotate(${lean}deg)`
      surface.style.borderRadius = settled ? "" : corners(1)
      surface.style.opacity = String(clamp01(t / 0.08))
      anchor.style.opacity = t === 0 ? "" : String(1 - clamp01(t / 0.08))
      glyph.style.opacity = String(1 - clamp01((t - 0.06) / 0.16))
      glyph.style.transform = `translate(${x - from.width / 2}px,${y - from.height / 2}px) rotate(${lean}deg) scale(${width / from.width})`
      glyph.style.filter = t === 0 ? "" : `blur(${5 * clamp01(t / 0.2)}px)`
      const scale = to.width ? Math.min(1, (1.3 * width) / to.width) : 1
      const across = left + (width - to.width * scale) / 2
      const start = up ? top + height - to.height * scale : top
      const hidden = Math.max(0, to.height - height / scale)
      content.style.opacity = String(
        leaving ? clamp01((t - 0.55) / 0.45) : clamp01((t - 0.3) / 0.4),
      )
      content.style.transform = settled
        ? ""
        : `translate(${x}px,${y}px) rotate(${lean}deg) translate(${across - x}px,${start - y}px) scale(${scale})`
      content.style.filter =
        settled || t < 0.3 ? "" : `blur(${6 * (1 - grown)}px)`
      content.style.clipPath = settled
        ? ""
        : `inset(${up ? hidden : 0}px ${to.width - (left + width - across) / scale}px ${up ? 0 : hidden}px ${(left - across) / scale}px round ${corners(scale)})`
      card.toggleAttribute("data-morphing", !settled && t > 0)
      if (leaving && value <= 0.02) done?.()
    }
    const sp = spring(0, SPRING.menuOpen, paint)
    paint(0)
    sp.set(1)
    anchor.setAttribute("aria-expanded", "true")
    setCtl({
      close: () =>
        new Promise<void>((res) => {
          leaving = true
          done = () => {
            done = null
            anchor.style.opacity = ""
            res()
          }
          sp.tune(...SPRING.menuClose)
          sp.set(0)
          if (reduce()) done()
        }),
      stop: () => {
        sp.stop()
        anchor.style.opacity = ""
      },
      after: () => {
        anchor.style.opacity = ""
        anchor.removeAttribute("aria-expanded")
      },
    })
    if (reduce()) sp.set(1, true)
    card.focus({ preventScroll: true })
    return () => {
      /* the menu can unmount mid-close when an item opens another layer at once: never leave the trigger hidden */
      sp.stop()
      anchor.style.opacity = ""
      anchor.removeAttribute("aria-expanded")
    }
  }, [anchor])
  return (
    <>
      {/* biome-ignore lint/a11y/noStaticElementInteractions lint/a11y/useKeyWithClickEvents: the scrim is a pointer target only; Escape closes every layer */}
      <div className="scrim clear" onClick={() => void closeLayer()} />
      <div
        className="mcard"
        role="menu"
        aria-label={label}
        ref={cardRef}
        tabIndex={-1}
      >
        <span className="m-surface glass ovl" />
        <span
          className="m-glyph"
          // biome-ignore lint/security/noDangerouslySetInnerHtml: a copy of the trigger's own icon, rendered by our components
          dangerouslySetInnerHTML={{ __html: glyphHTML }}
        />
        <div className="m-content">
          <MenuRows items={items} />
        </div>
      </div>
    </>
  )
}

/** Beside: a card grows out of a control that stays in place ("+" turning into "×", the agent's pencil) */
function Beside({
  anchor,
  label,
  role = "dialog",
  cls = "pop",
  center,
  children,
}: {
  anchor: HTMLElement
  label: string
  role?: string
  cls?: string
  center?: boolean
  children: ReactNode
}) {
  const ref = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const card = ref.current
    const P = document.querySelector<HTMLElement>(".phone")
    if (!card || !P) return
    const PW = P.offsetWidth
    const PH = P.offsetHeight
    const a = phoneRect(anchor)
    const W = card.offsetWidth
    const H = card.offsetHeight
    const below = a.y + a.h + 8 + H < PH - 24
    const trailing = a.x + a.w / 2 > PW / 2
    const L = Math.max(
      8,
      Math.min(
        PW - 8 - W,
        center ? a.x + a.w / 2 - W / 2 : trailing ? a.x + a.w - W : a.x,
      ),
    )
    const T = below ? a.y + a.h + 8 : a.y - 8 - H
    card.style.left = `${L}px`
    card.style.top = `${T}px`
    card.style.transformOrigin = `${a.x + a.w / 2 - L}px ${a.y + a.h / 2 - T}px`
    const s0 = Math.max(0.12, Math.min(0.4, a.w / W))
    let leaving = false
    let fin: (() => void) | null = null
    const paint = (v: number) => {
      const t = Math.max(0, v)
      const settled = v >= 0.999 && v <= 1.001
      card.style.transform = settled ? "" : `scale(${s0 + (1 - s0) * t})`
      card.style.opacity = String(clamp01(t / 0.28))
      card.toggleAttribute("data-morphing", !settled && t > 0)
      if (leaving && v <= 0.02) fin?.()
    }
    const sp = spring(0, SPRING.pop, paint)
    paint(0)
    sp.set(1)
    if (reduce()) sp.set(1, true)
    anchor.setAttribute("aria-expanded", "true")
    setCtl({
      close: () =>
        new Promise<void>((res) => {
          leaving = true
          anchor.removeAttribute("aria-expanded")
          fin = () => {
            fin = null
            res()
          }
          sp.tune(...SPRING.menuClose)
          sp.set(0)
          if (reduce()) fin()
        }),
      stop: () => sp.stop(),
      after: () => anchor.removeAttribute("aria-expanded"),
    })
    card.focus({ preventScroll: true })
    return () => sp.stop()
  }, [anchor, center])
  return (
    <>
      {/* biome-ignore lint/a11y/noStaticElementInteractions lint/a11y/useKeyWithClickEvents: the scrim is a pointer target only; Escape closes every layer */}
      <div className="scrim clear" onClick={() => void closeLayer()} />
      {/* biome-ignore lint/a11y/useAriaPropsSupportedByRole: role is passed in (dialog or menu) */}
      <div
        className={`${cls} beside`}
        role={role}
        aria-label={label}
        ref={ref}
        tabIndex={-1}
      >
        <span className="m-surface glass ovl" />
        <div className="b-content">{children}</div>
      </div>
    </>
  )
}

const isPlus = (el: Element | null) =>
  !!el?.closest?.(".plusbtn,.in-plus,[data-plus]")

/** menu out of a toolbar control; a "+" control gets the beside card instead */
export function openMenu(
  anchor: HTMLElement | null | undefined,
  items: MenuItem[],
  o: { label?: string } = {},
) {
  if (!anchor || !anchor.isConnected || anchor.closest("#layer"))
    return openContext(null, null, items, o)
  if (isPlus(anchor))
    return openLayer(
      <Beside anchor={anchor} label={o.label ?? "菜单"} role="menu" cls="mcard">
        <div className="m-content" role="none">
          <MenuRows items={items} />
        </div>
      </Beside>,
      "menu",
    )
  openLayer(
    <MorphMenu anchor={anchor} items={items} label={o.label ?? "菜单"} />,
    "menu",
  )
}

export function openBeside(
  anchor: HTMLElement,
  content: ReactNode,
  o: { label?: string; center?: boolean; cls?: string } = {},
) {
  openLayer(
    <Beside anchor={anchor} label={o.label ?? ""} cls={o.cls} center={o.center}>
      {content}
    </Beside>,
    "menu",
  )
}

/** ContextMenu: the glass grows from the corner at the point it was asked for (null = centred) */
function ContextMenu({
  x,
  y,
  items,
  label,
}: {
  x: number | null
  y: number | null
  items: MenuItem[]
  label: string
}) {
  const ref = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const card = ref.current
    const P = document.querySelector<HTMLElement>(".phone")
    if (!card || !P) return
    const PW = P.offsetWidth
    const PH = P.offsetHeight
    const w = card.offsetWidth
    const h = card.offsetHeight
    const px = x ?? PW / 2 - w / 2
    const py = y ?? PH / 2 - h / 2
    const right = px + w > PW - 12
    const below = py + h > PH - 40
    card.style.left = `${Math.max(12, right ? px - w : px)}px`
    card.style.top = `${Math.max(60, below ? py - h : py)}px`
    card.style.transformOrigin = `${right ? "100%" : "0"} ${below ? "100%" : "0"}`
    const paint = (v: number) => {
      card.style.transform =
        v >= 0.999 && v <= 1.001 ? "" : `scale(${0.3 + 0.7 * v})`
      card.style.opacity = String(clamp01(clamp01(v) / 0.25))
    }
    let done: (() => void) | null = null
    const sp = spring(0, SPRING.menuOpen, (v) => {
      paint(v)
      if (v <= 0.02 && done) done()
    })
    paint(0)
    sp.set(1)
    if (reduce()) sp.set(1, true)
    setCtl({
      close: () =>
        new Promise<void>((res) => {
          done = () => {
            done = null
            res()
          }
          sp.tune(...SPRING.menuClose)
          sp.set(0)
          if (reduce()) res()
        }),
      stop: () => sp.stop(),
    })
    card.focus({ preventScroll: true })
    return () => sp.stop()
  }, [x, y])
  return (
    <>
      {/* biome-ignore lint/a11y/noStaticElementInteractions lint/a11y/useKeyWithClickEvents: the scrim is a pointer target only; Escape closes every layer */}
      <div className="scrim clear" onClick={() => void closeLayer()} />
      <div
        className="mcard ctx"
        role="menu"
        aria-label={label}
        ref={ref}
        tabIndex={-1}
      >
        <span className="m-surface glass ovl" />
        <div className="m-content">
          <MenuRows items={items} />
        </div>
      </div>
    </>
  )
}

/** x, y in phone coordinates (use phonePoint(e) for a pointer event) */
export function openContext(
  x: number | null,
  y: number | null,
  items: MenuItem[],
  o: { label?: string } = {},
) {
  openLayer(
    <ContextMenu x={x} y={y} items={items} label={o.label ?? "操作"} />,
    "menu",
  )
}

export function phonePoint(e: { clientX: number; clientY: number }) {
  const ph = document.querySelector(".phone")?.getBoundingClientRect()
  const s = scaleF()
  return {
    x: (e.clientX - (ph?.left ?? 0)) / s,
    y: (e.clientY - (ph?.top ?? 0)) / s,
  }
}

/* ---------------- Toast ---------------- */
interface ToastState {
  key: number
  text: string
  icon?: IconName
  action?: { label: string; onClick: () => void }
}
let toastState: ToastState | null = null
const toastSubs = new Set<() => void>()

/** a short note at the top; success is shown only when it really happened */
export function toast(
  text: string,
  icon?: IconName,
  action?: { label: string; onClick: () => void },
) {
  toastState = { key: ++seq, text, icon, action }
  for (const f of toastSubs) f()
}

function ToastView({ t }: { t: ToastState }) {
  const ref = useRef<HTMLDivElement>(null)
  const [gone, setGone] = useState(false)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    void anim(
      el,
      { y: [-20, 0], scale: [0.9, 1], opacity: [0, 1] },
      { k: 520, d: 34 },
    )
    const timer = window.setTimeout(
      () =>
        void anim(
          el,
          { y: [0, -14], scale: [1, 0.94], opacity: [1, 0] },
          { k: 500, d: 44 },
        ).then(() => setGone(true)),
      t.action ? 2800 : 1900,
    )
    return () => window.clearTimeout(timer)
  }, [t])
  if (gone) return null
  return (
    <div
      className={`toast glass ovl${t.action ? " has-act" : ""}`}
      role="status"
      ref={ref}
    >
      {t.icon ? <Ico n={t.icon} /> : null}
      <span>{t.text}</span>
      {t.action ? (
        <button type="button" className="t-act" onClick={t.action.onClick}>
          {t.action.label}
        </button>
      ) : null}
    </div>
  )
}

export function ToastHost() {
  const t = useSyncExternalStore(
    (f) => {
      toastSubs.add(f)
      return () => toastSubs.delete(f)
    },
    () => toastState,
  )
  return (
    <div className="toast-host" aria-live="polite">
      {t ? <ToastView key={t.key} t={t} /> : null}
    </div>
  )
}
