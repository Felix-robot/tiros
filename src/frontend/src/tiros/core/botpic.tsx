/* The mascot as pictures: frames rendered once from the real bot (core/bot.tsx's renderer, same looks and pose),
   an open-eye still plus a small closed-eye patch over the eyes. CSS keeps it alive (breathing, a slow bob and
   sway, a blink now and then by fading the patch in and out), all transforms and opacity, so it costs no script
   and no main-thread work. Used wherever the bot only needs to look alive: welcome, sign-in, the default-look
   avatar in the app. To re-render the frames when the renderer or a look changes, see the capture notes kept with the dev tools (dev/botpics). */
import "./botpic.css"
import blobBlink from "../assets/bot/blob-blink.webp"
import blobOpen from "../assets/bot/blob-open.webp"
import brandBlink from "../assets/bot/brand-blink.webp"
import brandOpen from "../assets/bot/brand-open.webp"
import brandSBlink from "../assets/bot/brand-s-blink.webp"
import brandSOpen from "../assets/bot/brand-s-open.webp"
import catBlink from "../assets/bot/cat-blink.webp"
import catOpen from "../assets/bot/cat-open.webp"
import cloverBlink from "../assets/bot/clover-blink.webp"
import cloverOpen from "../assets/bot/clover-open.webp"
import ghostBlink from "../assets/bot/ghost-blink.webp"
import ghostOpen from "../assets/bot/ghost-open.webp"
import pebbleBlink from "../assets/bot/pebble-blink.webp"
import pebbleOpen from "../assets/bot/pebble-open.webp"

/** where a layer sits in the bot's box: left, top, width, height as fractions of the box size */
type Rect = [number, number, number, number]
interface Layer {
  src: string
  /** a smaller copy for small sizes (the browser picks by pixel density) */
  small?: string
  /** pixel width of src and small, for srcset */
  w: number
  sw?: number
  at: Rect
}
interface Pic {
  open: Layer
  blink: Layer
}

/* rendered at 2x the size they were captured for (brand: 160, small copy 92; cast bots at their login size) */
const px = (box: number, r: Rect) => Math.round(r[2] * box * 2)
const BRAND_O: Rect = [0.0094, 0.025, 0.9844, 1.0094]
const BRAND_B: Rect = [0.2938, 0.4281, 0.4125, 0.1875]
const mk = (o: string, b: string, box: number, ro: Rect, rb: Rect): Pic => ({
  open: { src: o, w: px(box, ro), at: ro },
  blink: { src: b, w: px(box, rb), at: rb },
})

export const BOT_PICS = {
  brand: {
    open: {
      src: brandOpen,
      small: brandSOpen,
      w: px(160, BRAND_O),
      sw: px(92, BRAND_O),
      at: BRAND_O,
    },
    blink: {
      src: brandBlink,
      small: brandSBlink,
      w: px(160, BRAND_B),
      sw: px(92, BRAND_B),
      at: BRAND_B,
    },
  },
  blob: mk(
    blobOpen,
    blobBlink,
    132,
    [0.072, 0.1274, 0.9053, 0.8485],
    [0.2841, 0.4304, 0.4205, 0.197],
  ),
  clover: mk(
    cloverOpen,
    cloverBlink,
    118,
    [0.0593, 0.0695, 0.8983, 0.9025],
    [0.2924, 0.4297, 0.4322, 0.2034],
  ),
  cat: mk(
    catOpen,
    catBlink,
    70,
    [0.1357, 0.1357, 0.7571, 0.8286],
    [0.2786, 0.5, 0.4714, 0.2357],
  ),
  pebble: mk(
    pebbleOpen,
    pebbleBlink,
    100,
    [0.075, 0.195, 0.885, 0.625],
    [0.29, 0.42, 0.42, 0.205],
  ),
  ghost: mk(
    ghostOpen,
    ghostBlink,
    90,
    [0.1333, 0.1611, 0.7556, 0.8],
    [0.3, 0.4056, 0.4222, 0.2111],
  ),
} satisfies Record<string, Pic>
export type BotPicId = keyof typeof BOT_PICS

function LayerImg({ l, size, cls }: { l: Layer; size: number; cls: string }) {
  const [x, y, w, h] = l.at
  return (
    <img
      className={`bpic-i ${cls}`}
      src={l.src}
      srcSet={l.small ? `${l.small} ${l.sw}w, ${l.src} ${l.w}w` : undefined}
      sizes={l.small ? `${Math.round(w * size)}px` : undefined}
      alt=""
      draggable={false}
      decoding="async"
      style={{
        left: `${x * 100}%`,
        top: `${y * 100}%`,
        width: `${w * 100}%`,
        height: `${h * 100}%`,
      }}
    />
  )
}

/** the bot as a living picture; `phase` (0–1) staggers its breathing and blinking against the others on screen;
    cls "calm" keeps only the blink (for screens with glass controls, see botpic.css) */
export function BotPic({
  id,
  size,
  phase = 0,
  cls = "",
  label,
}: {
  id: BotPicId
  size: number
  phase?: number
  cls?: string
  label?: string
}) {
  const pic: Pic = BOT_PICS[id]
  return (
    <span
      className={`bpic${cls ? ` ${cls}` : ""}`}
      style={{
        ["--bs" as string]: `${size}px`,
        /* every bot gets its own rhythm: a slightly different blink interval and starting point */
        ["--bk" as string]: `${(8.6 + phase * 4.3).toFixed(2)}s`,
        ["--bd" as string]: `${(-phase * 9.7).toFixed(2)}s`,
      }}
      {...(label
        ? { role: "img", "aria-label": label }
        : { "aria-hidden": true })}
    >
      <span className="bpic-s">
        <span className="bpic-b">
          <LayerImg l={pic.open} size={size} cls="bpic-o" />
          <LayerImg l={pic.blink} size={size} cls="bpic-c" />
        </span>
      </span>
    </span>
  )
}
