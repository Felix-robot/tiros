import type { ReactNode } from "react"

// 大模型回复里常带简单 Markdown（**加粗**、- 列表、### 标题），直接显示会露出符号。
// 这里只做最常见的几种，不引入完整 Markdown 渲染器，也不渲染任何 HTML。
function inline(text: string, key: string): ReactNode[] {
  const out: ReactNode[] = []
  const parts = text.split(/(\*\*[^*\n]+\*\*|`[^`\n]+`)/g)
  parts.forEach((part, i) => {
    if (!part) return
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4)
      out.push(<strong key={`${key}-${i}`}>{part.slice(2, -2)}</strong>)
    else if (part.startsWith("`") && part.endsWith("`") && part.length > 2)
      out.push(<code key={`${key}-${i}`}>{part.slice(1, -1)}</code>)
    else out.push(part.replace(/\*\*/g, ""))
  })
  return out
}

export function ChatText({ text }: { text: string }) {
  const blocks: ReactNode[] = []
  let list: ReactNode[] = []
  const flush = (key: string) => {
    if (list.length) blocks.push(<ul key={`ul-${key}`} className="chat-md-list">{list}</ul>)
    list = []
  }
  text.split("\n").forEach((raw, index) => {
    const line = raw.trimEnd()
    const key = String(index)
    const item = line.match(/^\s*(?:[-*•]|\d+[.)、])\s+(.*)$/)
    if (item) {
      list.push(<li key={key}>{inline(item[1], key)}</li>)
      return
    }
    flush(key)
    const heading = line.match(/^#{1,6}\s+(.*)$/)
    if (heading) blocks.push(<p key={key} className="chat-md-heading">{inline(heading[1], key)}</p>)
    else if (/^\s*(-{3,}|\*{3,})\s*$/.test(line)) return
    else if (line.trim()) blocks.push(<p key={key}>{inline(line, key)}</p>)
    else blocks.push(<span key={key} className="chat-md-gap" />)
  })
  flush("end")
  return <div className="chat-md">{blocks}</div>
}
