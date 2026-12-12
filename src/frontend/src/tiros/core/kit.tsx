/* UI kit (V9): toolbar pieces, rows, switch, segmented control, tag, search field, avatar, composer.
   Class names are V9's own, so tiros.css styles them unchanged. */
import {
  type CSSProperties,
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react"
import { Ico, type IconName } from "./icons"
import { reduce, SPRING, spring } from "./motion"
import { routeKey, useNav, useRoute } from "./nav"
import { colorFor, firstChar } from "./util"

/* ---------------- toolbar ---------------- */
export function Hdr({
  l,
  c,
  r,
  cls = "",
}: {
  l?: ReactNode
  c?: ReactNode
  r?: ReactNode
  cls?: string
}) {
  return (
    <header className={`hdr ${cls}`}>
      {l ?? <Ph />}
      {c}
      {r ?? <Ph />}
    </header>
  )
}

/** toolbar buttons are glass (chrome over content); "bare" ones sit on a surface that is already material */
export function Circle({
  icon,
  label,
  onClick,
  cls = "",
  bare,
  menu,
}: {
  icon: IconName
  label: string
  onClick?: (el: HTMLButtonElement) => void
  cls?: string
  bare?: boolean
  menu?: boolean
}) {
  return (
    <button
      type="button"
      className={`circle ${bare ? "" : "glass"} ${cls}`}
      aria-label={label}
      aria-haspopup={menu ? "menu" : undefined}
      onClick={(e) => onClick?.(e.currentTarget)}
    >
      <Ico n={icon} />
    </button>
  )
}

export const Ph = () => <span className="circle ph" />

/** ToolbarTitle: text only, never a button */
export function TitlePill({ t, s }: { t: ReactNode; s?: ReactNode }) {
  return (
    // biome-ignore lint/a11y/useSemanticElements: the floating title pill keeps the V9 box styles
    <div className="title-pill" role="heading" aria-level={1}>
      <b>{t}</b>
      {s ? <small>{s}</small> : null}
    </div>
  )
}

/** the global menu opens the account drawer; set by the app shell */
export const shell = { openDrawer: (_from?: number) => {} }

export function MenuBtn() {
  return (
    <button
      type="button"
      className="circle glass menu-btn"
      aria-label="菜单"
      aria-haspopup="dialog"
      onClick={() => shell.openDrawer()}
    >
      <Ico n="menu" />
    </button>
  )
}

/** root toolbar: [menu] [centre] [contextual action] */
export function RootHdr({
  center,
  right,
  cls = "",
}: {
  center?: ReactNode
  right?: ReactNode
  cls?: string
}) {
  return (
    <Hdr l={<MenuBtn />} c={center} r={right ?? <Ph />} cls={`root ${cls}`} />
  )
}

/** pushed page toolbar: [back] [title] [action] */
export function NavBar({
  t,
  s,
  right,
  onBack,
  cls = "",
}: {
  t: ReactNode
  s?: ReactNode
  right?: ReactNode
  onBack?: () => void
  cls?: string
}) {
  const nav = useNav()
  return (
    <Hdr
      l={
        <Circle
          icon="back"
          label="返回"
          onClick={() => (onBack ? onBack() : void nav.pop())}
        />
      }
      c={<TitlePill t={t} s={s} />}
      r={right ?? <Ph />}
      cls={cls}
    />
  )
}

export function PillBtn({
  label,
  onClick,
  disabled,
  cls = "",
}: {
  label: string
  onClick: () => void
  disabled?: boolean
  cls?: string
}) {
  return (
    <button
      type="button"
      className={`pill-btn glass ${cls}`}
      onClick={onClick}
      disabled={disabled}
    >
      {label}
    </button>
  )
}

/* ---------------- rows ---------------- */
export function NRow({
  icon,
  t,
  val,
  sub,
  danger,
  acc,
  noChev,
  onClick,
  cls = "",
}: {
  icon?: IconName
  t: ReactNode
  val?: ReactNode
  sub?: ReactNode
  danger?: boolean
  acc?: boolean
  noChev?: boolean
  onClick?: () => void
  cls?: string
}) {
  return (
    <button
      type="button"
      className={`row press ${danger ? "danger" : ""} ${cls}`}
      onClick={onClick}
    >
      {icon ? (
        <span className={`gi ${acc ? "acc" : ""}`}>
          <Ico n={icon} />
        </span>
      ) : null}
      <span className="tx">
        <b>{t}</b>
        {sub ? <small>{sub}</small> : null}
      </span>
      {val !== undefined && val !== "" ? (
        <span className="val">{val}</span>
      ) : null}
      {noChev ? null : <Ico n="chev" c="chev" />}
    </button>
  )
}

export function Sw({
  on,
  onChange,
  label,
  disabled,
}: {
  on: boolean
  onChange: (v: boolean) => void
  label: string
  disabled?: boolean
}) {
  const [held, setHeld] = useState(false)
  return (
    <button
      type="button"
      className={`sw ${on ? "on" : ""}`}
      role="switch"
      aria-checked={on}
      aria-label={label}
      disabled={disabled}
      data-held={held ? "" : undefined}
      onPointerDown={() => {
        setHeld(true)
        const up = () => {
          setHeld(false)
          window.removeEventListener("pointerup", up)
          window.removeEventListener("pointercancel", up)
        }
        window.addEventListener("pointerup", up)
        window.addEventListener("pointercancel", up)
      }}
      onClick={() => onChange(!on)}
    >
      <span className="knob" />
    </button>
  )
}

export function TRow({
  t,
  sub,
  on,
  onChange,
  disabled,
}: {
  t: ReactNode
  sub?: ReactNode
  on: boolean
  onChange: (v: boolean) => void
  disabled?: boolean
}) {
  return (
    <div className="row">
      <div className="tx">
        <b>{t}</b>
        {sub ? <small>{sub}</small> : null}
      </div>
      <Sw
        on={on}
        onChange={onChange}
        label={typeof t === "string" ? t : ""}
        disabled={disabled}
      />
    </div>
  )
}

/* ---------------- segmented control: the selection slides as a lens that lifts on the way ---------------- */
function slideLens(lens: HTMLElement, fromX: number, toX: number) {
  const st = { x: fromX, lift: 0 }
  const w = lens.offsetWidth || 60
  const h = lens.offsetHeight || 30
  const paint = () => {
    lens.style.transform = `translateX(${st.x}px) scale(${1 + (12 / w) * st.lift},${1 + (8 / h) * st.lift})`
  }
  const xs = spring(fromX, SPRING.slide, (v) => {
    st.x = v
    paint()
  })
  spring(0, SPRING.lift, (v) => {
    st.lift = v
    paint()
  })
  paint()
  if (reduce() || fromX === toX) {
    st.x = toX
    paint()
    return
  }
  xs.set(toX)
}

export function Seg<T extends string>({
  items,
  active,
  onChange,
  id,
}: {
  items: [T, string][]
  active: T
  onChange: (id: T) => void
  id?: string
}) {
  const ref = useRef<HTMLDivElement>(null)
  const prev = useRef<number | null>(null)
  useLayoutEffect(() => {
    const seg = ref.current
    if (!seg) return
    const bs = [...seg.querySelectorAll<HTMLButtonElement>("button")]
    const i = items.findIndex(([k]) => k === active)
    const lens = seg.querySelector<HTMLElement>(".ind")
    if (i < 0 || !lens || !bs[i]) return
    lens.style.width = `${bs[i].offsetWidth}px`
    const x = (b: HTMLElement) => b.offsetLeft - 2
    const from =
      prev.current != null && bs[prev.current] ? x(bs[prev.current]) : x(bs[i])
    slideLens(lens, from, x(bs[i]))
    prev.current = i
  }, [active, items])
  return (
    <div className="seg" role="tablist" id={id} ref={ref}>
      <i className="ind" aria-hidden="true" />
      {items.map(([k, l]) => (
        <button
          type="button"
          role="tab"
          key={k}
          aria-selected={k === active}
          className={k === active ? "on" : ""}
          onClick={() => onChange(k)}
        >
          {l}
        </button>
      ))}
    </div>
  )
}

/* ---------------- Tag (a Tiros component, not a button): Icon · Label · Remove ---------------- */
export function TagChip({
  label,
  icon,
  onRemove,
  onClick,
  pressed,
  cls = "",
  title,
  children,
}: {
  label: string
  icon?: IconName
  onRemove?: () => void
  onClick?: () => void
  pressed?: boolean
  cls?: string
  title?: string
  children?: ReactNode
}) {
  const inner = (
    <>
      {icon ? (
        <span className="tag-ic">
          <Ico n={icon} />
        </span>
      ) : null}
      <span className="tag-l">{children ?? label}</span>
      {onRemove ? (
        <button
          type="button"
          className="tag-x"
          aria-label={`移除标签 ${label}`}
          onClick={(e) => {
            e.stopPropagation()
            onRemove()
          }}
        >
          <Ico n="close" />
        </button>
      ) : null}
    </>
  )
  const c = `tag ${icon ? "has-ic" : ""} ${onRemove ? "has-x" : ""} ${cls}`
  if (onClick)
    return (
      <button
        type="button"
        className={`${c} press`}
        aria-pressed={pressed}
        onClick={onClick}
      >
        {inner}
      </button>
    )
  return (
    <span className={c} title={title}>
      {inner}
    </span>
  )
}

/* ---------------- SearchField: icon, input, clear button that shows once there is text ---------------- */
export function SearchField({
  value,
  onChange,
  placeholder,
  label,
  autoFocus,
  onSubmit,
}: {
  value: string
  onChange: (v: string) => void
  placeholder: string
  label?: string
  autoFocus?: boolean
  onSubmit?: (v: string) => void
}) {
  const ref = useRef<HTMLInputElement>(null)
  useEffect(() => {
    if (!autoFocus) return
    const t = window.setTimeout(
      () => ref.current?.focus({ preventScroll: true }),
      reduce() ? 0 : 300,
    )
    return () => window.clearTimeout(t)
  }, [autoFocus])
  return (
    // biome-ignore lint/a11y/useSemanticElements: <search> is not styled by the V9 CSS
    <div className={`search ${value ? "has-v" : ""}`} role="search">
      <Ico n="search" />
      <input
        ref={ref}
        placeholder={placeholder}
        value={value}
        autoComplete="off"
        aria-label={label ?? placeholder}
        enterKeyHint="search"
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.nativeEvent.isComposing) onSubmit?.(value)
        }}
      />
      <button
        type="button"
        className="clr"
        aria-label="清除"
        onClick={() => {
          onChange("")
          ref.current?.focus()
        }}
      >
        <Ico n="close" />
      </button>
    </div>
  )
}

/* ---------------- Icon + Badge ---------------- */
export function Badge({ n }: { n: number }) {
  if (!n) return null
  const t = n > 99 ? "99+" : String(n)
  return (
    <span className="badge" data-n={t}>
      {t}
    </span>
  )
}

export function IconBadge({ icon, n }: { icon: IconName; n: number }) {
  return (
    <span className="ib">
      <Ico n={icon} />
      <Badge n={n} />
    </span>
  )
}

/* ---------------- avatar: initial on a colour, the photo over it when there is one ---------------- */
export function Av({
  name,
  id,
  src,
  cls = "",
  self,
}: {
  name: string | null | undefined
  /** stable id for the colour */
  id?: string | null
  src?: string | null
  cls?: string
  self?: boolean
}) {
  const [broken, setBroken] = useState(false)
  return (
    <div
      className={`av ${self ? "c-self" : `c-${colorFor(id ?? name)}`} ${cls}`}
      role="img"
      aria-label={name ?? ""}
    >
      {firstChar(name)}
      {src && !broken ? (
        <img src={src} alt="" onError={() => setBroken(true)} />
      ) : null}
    </div>
  )
}

/* ---------------- states ---------------- */
export function Blank({
  title,
  children,
}: {
  title?: ReactNode
  children?: ReactNode
}) {
  return (
    <div className="blank">
      {title ? <b>{title}</b> : null}
      {children}
    </div>
  )
}

/** placeholder shapes shown while a page's first data comes in: light shimmer, still for reduced motion */
export function Skel({
  kind = "list",
  n,
}: {
  kind?: "list" | "chat" | "post" | "cards"
  n?: number
}) {
  const rows = Array.from({ length: n ?? (kind === "post" ? 1 : 6) })
  return (
    <div className={`skel skel-${kind}`} role="status" aria-busy="true">
      <span className="sr">正在加载</span>
      {rows.map((_, i) =>
        kind === "chat" ? (
          <i key={i} className={`sk-bub${i % 3 === 1 ? " out" : ""}`} />
        ) : (
          <div key={i} className="sk-row">
            <i className="sk-av" />
            <span>
              <i
                className="sk-l"
                style={{ width: `${46 + ((i * 17) % 30)}%` }}
              />
              <i
                className="sk-l sm"
                style={{ width: `${62 + ((i * 23) % 30)}%` }}
              />
              {kind === "post" || kind === "cards" ? (
                <i className="sk-blk" />
              ) : null}
            </span>
          </div>
        ),
      )}
    </div>
  )
}

/** a page or section waiting for its data: skeleton rows by default; `skel={false}` keeps the small dots
    (loading more, searching) */
export function Loading({
  label = "正在加载",
  skel = "list",
}: {
  label?: string
  skel?: "list" | "chat" | "post" | "cards" | false
}) {
  if (skel && label === "正在加载") return <Skel kind={skel} />
  return (
    <div className="blank loading" role="status" aria-live="polite">
      <span className="dots" aria-hidden="true">
        <i />
        <i />
        <i />
      </span>
      <span className="sr">{label}</span>
    </div>
  )
}

/** upload progress over a thumbnail: a ring with the percentage (a spinning ring while the size is unknown) */
export function UpProg({ prog }: { prog?: number }) {
  const det = prog != null
  return (
    <span
      className={`upring${det ? "" : " spin"}`}
      role="progressbar"
      aria-label="上传进度"
      aria-valuenow={det ? Math.round(prog * 100) : undefined}
      style={
        det ? ({ "--p": Math.max(0.02, prog) } as CSSProperties) : undefined
      }
    >
      <svg viewBox="0 0 36 36" aria-hidden="true">
        <circle cx="18" cy="18" r="15.5" />
        <circle cx="18" cy="18" r="15.5" pathLength="1" />
      </svg>
      {det ? <b>{Math.round(prog * 100)}%</b> : null}
    </span>
  )
}

export function ErrorBlank({
  error,
  retry,
}: {
  error: unknown
  retry?: () => void
}) {
  return (
    <div className="blank">
      <b>没有加载出来</b>
      {errorText(error)}
      {retry ? (
        <div style={{ marginTop: 14 }}>
          <button type="button" className="btn gray sm" onClick={retry}>
            重试
          </button>
        </div>
      ) : null}
    </div>
  )
}

/** a readable message from an API error (problem+json `detail`, or a network failure) */
export function errorText(e: unknown): string {
  const any = e as {
    response?: {
      status?: number
      data?: { detail?: unknown; message?: unknown; code?: string }
    }
    message?: string
  } | null
  const status = any?.response?.status
  const data = any?.response?.data
  const detail = data?.detail
  const nested =
    detail && typeof detail === "object" && !Array.isArray(detail)
      ? (detail as { message?: unknown }).message
      : undefined
  /* our own thrown Errors carry a Chinese sentence; English ones (TypeError, "Failed to fetch") stay in the console */
  if (!any?.response && typeof any?.message === "string") {
    if (/[\u4e00-\u9fff]/.test(any.message)) return any.message
    if (any.message) console.warn(e)
  }
  /* the server's own sentence when it wrote one for people (Chinese); English details are developer text */
  for (const t of [detail, nested, data?.message])
    if (typeof t === "string" && /[\u4e00-\u9fff]/.test(t)) return t
  if (Array.isArray(detail) || status === 422)
    return "填写的内容格式不对，请检查后再试。"
  if (status === 401) return "登录已失效，请重新登录。"
  if (status === 403) return "没有权限做这件事。"
  if (status === 404) return "内容不存在或已被删除。"
  if (status === 412) return "内容刚被改过，请刷新后再试。"
  if (status === 413) return "内容太大了，请删减后再试。"
  if (status === 429) return "操作太频繁了，请稍后再试。"
  if (status && status >= 500) return "服务器出了点问题，请稍后再试。"
  if (
    /Network ?Error|Failed to fetch|Load failed/i.test(any?.message ?? "") ||
    !navigator.onLine
  )
    return "网络连接不上，请检查网络后再试。"
  return "出了点问题，请稍后再试。"
}

/* ---------------- form field ---------------- */
export function Field({
  label,
  value,
  onChange,
  placeholder,
  area,
  max,
  hint,
  autoFocus,
  type = "text",
  name,
  autoComplete = "off",
}: {
  label: ReactNode
  value: string
  onChange: (v: string) => void
  placeholder?: string
  area?: boolean
  max?: number
  hint?: ReactNode
  autoFocus?: boolean
  type?: string
  name?: string
  autoComplete?: string
}) {
  return (
    // biome-ignore lint/a11y/noLabelWithoutControl: the control is the input or textarea below
    <label className="field">
      <span>{label}</span>
      {area ? (
        <textarea
          name={name}
          placeholder={placeholder}
          // biome-ignore lint/a11y/noAutofocus: only prompts that open for typing pass autoFocus
          autoFocus={autoFocus}
          maxLength={max ?? 200}
          value={value}
          onChange={(e) => onChange(e.target.value)}
        />
      ) : (
        <input
          name={name}
          type={type}
          value={value}
          placeholder={placeholder}
          // biome-ignore lint/a11y/noAutofocus: only prompts that open for typing pass autoFocus
          autoFocus={autoFocus}
          autoComplete={autoComplete}
          maxLength={max ?? 60}
          onChange={(e) => onChange(e.target.value)}
        />
      )}
      {hint ? <span className="hintline">{hint}</span> : null}
    </label>
  )
}

/** an entry of the composer's @ picker (group chats): picking it replaces "@query" with `${insert} ` */
export interface MentionOption {
  key: string
  insert: string
  name: string
  sub?: string
  av: ReactNode
  /** lower-case strings the text typed after @ is looked for in */
  match: string[]
}
/** "@query" right before the caret ("@" or full-width "＠", not inside an email or word) */
function mentionAt(v: string, caret: number) {
  const m = /(?:^|[^a-zA-Z0-9_.])[@＠]([^\s@＠]{0,20})$/.exec(v.slice(0, caret))
  return m ? { start: caret - m[1].length - 1, q: m[1].toLowerCase() } : null
}

/* ---------------- Composer: one component for chats, the Personal Agent and comments ----------------
   [ + ]  [ text ··········· (↑) ]  the "+" is its own round control on the left; send lives inside the field.
   The field grows upward to six lines, then scrolls inside it. Drafts are kept per page. */
export function Composer({
  placeholder,
  label,
  onSend,
  onPlus,
  plusLabel = "添加",
  max = 2000,
  replyTo,
  onClearReply,
  disabled,
  canSendEmpty,
  attachments,
  draftKey,
  mentions,
  panel,
}: {
  placeholder: string
  label?: string
  /** return false (or a promise of false) to keep the text */
  onSend: (text: string) => unknown
  onPlus?: (anchor: HTMLButtonElement) => void
  plusLabel?: string
  max?: number
  replyTo?: ReactNode
  onClearReply?: () => void
  disabled?: boolean
  /** attachments are ready to send even without text */
  canSendEmpty?: boolean
  attachments?: ReactNode
  draftKey?: string
  /** typing @ opens a picker of these above the field */
  mentions?: MentionOption[]
  /** a panel under the field, toggled by the 😊 button (the chat sticker panel); insert() puts text at the caret */
  panel?: (c: { insert: (s: string) => void; close: () => void }) => ReactNode
}) {
  const nav = useNav()
  const route = useRoute()
  const key = draftKey ?? routeKey(route)
  const [text, setText] = useState(() => nav.drafts[key] ?? "")
  const ta = useRef<HTMLTextAreaElement>(null)
  const fit = () => {
    const t = ta.current
    if (!t) return
    t.style.height = "22px"
    const sh = t.scrollHeight
    t.style.height = `${Math.min(132, sh)}px`
    t.classList.toggle("over", sh > 134)
  }
  useLayoutEffect(fit)
  /* @ picker: opens while the caret is right after "@query"; Esc hides it for that @ */
  const [at, setAt] = useState<{ start: number; q: string } | null>(null)
  const [hidAt, setHidAt] = useState(-1)
  const [active, setActive] = useState(0)
  const [maxH, setMaxH] = useState(240)
  const form = useRef<HTMLFormElement>(null)
  const look = () => {
    const t = ta.current
    if (!mentions || !t) return
    const next = mentionAt(t.value, t.selectionStart ?? t.value.length)
    setAt((old) =>
      old?.start === next?.start && old?.q === next?.q ? old : next,
    )
    if (!next || next.start !== at?.start) setActive(0)
    if (!next) setHidAt(-1)
  }
  const options =
    at && at.start !== hidAt && mentions
      ? mentions
          .filter((o) => !at.q || o.match.some((x) => x.includes(at.q)))
          .slice(0, 40)
      : []
  const open = options.length > 0
  /* fit between the header and the field, inside the visible viewport (keyboard up) */
  useEffect(() => {
    if (!open) return
    const vv = window.visualViewport
    const size = () => {
      const top = form.current?.getBoundingClientRect().top ?? 0
      const avail = top - (vv?.offsetTop ?? 0) - 88
      setMaxH(Math.max(96, Math.min(264, avail)))
    }
    size()
    vv?.addEventListener("resize", size)
    vv?.addEventListener("scroll", size)
    return () => {
      vv?.removeEventListener("resize", size)
      vv?.removeEventListener("scroll", size)
    }
  }, [open])
  const pick = (o: MentionOption) => {
    const t = ta.current
    if (!t || !at) return
    const caret = t.selectionStart ?? text.length
    const head = `${text.slice(0, at.start)}${o.insert} `
    const v = head + text.slice(caret).replace(/^ /, "")
    setText(v)
    nav.drafts[key] = v
    setAt(null)
    requestAnimationFrame(() => {
      t.focus()
      t.setSelectionRange(head.length, head.length)
    })
  }
  const [panelOpen, setPanelOpen] = useState(false)
  // tap anywhere outside the panel and the composer (e.g. the messages above) closes it,
  // like a keyboard
  useEffect(() => {
    if (!panelOpen) return
    const down = (e: PointerEvent) => {
      const t = e.target as Element | null
      if (t?.closest(".stk-panel, form.composer, .sheet, .lightbox")) return
      setPanelOpen(false)
    }
    document.addEventListener("pointerdown", down, true)
    return () => document.removeEventListener("pointerdown", down, true)
  }, [panelOpen])
  const insert = (s: string) => {
    const t = ta.current
    const a = t?.selectionStart ?? text.length
    const b = t?.selectionEnd ?? text.length
    const v = (text.slice(0, a) + s + text.slice(b)).slice(0, max)
    setText(v)
    nav.drafts[key] = v
    requestAnimationFrame(() =>
      t?.setSelectionRange(a + s.length, a + s.length),
    )
  }
  const send = async (e?: FormEvent) => {
    e?.preventDefault()
    const v = text.trim()
    if ((!v && !canSendEmpty) || disabled) return
    const keep = await onSend(v)
    if (keep === false) return
    setText("")
    delete nav.drafts[key]
  }
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (open && !e.nativeEvent.isComposing) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault()
        const d = e.key === "ArrowDown" ? 1 : -1
        setActive((i) => (i + d + options.length) % options.length)
        return
      }
      if (e.key === "Enter" || e.key === "Tab") {
        e.preventDefault()
        pick(options[Math.min(active, options.length - 1)])
        return
      }
      if (e.key === "Escape") {
        /* closes only the picker, not the page */
        e.preventDefault()
        e.stopPropagation()
        setHidAt(at?.start ?? -1)
        return
      }
    }
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      void send()
    }
  }
  const composer = (
    <form className="composer" onSubmit={send} ref={form}>
      {open ? (
        <div
          className="mention-pick glass"
          role="listbox"
          id="mention-pick"
          aria-label="选择要 @ 的人"
          style={{ maxHeight: maxH }}
        >
          {options.map((o, i) => (
            <button
              type="button"
              role="option"
              aria-selected={i === active}
              key={o.key}
              className={`mp-row${i === active ? " on" : ""}`}
              tabIndex={-1}
              /* keep the keyboard up and the caret where it is */
              onPointerDown={(e) => e.preventDefault()}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => pick(o)}
            >
              {o.av}
              <span className="mp-txt">
                <span className="mp-name">{o.name}</span>
                {o.sub ? <span className="mp-sub">{o.sub}</span> : null}
              </span>
            </button>
          ))}
        </div>
      ) : null}
      {onPlus ? (
        <div className="cx-lead">
          <button
            type="button"
            className="plusbtn glass"
            aria-label={plusLabel}
            aria-haspopup="menu"
            onClick={(e) => onPlus(e.currentTarget)}
          >
            <Ico n="plus" />
          </button>
        </div>
      ) : null}
      <div className="inbox glass">
        {replyTo ? (
          <span className="reply-to">
            {replyTo}
            {onClearReply ? (
              <button
                type="button"
                className="link"
                onClick={onClearReply}
                aria-label="取消回复"
              >
                <Ico n="close" />
              </button>
            ) : null}
          </span>
        ) : null}
        {attachments ? <div className="cx-att">{attachments}</div> : null}
        <textarea
          ref={ta}
          rows={1}
          placeholder={placeholder}
          aria-label={label ?? placeholder}
          maxLength={max}
          enterKeyHint="send"
          value={text}
          onChange={(e) => {
            setText(e.target.value)
            nav.drafts[key] = e.target.value
            look()
          }}
          onSelect={look}
          onFocus={panel ? () => setPanelOpen(false) : undefined}
          onBlur={() => setAt(null)}
          onKeyDown={onKey}
          aria-controls={open ? "mention-pick" : undefined}
          aria-autocomplete={mentions ? "list" : undefined}
        />
        {panel ? (
          <button
            type="button"
            className="cx-emo"
            aria-label={panelOpen ? "收起表情，打开键盘" : "表情"}
            aria-expanded={panelOpen}
            disabled={disabled}
            onClick={() => {
              if (panelOpen) {
                setPanelOpen(false)
                ta.current?.focus()
              } else {
                ta.current?.blur()
                setPanelOpen(true)
              }
            }}
          >
            <Ico n={panelOpen ? "keyboard" : "smile"} />
          </button>
        ) : null}
        <button
          className="send"
          type="submit"
          aria-label="发送"
          disabled={disabled || (!text.trim() && !canSendEmpty)}
        >
          <Ico n="up" />
        </button>
      </div>
    </form>
  )
  if (!panel) return composer
  return (
    <>
      {composer}
      {panelOpen && !disabled
        ? panel({ insert, close: () => setPanelOpen(false) })
        : null}
    </>
  )
}
