/* Emoji inside ordinary text (posts, comments, chat bubbles) drawn with our own emoji art (Fluent 3D, the same
   pictures as the emoji panel), like Telegram does, instead of the phone's system emoji.

   - Only emoji in our catalog (stickers/catalog.ts) are swapped; any other emoji stays the system one.
   - Each is a 1.2em box with the picture as its background and the real character inside, invisible: selecting
     and copying the text still gives the emoji character, screen readers read it, and a picture that has not
     loaded yet leaves an empty box of the right size (no layout jump).
   - Messages that are only 1–3 emoji keep the big (animated) version: BigEmoji in StickerView.tsx.

   Use <EmojiText text={...} /> for a plain string, or wrap already-built nodes: <EmojiText>{nodes}</EmojiText>
   swaps emoji in the string children and leaves elements (links, buttons) as they are. */
import { Children, type CSSProperties, type ReactNode } from "react"
import { emojiEntry } from "./catalog"
import "./stickers.css"

const ANY_EMOJI = /\p{Extended_Pictographic}|\p{Regional_Indicator}/u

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

/** a string as text runs and emoji boxes; the string itself when it has no emoji of ours */
export function emojiNodes(text: string, key = "e"): ReactNode[] | string {
  if (!text || !ANY_EMOJI.test(text)) return text
  const parts = seg ? [...seg.segment(text)].map((s) => s.segment) : [...text]
  const out: ReactNode[] = []
  let run = ""
  let n = 0
  for (const g of parts) {
    const url = ANY_EMOJI.test(g) ? emojiEntry(g)?.url : undefined
    if (!url) {
      run += g
      continue
    }
    if (run) out.push(run)
    run = ""
    out.push(
      <span
        key={`${key}${n++}`}
        className="emo-i"
        role="img"
        aria-label={g}
        style={{ "--emo": `url("${url}")` } as CSSProperties}
      >
        <span>{g}</span>
      </span>,
    )
  }
  if (!n) return text
  if (run) out.push(run)
  return out
}

export function EmojiText({
  text,
  children,
}: {
  text?: string
  children?: ReactNode
}) {
  if (text !== undefined) return <>{emojiNodes(text)}</>
  return (
    <>
      {Children.map(children, (c, i) =>
        typeof c === "string" ? emojiNodes(c, `c${i}-`) : c,
      )}
    </>
  )
}
