/* Small pieces shared by the messages screens: avatars with a photo, text with links, press-and-hold menus,
   a full-screen viewer for pictures and videos. */
import type { MouseEvent, PointerEvent, ReactNode } from "react"
import { MEDIA_PX, useMediaUrl } from "../../api/base"
import { Ico } from "../../core/icons"
import { Av } from "../../core/kit"
import {
  closeLayer,
  layerKind,
  type MenuItem,
  openContext,
  openLayer,
  phonePoint,
  suppressNextClick,
} from "../../core/layers"
import type { Nav } from "../../core/nav"
import { routeOfLink } from "./data"
import { EmojiText } from "../../stickers/EmojiText"

/** a person's avatar: initial on a colour, their photo over it when they have one */
export function MAv({
  name,
  id,
  media,
  cls,
}: {
  name: string
  id?: string | null
  media?: string | null
  cls?: string
}) {
  const src = useMediaUrl(media, MEDIA_PX.avatar)
  return <Av name={name} id={id} src={src} cls={cls} />
}

/* ---------------- text with links: Tiros links open in the app, others in a new tab ---------------- */
const URL_RE = /https?:\/\/[^\s<>"'，。！？、；：）】]+/g
const LINK_STYLE = {
  color: "inherit",
  textDecoration: "underline",
  wordBreak: "break-all" as const,
  font: "inherit",
  padding: 0,
}
/* a Tiros link reads as what it opens, not as the address */
const IN_APP: Record<string, string> = {
  post: "[帖子]",
  joincode: "[群聊邀请]",
  person: "[个人主页]",
}
export function Linked({ text, nav }: { text: string; nav: Nav }) {
  const out: ReactNode[] = []
  let last = 0
  for (const m of text.matchAll(URL_RE)) {
    const i = m.index ?? 0
    const url = m[0]
    if (i > last) out.push(text.slice(last, i))
    const r = routeOfLink(url)
    out.push(
      r ? (
        <button
          type="button"
          key={i}
          style={LINK_STYLE}
          onClick={() => void nav.push(r)}
        >
          {IN_APP[r.n] ?? "打开链接"}
        </button>
      ) : (
        <a
          key={i}
          href={url}
          target="_blank"
          rel="noopener noreferrer"
          style={LINK_STYLE}
        >
          {url}
        </a>
      ),
    )
    last = i + url.length
  }
  if (last < text.length) out.push(text.slice(last))
  return <EmojiText>{out}</EmojiText>
}

/* ---------------- press and hold (touch) or right-click: a context menu at the finger ---------------- */
let holdTimer = 0
let holdAt: { x: number; y: number } | null = null
let heldAt = 0
/** the element that owns the open menu keeps a mark until the menu closes */
function markWhileOpen(el: Element | null) {
  if (!el) return
  el.classList.add("ctx-on")
  const check = () => {
    if (layerKind() === "menu") window.setTimeout(check, 150)
    else el.classList.remove("ctx-on")
  }
  window.setTimeout(check, 150)
}
export function holdProps(
  items: () => MenuItem[],
  o: { label?: string; mark?: string } = {},
) {
  const open = (x: number, y: number, target: Element | null) => {
    const list = items()
    if (!list.length) return
    openContext(x, y, list, { label: o.label })
    if (o.mark) markWhileOpen(target?.closest(o.mark) ?? null)
  }
  return {
    onContextMenu: (e: MouseEvent<HTMLElement>) => {
      e.preventDefault()
      window.clearTimeout(holdTimer)
      if (Date.now() - heldAt < 700) return
      const p = phonePoint(e)
      open(p.x, p.y, e.currentTarget)
    },
    onPointerDown: (e: PointerEvent<HTMLElement>) => {
      if (e.pointerType !== "touch") return
      window.clearTimeout(holdTimer)
      holdAt = { x: e.clientX, y: e.clientY }
      const p = phonePoint(e)
      const target = e.currentTarget
      holdTimer = window.setTimeout(() => {
        heldAt = Date.now()
        suppressNextClick()
        open(p.x, p.y, target)
      }, 480)
    },
    onPointerMove: (e: PointerEvent<HTMLElement>) => {
      if (holdAt && Math.hypot(e.clientX - holdAt.x, e.clientY - holdAt.y) > 8)
        window.clearTimeout(holdTimer)
    },
    onPointerUp: () => window.clearTimeout(holdTimer),
    onPointerCancel: () => window.clearTimeout(holdTimer),
  }
}
/** a press that just opened a menu should not also act as a tap */
export const justHeld = () => Date.now() - heldAt < 700

/* ---------------- viewer for a picture or a video ---------------- */
/** a picture shown first from `src` (a thumbnail), then from the full file when `id` is given */
function ViewerImg({
  src,
  id,
  name,
}: {
  src: string
  id?: string
  name: string
}) {
  const full = useMediaUrl(id)
  return <img className="lb-fit" src={full ?? src} alt={name} />
}

export function openViewer(
  src: string,
  kind: "image" | "video",
  name: string,
  id?: string,
) {
  openLayer(
    <div className="lb" style={{ background: "rgb(0 0 0 / .92)" }}>
      <button
        type="button"
        aria-label="关闭"
        style={{ position: "absolute", inset: 0, background: "none" }}
        onClick={() => void closeLayer()}
      />
      {kind === "image" ? (
        <ViewerImg src={src} id={id} name={name} />
      ) : (
        // biome-ignore lint/a11y/useMediaCaption: user videos have no captions
        <video className="lb-v" src={src} controls autoPlay playsInline />
      )}
      <button
        type="button"
        className="circle glass lb-x"
        aria-label="关闭"
        onClick={() => void closeLayer()}
      >
        <Ico n="close" />
      </button>
    </div>,
    "lb",
  )
}
