/* A small, safe Markdown subset for agent replies and research reports: paragraphs and line breaks, headings, lists,
   **bold**, `code`, plain http(s) links and, for reports, [n] citations. Text only ever becomes React elements;
   nothing from the server is parsed as HTML. */
import { Fragment, type ReactNode } from "react"

type Cite = (n: number, key: string) => ReactNode

const URL_TAIL = /[.,;:!?，。；：！？、)）\]】》"'”’]+$/
const TOKEN =
  /\*\*([^*\n]+?)\*\*|`([^`\n]+)`|\[(\d{1,2})\]|(https?:\/\/[^\s<>"'（）【】]+)/g

/** one line of text with inline marks */
export function inline(text: string, cite?: Cite, kp = "i"): ReactNode[] {
  const out: ReactNode[] = []
  let last = 0
  let k = 0
  for (const m of text.matchAll(TOKEN)) {
    const at = m.index ?? 0
    if (at > last) out.push(text.slice(last, at))
    const key = `${kp}-${k++}`
    if (m[1] != null) out.push(<b key={key}>{m[1]}</b>)
    else if (m[2] != null) out.push(<code key={key}>{m[2]}</code>)
    else if (m[3] != null)
      out.push(
        cite ? <Fragment key={key}>{cite(Number(m[3]), key)}</Fragment> : m[0],
      )
    else if (m[4] != null) {
      const tail = URL_TAIL.exec(m[4])?.[0] ?? ""
      const url = tail ? m[4].slice(0, -tail.length) : m[4]
      out.push(
        <a
          key={key}
          href={url}
          target="_blank"
          rel="noopener noreferrer nofollow"
        >
          {url}
        </a>,
      )
      if (tail) out.push(tail)
    }
    last = at + m[0].length
  }
  if (last < text.length) out.push(text.slice(last))
  return out
}

type Block =
  | { t: "p"; lines: string[] }
  | { t: "h"; text: string }
  | { t: "ul" | "ol"; items: string[] }

export function blocks(src: string): Block[] {
  const out: Block[] = []
  let cur: Block | null = null
  const close = () => {
    if (cur) out.push(cur)
    cur = null
  }
  for (const raw of src.replace(/\r/g, "").split("\n")) {
    const line = raw.trimEnd()
    if (!line.trim()) {
      close()
      continue
    }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) {
      close()
      continue
    }
    const h = /^\s{0,3}#{1,6}\s+(.+)$/.exec(line)
    if (h) {
      close()
      out.push({ t: "h", text: h[1].replace(/\s+#+\s*$/, "") })
      continue
    }
    const li = /^\s*(?:([-*+•·])|(\d{1,3})[.)、])\s+(.+)$/.exec(line)
    if (li) {
      const t = li[2] ? "ol" : "ul"
      const c = cur as Block | null
      if (c && (c.t === "ul" || c.t === "ol") && c.t === t) c.items.push(li[3])
      else {
        close()
        cur = { t, items: [li[3]] }
      }
      continue
    }
    const c = cur as Block | null
    if (c && c.t === "p") c.lines.push(line.trim())
    else if (c && (c.t === "ul" || c.t === "ol") && /^\s{2,}\S/.test(raw))
      c.items[c.items.length - 1] += ` ${line.trim()}`
    else {
      close()
      cur = { t: "p", lines: [line.trim()] }
    }
  }
  close()
  return out
}

export function Md({
  text,
  cite,
  cls = "",
}: {
  text: string
  cite?: Cite
  cls?: string
}) {
  return (
    <div className={`md ${cls}`}>
      {blocks(text).map((b, i) => {
        const k = `b${i}`
        if (b.t === "h") return <h4 key={k}>{inline(b.text, cite, k)}</h4>
        if (b.t === "p")
          return (
            <p key={k}>
              {b.lines.map((l, j) => (
                <Fragment key={`${k}-${j}`}>
                  {j ? <br /> : null}
                  {inline(l, cite, `${k}-${j}`)}
                </Fragment>
              ))}
            </p>
          )
        const L = b.t
        return (
          <L key={k}>
            {b.items.map((it, j) => (
              <li key={`${k}-${j}`}>{inline(it, cite, `${k}-${j}`)}</li>
            ))}
          </L>
        )
      })}
    </div>
  )
}
