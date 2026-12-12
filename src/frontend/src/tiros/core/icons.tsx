/* Icons from the Tiros V9 prototype (SF Symbols-like strokes, 24×24, stroke 1.6 screen px).
   The path strings are constants written here, never user data, so rendering them as markup is safe. */
import type { CSSProperties } from "react"

export const ICONS = {
  back: '<path d="m15 5-7 7 7 7"/>',
  pin: '<path d="M9 4h6l-1 6 3 3v1H7v-1l3-3zM12 14v6"/>',
  eyeoff:
    '<path d="M3 3l18 18M10.6 6.1A9.8 9.8 0 0 1 12 6c5 0 8.5 4 9.5 6-.4.9-1.2 2-2.3 3.1M6.6 6.6C4.6 7.9 3.1 10 2.5 12c1 2 4.5 6 9.5 6 1.6 0 3-.4 4.3-1M9.9 9.9a3 3 0 0 0 4.2 4.2"/>',
  unread: '<path d="M4 6h11M4 12h9M4 18h16"/><circle cx="19" cy="7" r="2.5"/>',
  read: '<path d="m4 12 5 5L20 6"/>',
  export:
    '<path d="M12 15V3m-5 5 5-5 5 5M5 14v5a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-5"/>',
  chev: '<path d="m9 5 7 7-7 7"/>',
  up: '<path d="M12 19V5m-6 6 6-6 6 6"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  smile:
    '<circle cx="12" cy="12" r="9"/><path d="M8.2 14.2a4.6 4.6 0 0 0 7.6 0"/><circle cx="9" cy="9.8" r="1.1" fill="currentColor" stroke="none"/><circle cx="15" cy="9.8" r="1.1" fill="currentColor" stroke="none"/>',
  keyboard:
    '<rect x="3" y="6" width="18" height="12" rx="2.5"/><path d="M7 10h.01M10.5 10h.01M14 10h.01M17.5 10h.01M8 14h8"/>',
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
  more: '<circle cx="5" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="19" cy="12" r="1.6" fill="currentColor" stroke="none"/>',
  search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4 4"/>',
  chat: '<path d="M20.5 11.5a8.5 8.5 0 0 1-8.5 8.5 9 9 0 0 1-3.7-.8L4 21l1.3-4.4a8.5 8.5 0 1 1 15.2-5.1Z"/>',
  spark:
    '<path d="M12 3c.6 4.6 2.4 6.4 7 7-4.6.6-6.4 2.4-7 7-.6-4.6-2.4-6.4-7-7 4.6-.6 6.4-2.4 7-7Z"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  users:
    '<circle cx="9" cy="8" r="3"/><path d="M2.5 20v-1a6.5 6.5 0 0 1 13 0v1M16 5a3 3 0 0 1 0 6m2 3a5 5 0 0 1 4 5v1"/>',
  person:
    '<circle cx="12" cy="8" r="3.5"/><path d="M5 20v-1a7 7 0 0 1 14 0v1"/>',
  userplus:
    '<circle cx="10" cy="8" r="3.5"/><path d="M3 20v-1a7 7 0 0 1 11-5.7M18 14v6m-3-3h6"/>',
  /* V8: the clapper is centred under the body with a clear gap, the same size in both bells */
  bell: '<path d="M5.5 16.5h13l-1.6-2.6V10a4.9 4.9 0 0 0-9.8 0v3.9z"/><path d="M10 19.6a2.2 2.2 0 0 0 4 0"/>',
  belloff:
    '<path d="M16.9 13.2V10a4.9 4.9 0 0 0-8.3-3.5M7.1 10v3.9l-1.6 2.6h11"/><path d="M10 19.6a2.2 2.2 0 0 0 4 0M4 4l16 16"/>',
  link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
  shield: '<path d="m12 3 8 3v6c0 4-4 7-8 9-4-2-8-5-8-9V6z"/>',
  lock: '<rect x="5" y="11" width="14" height="10" rx="2.5"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
  /* V8: the three dots sit well inside the outline (≥ 3.5 units from it) and are filled, not outlined */
  palette:
    '<path d="M12 3.2a8.8 8.8 0 1 0 0 17.6c1.2 0 1.9-.8 1.9-1.8 0-.5-.2-.9-.5-1.3-.3-.3-.5-.8-.5-1.3 0-1 .8-1.8 1.8-1.8h2.2c2.3 0 4.1-1.9 4.1-4.2 0-4-4-7.2-9-7.2Z"/><circle cx="7.9" cy="11.2" r="1.15" fill="currentColor" stroke="none"/><circle cx="10.6" cy="7.6" r="1.15" fill="currentColor" stroke="none"/><circle cx="15" cy="7.9" r="1.15" fill="currentColor" stroke="none"/>',
  brain:
    '<path d="M12 5a4 4 0 0 0-7 3 4 4 0 0 0-1 7 4 4 0 0 0 8 2V5Zm0 0a4 4 0 0 1 7 3 4 4 0 0 1 1 7 4 4 0 0 1-8 2"/>',
  edit: '<path d="M4 20h4L19 9l-4-4L4 16zM14 6l4 4"/>',
  trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
  pause: '<path d="M9 5v14M15 5v14"/>',
  play: '<path d="m8 5 11 7-11 7z"/>',
  flag: '<path d="M5 21V4m0 0h11l-2 4 2 4H5"/>',
  block: '<circle cx="12" cy="12" r="9"/><path d="m5.6 5.6 12.8 12.8"/>',
  history: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5M12 7v5l3 2"/>',
  image:
    '<rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="8.5" cy="9.5" r="1.8"/><path d="m3 17 5-4 4 3 4-5 5 6"/>',
  camera:
    '<path d="M4 8h3l2-3h6l2 3h3v11H4z"/><circle cx="12" cy="13" r="3.5"/>',
  film: '<rect x="3" y="5" width="18" height="14" rx="3"/><path d="m10 9 5 3-5 3z"/>',
  file: '<path d="M6 3h8l5 5v13H6zM14 3v6h5"/>',
  folder:
    '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  phone:
    '<path d="M5 4h3l2 5-2 1.5a11 11 0 0 0 5.5 5.5L15 14l5 2v3a2 2 0 0 1-2 2A15 15 0 0 1 3 6a2 2 0 0 1 2-2"/>',
  video:
    '<rect x="3" y="6" width="13" height="12" rx="3"/><path d="m16 10 5-3v10l-5-3"/>',
  mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>',
  micoff:
    '<path d="M15 9V6a3 3 0 0 0-6 0v5a3 3 0 0 0 4.5 2.6M5 11a7 7 0 0 0 11.5 5.3M19 11a7 7 0 0 1-.4 2.3M12 18v3M3 3l18 18"/>',
  speaker:
    '<path d="M4 9h4l5-4v14l-5-4H4zM16 9a4 4 0 0 1 0 6M18.5 6.5a8 8 0 0 1 0 11"/>',
  copy: '<rect x="8" y="8" width="12" height="12" rx="2.5"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
  /* share: an open box with the arrow leaving through the gap in its top (one glyph for every share entry) */
  share:
    '<path d="M12 14.5V3.5M8.3 7.2 12 3.5l3.7 3.7M8.8 10H7.2A2.2 2.2 0 0 0 5 12.2v6.6A2.2 2.2 0 0 0 7.2 21h9.6a2.2 2.2 0 0 0 2.2-2.2v-6.6a2.2 2.2 0 0 0-2.2-2.2h-1.6"/>',
  download: '<path d="M12 4v12m-5-5 5 5 5-5M5 20h14"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1Z"/>',
  calendar:
    '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M3 10h18M8 3v4M16 3v4"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.5"/>',
  logout:
    '<path d="M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3M10 17l-5-5 5-5M5 12h11"/>',
  storage:
    '<ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 6v6c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/>',
  eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>',
  key: '<circle cx="8" cy="15" r="4"/><path d="m11 12 9-9m-3 3 3 3m-6 0 2 2"/>',
  at: '<circle cx="12" cy="12" r="4"/><path d="M16 12v1.5a2.5 2.5 0 0 0 5 0V12a9 9 0 1 0-3.5 7.1"/>',
  idcard:
    '<rect x="3" y="5" width="18" height="14" rx="3"/><circle cx="9" cy="11" r="2"/><path d="M6 16a3 3 0 0 1 6 0M14 10h4M14 14h3"/>',
  qr: '<rect x="4" y="4" width="6" height="6" rx="1.2"/><rect x="14" y="4" width="6" height="6" rx="1.2"/><rect x="4" y="14" width="6" height="6" rx="1.2"/><path d="M14 14h2v2h-2zM18 18h2v2h-2zM14 18h2M18 14h2"/>',
  scan: '<path d="M4 9V6a2 2 0 0 1 2-2h3M15 4h3a2 2 0 0 1 2 2v3M20 15v3a2 2 0 0 1-2 2h-3M9 20H6a2 2 0 0 1-2-2v-3M4 12h16"/>',
  sidebar:
    '<rect x="3" y="4" width="18" height="16" rx="4"/><path d="M9.5 4v16M5.8 8.5h1.4M5.8 11.5h1.4"/>',
  compose:
    '<path d="M12 4H7a3 3 0 0 0-3 3v10a3 3 0 0 0 3 3h10a3 3 0 0 0 3-3v-5"/><path d="m10 14 .6-3.1L18.2 3.3a1.6 1.6 0 0 1 2.3 2.3l-7.6 7.6z"/>',
  persona:
    '<circle cx="12" cy="8.5" r="3.8"/><path d="M4.8 20a7.2 7.2 0 0 1 14.4 0"/>',
  node: '<path d="M5 21V4m0 0h11l-2 4 2 4H5"/>',
  /* V6 */
  menu: '<path d="M4 8.5h16M4 15.5h9"/>',
  compass:
    '<circle cx="12" cy="12" r="8.6"/><path d="m15.2 8.8-1.9 4.5-4.5 1.9 1.9-4.5z"/>',
  book: '<rect x="4.5" y="3.5" width="15" height="17" rx="4"/><circle cx="12" cy="10" r="2.6"/><path d="M8.2 16.6a4.2 4.2 0 0 1 7.6 0"/>',
  minus: '<path d="M6 12h12"/>',
  lockk:
    '<rect x="5" y="11" width="14" height="10" rx="2.5"/><path class="shackle" d="M8 11V8a4 4 0 0 1 8 0v3"/>',
  star4:
    '<path d="M12 2.8c.8 5 2.6 7.2 9.2 9.2-6.6 2-8.4 4.2-9.2 9.2-.8-5-2.6-7.2-9.2-9.2 6.6-2 8.4-4.2 9.2-9.2Z"/>',
  heart:
    '<path d="M12 20s-7.5-4.4-7.5-10A4.3 4.3 0 0 1 12 7.4 4.3 4.3 0 0 1 19.5 10c0 5.6-7.5 10-7.5 10Z"/>',
  heartf:
    '<path d="M12 20s-7.5-4.4-7.5-10A4.3 4.3 0 0 1 12 7.4 4.3 4.3 0 0 1 19.5 10c0 5.6-7.5 10-7.5 10Z" fill="currentColor"/>',
  bookmark: '<path d="M6.5 4.5h11v16L12 16.5l-5.5 4z"/>',
  bookmarkf: '<path d="M6.5 4.5h11v16L12 16.5l-5.5 4z" fill="currentColor"/>',
  reply:
    '<path d="M20.5 11.5a8.5 8.5 0 0 1-8.5 8.5 9 9 0 0 1-3.7-.8L4 21l1.3-4.4a8.5 8.5 0 1 1 15.2-5.1Z"/>',
  org: '<path d="M4 20V8l8-4 8 4v12M9 20v-5h6v5M3 20h18"/>',
  hash: '<path d="M9 4 7 20M17 4l-2 16M4.5 9h16M3.5 15h16"/>',
  grid: '<rect x="4" y="4" width="6.5" height="6.5" rx="1.8"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="1.8"/><rect x="4" y="13.5" width="6.5" height="6.5" rx="1.8"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.8"/>',
  feather: '<path d="M5 19 15.5 8.5M7 17h6.5L19 11.5a5 5 0 0 0-7-7L7 9.5z"/>',
  unlock:
    '<rect x="5" y="11" width="14" height="10" rx="2.5"/><path d="M8 11V8a4 4 0 0 1 7.6-1.7"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  moon: '<path d="M19.5 14.5A8 8 0 0 1 9.5 4.5a8 8 0 1 0 10 10Z"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M4.5 12h-2M21.5 12h-2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/>',
  /* V8 */
  expand:
    '<path d="M14 4.5h5.5V10M10 19.5H4.5V14M19.5 4.5l-6 6M4.5 19.5l6-6"/>',
  collapse:
    '<path d="M19.5 4.5l-5.6 5.6M13.9 5.5v4.6h4.6M4.5 19.5l5.6-5.6M10.1 18.5v-4.6H5.5"/>',
  help: '<circle cx="12" cy="12" r="9"/><path d="M9.6 9.4a2.5 2.5 0 0 1 4.9.6c0 1.7-2.5 2.2-2.5 3.8"/><circle cx="12" cy="16.9" r=".9" fill="currentColor" stroke="none"/>',
  vibrate:
    '<rect x="7.5" y="3.5" width="9" height="17" rx="2.5"/><path d="M4 9v6M20 9v6M11 17.5h2"/>',
  refresh: '<path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3M19.5 4.5v4h-4"/>',
  send: '<path d="M20.5 3.5 10 14M20.5 3.5 14 20.5l-4-6.5-6.5-4z"/>',
  wallpaper:
    '<rect x="4" y="3.5" width="16" height="17" rx="3"/><path d="m4 16 4.5-4 3.5 3 3-2.5 5 4.5"/><circle cx="9" cy="8.5" r="1.5"/>',
  mute: '<path d="M4 9h4l5-4v14l-5-4H4zM17 9.5l5 5M22 9.5l-5 5"/>',
  globe:
    '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18 14 14 0 0 1 0-18"/>',
  crown: '<path d="m3 8 4 4 5-6 5 6 4-4-2 11H5z"/>',
  tophat:
    '<ellipse cx="12" cy="17.6" rx="9.2" ry="2.7"/><path d="M7.6 17V7.6c0-.9.7-1.6 1.6-1.6h5.6c.9 0 1.6.7 1.6 1.6V17M7.6 13.4h8.8"/>',
  removeuser:
    '<circle cx="10" cy="8" r="3.5"/><path d="M3 20v-1a7 7 0 0 1 11-5.7M16 17h6"/>',
} as const

export type IconName = keyof typeof ICONS

export function Ico({
  n,
  c = "",
  style,
}: {
  n: IconName
  c?: string
  style?: CSSProperties
}) {
  return (
    <svg
      className={`ico ${c}`}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      style={style}
      // biome-ignore lint/security/noDangerouslySetInnerHtml: constant icon paths
      dangerouslySetInnerHTML={{ __html: ICONS[n] ?? ICONS.more }}
    />
  )
}
