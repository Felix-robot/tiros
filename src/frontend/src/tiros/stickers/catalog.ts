/* Sticker and emoji catalog for the chat UI (see README.md in this folder).
   Built-in packs ship with the app as hashed files (Vite -> COS bucket), each loaded only when shown:
   - emoji: open-source emoji. Picker / default = Fluent Emoji 3D (MIT, static 128 px);
            a single big emoji may animate with Noto Animated Emoji (CC BY 4.0, 72 px, 8 fps).
   - tiro:  the mascot pack, rendered with the mascot renderer (dev/stickers/render), 240 px animated WebP.
   User stickers (uploads / saved) come from the API: GET /stickers/me, picture at /media/<media_id>.
   The server accepts exactly the ids listed here (backend/app/stickers/builtin.py; a test keeps them equal). */
import { EMOJI } from "./emojiData"
import { TIRO } from "./tiroData"

type UrlMap = Record<string, string>
const urls = (m: Record<string, unknown>): UrlMap => {
  const out: UrlMap = {}
  for (const [k, v] of Object.entries(m)) {
    const name = k.slice(k.lastIndexOf("/") + 1).replace(/\.webp$/, "")
    out[name] = v as string
  }
  return out
}
/* eager: only the URL strings are bundled (a few KB), never the pictures */
const FLUENT = urls(
  import.meta.glob("./assets/fluent/*.webp", {
    eager: true,
    query: "?url",
    import: "default",
  }),
)
const NOTO = urls(
  import.meta.glob("./assets/noto/*.webp", {
    eager: true,
    query: "?url",
    import: "default",
  }),
)
const TIRO_URL = urls(
  import.meta.glob("./assets/tiro/*.webp", {
    eager: true,
    query: "?url",
    import: "default",
  }),
)
export type PackId = "emoji" | "tiro"

export interface CatalogSticker {
  pack: PackId
  id: string
  /** Chinese name / caption: alt text, search, and the message's plain-text fallback "[label]" */
  label: string
  /** picker / message picture; undefined while a pack's art is not built yet */
  url?: string
  /** emoji only: animated version for a single big emoji (Noto), if there is one */
  animated?: string
  /** emoji only: the emoji character */
  char?: string
}

export interface Pack {
  id: PackId
  name: string
  items: CatalogSticker[]
}

export const PACKS: Pack[] = [
  {
    id: "tiro",
    name: "Tiro",
    items: TIRO.map(([id, label]) => ({
      pack: "tiro",
      id,
      label,
      url: TIRO_URL[id],
    })),
  },
  {
    id: "emoji",
    name: "表情",
    items: EMOJI.map(([id, char, label]) => ({
      pack: "emoji",
      id,
      label,
      char,
      url: FLUENT[id],
      animated: NOTO[id],
    })),
  },
]

const BY_KEY = new Map<string, CatalogSticker>(
  PACKS.flatMap((p) => p.items.map((s) => [`${s.pack}:${s.id}`, s] as const)),
)
export function findSticker(
  pack: string,
  id: string,
): CatalogSticker | undefined {
  return BY_KEY.get(`${pack}:${id}`)
}

/* ---------- emoji in text ---------- */

const EMOJI_BY_CHAR = new Map(
  PACKS[1].items.map((s) => [s.char?.replace(/️/g, "") ?? "", s] as const),
)
/** the catalog entry for an emoji character (variation selectors ignored), for the animated big version */
export function emojiEntry(char: string): CatalogSticker | undefined {
  return EMOJI_BY_CHAR.get(char.replace(/️/g, ""))
}

interface GraphemeSegmenter {
  segment(text: string): Iterable<{ segment: string }>
}
const SegmenterCtor = (
  Intl as unknown as {
    Segmenter?: new (
      locale: string,
      o: { granularity: "grapheme" },
    ) => GraphemeSegmenter
  }
).Segmenter
const segmenter = SegmenterCtor
  ? new SegmenterCtor("zh", { granularity: "grapheme" })
  : null
const EMOJI_RE = /\p{Extended_Pictographic}|\p{Regional_Indicator}/u

/** 1-3 emoji and nothing else: send with content_json {"type":"big_emoji"}.
    Mirrors backend big_emoji_count (app/stickers/messages.py). */
export function bigEmojiCount(text: string): number {
  let count = 0
  const rest = text
  const parts = segmenter
    ? [...segmenter.segment(rest)].map((s) => s.segment)
    : [...rest]
  for (const g of parts) {
    if (!g.trim()) continue
    if (!EMOJI_RE.test(g)) return 0
    count++
  }
  return count <= 3 ? count : 0
}

/* ---------- what to send ---------- */

export interface StickerMessage {
  content: string
  content_json: Record<string, string>
}

/** a built-in sticker message (groups: POST /rooms/{id}/messages, direct: POST /conversations/{id}/messages) */
export function builtinStickerMessage(s: CatalogSticker): StickerMessage {
  return {
    content: `[${s.label}]`,
    content_json: { type: "sticker", pack: s.pack, id: s.id },
  }
}

/** a user sticker (from GET /stickers/me) */
export function userStickerMessage(mediaId: string): StickerMessage {
  return {
    content: "[贴纸]",
    content_json: { type: "sticker", media_id: mediaId },
  }
}
