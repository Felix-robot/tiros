/* Formatting and text helpers from the Tiros V9 prototype. */

export const DAY = 864e5
const WK = "日一二三四五六"

export const toMs = (t: string | number | Date | null | undefined): number =>
  t == null ? 0 : typeof t === "number" ? t : new Date(t).getTime()

export const startOfDay = (t: number) => {
  const d = new Date(t)
  d.setHours(0, 0, 0, 0)
  return d.getTime()
}

export const hm = (t: number) =>
  new Date(t).toLocaleTimeString("zh-CN", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  })

/** list time: today → 14:05, yesterday → 昨天, this week → 周三, this year → 3月4日, else 2025/3/4 */
export function fmtTime(input: string | number | null | undefined): string {
  const t = toMs(input)
  if (!t) return ""
  const d = startOfDay(Date.now()) - startOfDay(t)
  if (d <= 0) return hm(t)
  if (d === DAY) return "昨天"
  const x = new Date(t)
  if (d < 7 * DAY) return `周${WK[x.getDay()]}`
  return x.getFullYear() === new Date().getFullYear()
    ? `${x.getMonth() + 1}月${x.getDate()}日`
    : `${x.getFullYear()}/${x.getMonth() + 1}/${x.getDate()}`
}

/** relative age for posts: 刚刚, 5 分钟, 3 小时, 昨天, 4 天, 3月4日 */
export function fmtAgo(input: string | number | null | undefined): string {
  const t = toMs(input)
  if (!t) return ""
  const m = Math.round((Date.now() - t) / 6e4)
  if (m < 1) return "刚刚"
  if (m < 60) return `${m} 分钟`
  const h = Math.round(m / 60)
  if (h < 24 && startOfDay(t) === startOfDay(Date.now())) return `${h} 小时`
  const d = Math.round((startOfDay(Date.now()) - startOfDay(t)) / DAY)
  if (d === 1) return "昨天"
  if (d < 7) return `${d} 天`
  const x = new Date(t)
  return x.getFullYear() === new Date().getFullYear()
    ? `${x.getMonth() + 1}月${x.getDate()}日`
    : `${x.getFullYear()}年${x.getMonth() + 1}月${x.getDate()}日`
}

/** day separator in a chat or the agent feed */
export function dayLabel(input: string | number): string {
  const t = toMs(input)
  const d = (startOfDay(Date.now()) - startOfDay(t)) / DAY
  if (d === 0) return "今天"
  if (d === 1) return "昨天"
  const x = new Date(t)
  return `${x.getMonth() + 1}月${x.getDate()}日`
}

export function fmtDate(input: string | number): string {
  const t = toMs(input)
  const x = new Date(t)
  const d = startOfDay(t) - startOfDay(Date.now())
  const rel =
    d === 0 ? "今天" : d === DAY ? "明天" : d === 2 * DAY ? "后天" : ""
  return `${x.getMonth() + 1}月${x.getDate()}日 周${WK[x.getDay()]}${rel ? ` · ${rel}` : ""}`
}

export const norm = (s: unknown) =>
  String(s ?? "")
    .toLowerCase()
    .replace(/\s+/g, "")

/* contacts-style A–Z, Chinese by pinyin initial via the zh collator */
const ZH = new Intl.Collator("zh-Hans-CN-u-co-pinyin")
export const zhCompare = (a: string, b: string) => ZH.compare(a, b)
const PY_B: [string, string][] = [
  ["A", "阿"],
  ["B", "八"],
  ["C", "嚓"],
  ["D", "哒"],
  ["E", "妸"],
  ["F", "发"],
  ["G", "旮"],
  ["H", "哈"],
  ["J", "讥"],
  ["K", "咔"],
  ["L", "垃"],
  ["M", "妈"],
  ["N", "拏"],
  ["O", "噢"],
  ["P", "妑"],
  ["Q", "七"],
  ["R", "呥"],
  ["S", "仨"],
  ["T", "他"],
  ["W", "屲"],
  ["X", "夕"],
  ["Y", "丫"],
  ["Z", "帀"],
]
export const LETTERS = [..."ABCDEFGHIJKLMNOPQRSTUVWXYZ", "#"]
export function initialOf(name: string | null | undefined): string {
  const ch = String(name || "")
    .trim()
    .charAt(0)
  if (!ch) return "#"
  if (/[a-z]/i.test(ch)) return ch.toUpperCase()
  if (/[一-龥]/.test(ch)) {
    let L = "#"
    for (const [l, b] of PY_B) {
      if (ZH.compare(ch, b) >= 0) L = l
      else break
    }
    return L
  }
  return "#"
}

/** group items under A–Z (# last) and sort each group by name */
export function azGroups<T>(
  items: T[],
  name: (x: T) => string,
): [string, T[]][] {
  const groups = new Map<string, T[]>()
  for (const x of items) {
    const L = initialOf(name(x))
    const g = groups.get(L)
    if (g) g.push(x)
    else groups.set(L, [x])
  }
  return LETTERS.filter((L) => groups.has(L)).map((L) => [
    L,
    (groups.get(L) ?? []).sort((a, b) => ZH.compare(name(a), name(b))),
  ])
}

/** avatar colour from an id (V9 palette names: sage clay purple slate ochre pink) */
const COL = ["sage", "clay", "purple", "slate", "ochre", "pink"]
export function colorFor(id: string | null | undefined): string {
  const s = String(id ?? "")
  let h = 0
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0
  return COL[Math.abs(h) % COL.length]
}

export const firstChar = (s: string | null | undefined) =>
  (String(s ?? "?").trim() || "?").slice(0, 1)

export function fmtSize(bytes: number | null | undefined): string {
  const b = bytes ?? 0
  if (b < 1024) return `${b} B`
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(0)} KB`
  return `${(b / 1024 / 1024).toFixed(1)} MB`
}

export const uid = () =>
  Date.now().toString(36) + Math.random().toString(36).slice(2, 8)

/** a client message id that is also a valid Idempotency-Key */
export const clientId = () =>
  typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : uid()
