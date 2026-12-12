/* Sticker and big-emoji messages in chat bubbles (content_json type "sticker" / "big_emoji"). */
import { useMediaUrl } from "../api/base"
import { emojiEntry, findSticker } from "./catalog"
import "./stickers.css"

export type StickerRef =
  | { kind: "builtin"; pack: string; id: string }
  | { kind: "media"; mediaId: string }

/** what a message's content_json says to show, or null for an ordinary message */
export function stickerOf(
  json: Record<string, unknown> | null | undefined,
): StickerRef | null {
  if (json?.type !== "sticker") return null
  if (typeof json.media_id === "string")
    return { kind: "media", mediaId: json.media_id }
  if (typeof json.pack === "string" && typeof json.id === "string")
    return { kind: "builtin", pack: json.pack, id: json.id }
  return null
}
export const isBigEmoji = (json: Record<string, unknown> | null | undefined) =>
  json?.type === "big_emoji"

export function StickerPic({ s, label }: { s: StickerRef; label: string }) {
  if (s.kind === "media") return <MediaPic id={s.mediaId} />
  const c = findSticker(s.pack, s.id)
  const url = c?.pack === "emoji" ? (c.animated ?? c.url) : c?.url
  return url ? (
    <img
      className={`stk-pic ${c?.pack === "emoji" ? "emoji" : ""}`}
      src={url}
      alt={c?.label ?? label}
      draggable={false}
    />
  ) : (
    <span className="stk-pic missing">{label}</span>
  )
}

function MediaPic({ id }: { id: string }) {
  const url = useMediaUrl(id) // the full file: thumbnails would drop the animation
  return url ? (
    <img className="stk-pic" src={url} alt="表情" draggable={false} />
  ) : (
    <span className="stk-pic loading" role="img" aria-label="表情" />
  )
}

/** 1–3 emoji shown large: the Fluent picture, or Noto's animation for a single one */
export function BigEmoji({ text }: { text: string }) {
  const parts = graphemes(text).filter((g) => g.trim())
  return (
    <span className="big-emoji" role="img" aria-label={text}>
      {parts.map((g, i) => {
        const e = emojiEntry(g)
        const src = parts.length === 1 ? (e?.animated ?? e?.url) : e?.url
        return src ? (
          <img key={i} src={src} alt="" draggable={false} />
        ) : (
          <span key={i}>{g}</span>
        )
      })}
    </span>
  )
}

interface GraphemeSegmenter {
  segment(text: string): Iterable<{ segment: string }>
}
const Seg = (
  Intl as unknown as {
    Segmenter?: new (
      l: string,
      o: { granularity: "grapheme" },
    ) => GraphemeSegmenter
  }
).Segmenter
const seg = Seg ? new Seg("zh", { granularity: "grapheme" }) : null
function graphemes(text: string): string[] {
  return seg ? [...seg.segment(text)].map((s) => s.segment) : [...text]
}

/** the stickers of a post (content_json {"stickers": [...]}), in order */
export function postStickersOf(p: unknown): StickerRef[] {
  const json = (p as { content_json?: { stickers?: unknown } | null })
    .content_json
  const list = Array.isArray(json?.stickers) ? json.stickers : []
  return list.flatMap((x) => {
    const s = stickerOf(x as Record<string, unknown>)
    return s ? [s] : []
  })
}

/** a post's stickers under its text: the same pictures as in chat */
export function PostStickers({ p, big }: { p: unknown; big?: boolean }) {
  const list = postStickersOf(p)
  if (!list.length) return null
  return (
    <div className={`post-stk ${big ? "big" : ""}`}>
      {list.map((s, i) => (
        <StickerPic
          key={`${i}:${s.kind === "media" ? s.mediaId : s.id}`}
          s={s}
          label="表情"
        />
      ))}
    </div>
  )
}
