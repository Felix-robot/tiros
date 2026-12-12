/* The Personal Agent's look (V9): the Libraries.dev BotAvatar and ThinkingOrb, vendored as ../vendor/tirosbot.js
   (it carries its own React 18 and renders into the span it is given). The look is the user's own (shape, colour,
   material, hat), saved with their agent preference; it never follows the app accent. */
import { useEffect, useRef, useState, useSyncExternalStore } from "react"
import botScript from "../vendor/tirosbot.js?url"
import { BotPic } from "./botpic"
import { reduce } from "./motion"

export interface BotLook {
  shape: string
  color: string
  material: string
  hat: string
}

export const BOT_SHAPES: [string, string][] = [
  ["spark", "星芒"],
  ["clover", "四叶"],
  ["blob", "软糖"],
  ["pebble", "卵石"],
  ["ghost", "小幽灵"],
  ["cat", "猫耳"],
  ["cloud", "云朵"],
  ["drop", "水滴"],
]
export const BOT_COLORS: [string, string, string][] = [
  ["cobalt", "钴蓝", "#4462FF"],
  ["lilac", "丁香", "#A996FF"],
  ["coral", "珊瑚", "#FF7A5C"],
  ["amber", "琥珀", "#F2B33D"],
  ["mint", "薄荷", "#3FC79E"],
  ["rose", "雾粉", "#F39AC2"],
  ["pearl", "珍珠", "#E9E5DD"],
  ["graphite", "石墨", "#3B3C42"],
]
export const BOT_MATERIALS: [string, string, Record<string, unknown>][] = [
  [
    "fabric",
    "毛绒",
    {
      shading: "fabric",
      furLength: 1.1,
      furDensity: 1.7,
      rim: 1.5,
      sheen: 0.7,
    },
  ],
  [
    "jelly",
    "果冻",
    {
      shading: "plastic",
      depth: 0.95,
      roundness: 1,
      highlight: 1.35,
      rim: 1.15,
      spread: 1.9,
      saturation: 1.7,
      jumpSquash: 1.45,
      jumpSquashEase: "bouncy",
      jumpGroundEase: "bouncy",
      jumpRiseEase: "bouncy",
    },
  ],
  [
    "soft",
    "软胶",
    { shading: "plastic", depth: 0.8, highlight: 0.55, rim: 0.35, spread: 2.2 },
  ],
]
export const BOT_HATS: [string, string][] = [
  ["none", "不戴"],
  ["santa", "圣诞帽"],
]
export const BOT_DEFAULT: BotLook = {
  shape: "spark",
  color: "cobalt",
  material: "fabric",
  hat: "none",
}
/** the brand bot: fixed (login, about, app icon) */
export const BRAND_BOT: BotLook = { ...BOT_DEFAULT }

export function parseLook(raw: unknown): BotLook {
  const o = (raw && typeof raw === "object" ? raw : {}) as Partial<BotLook>
  const pick = <T extends string>(
    v: unknown,
    list: [T, ...unknown[]][],
    d: T,
  ) => (typeof v === "string" && list.some((x) => x[0] === v) ? (v as T) : d)
  return {
    shape: pick(o.shape, BOT_SHAPES, BOT_DEFAULT.shape),
    color: pick(o.color, BOT_COLORS, BOT_DEFAULT.color),
    material: pick(o.material, BOT_MATERIALS, BOT_DEFAULT.material),
    hat: pick(o.hat, BOT_HATS, BOT_DEFAULT.hat),
  }
}

const colorOf = (k: string) =>
  (BOT_COLORS.find((c) => c[0] === k) ?? BOT_COLORS[0])[2]
const lumOf = (hex: string) => {
  const n = Number.parseInt(hex.slice(1), 16)
  const f = (c: number) => {
    const x = c / 255
    return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4
  }
  return (
    0.2126 * f((n >> 16) & 255) +
    0.7152 * f((n >> 8) & 255) +
    0.0722 * f(n & 255)
  )
}

/* ---------- the agent's real activity: working while any task runs ---------- */
let busyCount = 0
const busySubs = new Set<() => void>()
/** begin a task (a reply being composed, a search under way); call the returned function when it ends */
export function beginAgentTask(): () => void {
  busyCount++
  for (const f of busySubs) f()
  let done = false
  return () => {
    if (done) return
    done = true
    busyCount = Math.max(0, busyCount - 1)
    for (const f of busySubs) f()
  }
}
export function useAgentBusy() {
  return useSyncExternalStore(
    (f) => {
      busySubs.add(f)
      return () => busySubs.delete(f)
    },
    () => busyCount > 0,
  )
}

/* ---------- loading the renderer once ---------- */
interface BotHandle {
  set(p: Record<string, unknown>): void
  destroy(): void
}
interface TirosBotApi {
  avatar(el: HTMLElement, p: Record<string, unknown>): BotHandle
  orb(el: HTMLElement, p: Record<string, unknown>): BotHandle
  outlines: Record<string, { path: string }>
}
declare global {
  interface Window {
    TirosBot?: TirosBotApi
  }
}
let loading: Promise<TirosBotApi | null> | null = null
/** after the page has loaded and the main thread is free: the renderer is never on the first-paint path */
const idle = () =>
  new Promise<void>((res) => {
    const go = () => {
      if (typeof window.requestIdleCallback === "function")
        window.requestIdleCallback(() => res(), { timeout: 1500 })
      else setTimeout(res, 200)
    }
    if (document.readyState === "complete") go()
    else window.addEventListener("load", go, { once: true })
  })
export function loadBot(): Promise<TirosBotApi | null> {
  if (window.TirosBot) return Promise.resolve(window.TirosBot)
  if (!loading)
    loading = new Promise((res) => {
      void idle().then(() => {
        const s = document.createElement("script")
        s.src = botScript
        s.async = true
        s.onload = () => res(window.TirosBot ?? null)
        s.onerror = () => {
          loading = null
          res(null)
        }
        document.head.append(s)
      })
    })
  return loading
}

function botProps(
  api: TirosBotApi,
  look: BotLook,
  size: number,
  o: {
    state?: string
    still?: boolean
    interactive?: boolean
    turn?: number
    label?: string
    seed?: number
  },
) {
  const col = colorOf(look.color)
  const mat = (BOT_MATERIALS.find((m) => m[0] === look.material) ??
    BOT_MATERIALS[0])[2]
  /* a handle merges props on update, so every key any material can set is written each time */
  const clear = Object.fromEntries(
    BOT_MATERIALS.flatMap((m) => Object.keys(m[2])).map((k) => [k, undefined]),
  )
  const p: Record<string, unknown> = {
    ...clear,
    path: undefined,
    type: "circle",
    face: "eyes",
    size,
    color: col,
    ink: lumOf(col) < 0.22 ? "#F5F6FA" : "#1B1C22",
    hat: look.hat === "santa" ? "santa" : "none",
    accessoryColor: "#27272b",
    ...mat,
    state: o.state ?? "default",
    theme: "auto",
    turn: o.turn ?? 0.55,
    jumpEvery: 0,
    interactive: o.interactive ?? false,
    paused: !!o.still || reduce(),
    speed: 1,
    "aria-label": o.label ?? "Tiro",
  }
  if (look.shape === "spark") p.path = api.outlines.spark?.path
  else p.type = look.shape
  if (o.seed != null) p.seed = o.seed
  return p
}

/** the agent's mark: the bot (or an uploaded image, drawn as an image) */
export function AgentBot({
  look,
  size = 44,
  live,
  interactive,
  state,
  label,
  cls = "",
  still,
  turn,
  seed,
  onReady,
}: {
  look: BotLook
  size?: number
  /** called once the renderer has drawn the bot */
  onReady?: () => void
  /** keep animating at small sizes (the PA header) */
  live?: boolean
  interactive?: boolean
  state?: "default" | "working" | "sleeping"
  label?: string
  cls?: string
  still?: boolean
  turn?: number
  seed?: number
}) {
  const ref = useRef<HTMLSpanElement>(null)
  const handle = useRef<BotHandle | null>(null)
  const busy = useAgentBusy()
  const st = state ?? (busy ? "working" : "default")
  const isStill = still ?? (size <= 40 && !live)
  const key = JSON.stringify([
    look,
    size,
    st,
    isStill,
    interactive,
    turn,
    seed,
    label,
  ])
  // biome-ignore lint/correctness/useExhaustiveDependencies: every input is folded into key
  useEffect(() => {
    let alive = true
    void loadBot().then((api) => {
      if (!alive || !api || !ref.current) return
      const p = botProps(api, look, size, {
        state: st,
        still: isStill,
        interactive,
        turn,
        label,
        seed,
      })
      try {
        if (handle.current) handle.current.set(p)
        else {
          handle.current = api.avatar(ref.current, p)
          if (onReady)
            requestAnimationFrame(() =>
              requestAnimationFrame(() => alive && onReady()),
            )
        }
      } catch {
        ref.current.dataset.fail = "1"
      }
    })
    return () => {
      alive = false
    }
    // key captures every input
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
  useEffect(
    () => () => {
      handle.current?.destroy()
      handle.current = null
    },
    [],
  )
  return (
    <span
      ref={ref}
      className={`abot${cls ? ` ${cls}` : ""}`}
      style={{ ["--bs" as string]: `${size}px` }}
      aria-hidden={label ? undefined : true}
      role="img"
      aria-label={label}
    />
  )
}

export const isDefaultLook = (l: BotLook) =>
  l.shape === BOT_DEFAULT.shape &&
  l.color === BOT_DEFAULT.color &&
  l.material === BOT_DEFAULT.material &&
  l.hat === BOT_DEFAULT.hat

/** the default-look bot as a living picture; while the agent works, the real renderer takes over */
function DefaultBot({ size }: { size: number }) {
  const busy = useAgentBusy()
  const [drawn, setDrawn] = useState(false)
  useEffect(() => {
    if (!busy) setDrawn(false)
  }, [busy])
  return (
    <span className="abot-pic" style={{ ["--bs" as string]: `${size}px` }}>
      <BotPic
        id="brand"
        size={size}
        cls={busy && drawn ? "calm is-off" : "calm"}
        phase={0.35}
      />
      {busy && (
        <AgentBot
          look={BOT_DEFAULT}
          size={size}
          live
          still={false}
          cls="abot-over"
          onReady={() => setDrawn(true)}
        />
      )}
    </span>
  )
}

/** the agent's avatar frame used across the app (header, page, call).
    `live`: the real renderer, always animating (the agent's own page). Otherwise the default look is a
    pre-rendered living picture, and a customised look is drawn once and only animates while the agent works. */
export function AgentAv({
  look,
  image,
  size = 44,
  cls = "",
  live,
  name,
}: {
  look: BotLook
  image?: string | null
  size?: number
  cls?: string
  live?: boolean
  name: string
}) {
  return (
    <span
      className={`agent-av ${cls} ${image ? "is-img" : "is-bot"}`}
      role="img"
      aria-label={name}
    >
      {image ? (
        <img src={image} alt="" />
      ) : live ? (
        <AgentBot look={look} size={size} live />
      ) : isDefaultLook(look) ? (
        <DefaultBot size={size} />
      ) : (
        <CustomBot look={look} size={size} />
      )}
    </span>
  )
}

function CustomBot({ look, size }: { look: BotLook; size: number }) {
  const busy = useAgentBusy()
  return <AgentBot look={look} size={size} live={busy} still={!busy} />
}

const ORB_LABEL: Record<string, string> = {
  composing: "正在回复",
  searching: "正在找人",
  connecting: "正在连接",
  working: "正在处理",
}

/** ThinkingOrb: shows which task runs, in the place it runs */
export function Orb({
  state,
  size = 20,
  cls = "",
  label,
}: {
  state: "composing" | "searching" | "connecting" | "working"
  size?: number
  cls?: string
  label?: string
}) {
  const ref = useRef<HTMLSpanElement>(null)
  useEffect(() => {
    let h: BotHandle | null = null
    let alive = true
    /* a status that clears quickly (a run being checked as a conversation opens) never pulls in the
       renderer; until it draws, the slot shows a soft pulsing dot (tiros.css .orb-slot:empty) */
    const wait = window.TirosBot
      ? Promise.resolve()
      : new Promise((r) => window.setTimeout(r, 900))
    void wait
      .then(() => (alive ? loadBot() : null))
      .then((api) => {
        if (!alive || !api || !ref.current) return
        const dark = !!document.querySelector(".phone.dark")
        try {
          h = api.orb(ref.current, {
            state,
            size,
            theme: dark ? "dark" : "light",
            paused: reduce(),
            "aria-label": label ?? ORB_LABEL[state],
          })
        } catch {
          /* decoration */
        }
      })
    return () => {
      alive = false
      h?.destroy()
    }
  }, [state, size, label])
  return (
    <span
      ref={ref}
      className={`orb-slot${cls ? ` ${cls}` : ""}`}
      role="img"
      aria-label={label ?? ORB_LABEL[state] ?? "处理中"}
      style={{ ["--os" as string]: `${size}px` }}
    />
  )
}
