export type ReportPart = string | { cite: number }
export type ReportBlock = { kind: "heading" | "item" | "text"; parts: ReportPart[] }

// Text with [n] markers pointing at the numbered source list. The server has
// already removed links, images, HTML and numbers that point at no source.
export function citeParts(text: string): ReportPart[] {
  const plain = text.replace(/\*\*(.+?)\*\*/g, "$1")
  const parts: ReportPart[] = []
  let last = 0
  for (const match of plain.matchAll(/\[(\d{1,2})\]/g)) {
    if (match.index > last) parts.push(plain.slice(last, match.index))
    parts.push({ cite: Number(match[1]) })
    last = match.index + match[0].length
  }
  if (last < plain.length) parts.push(plain.slice(last))
  return parts
}

export function reportBlocks(report: string): ReportBlock[] {
  return report.split(/\r?\n/).map((line) => line.trim()).filter(Boolean).map((line): ReportBlock => {
    const heading = /^#{1,6}\s+(.+)$/.exec(line)?.[1]
    if (heading) return { kind: "heading", parts: citeParts(heading) }
    const item = /^(?:[-*•]|\d+[.、)])\s+(.+)$/.exec(line)?.[1]
    if (item) return { kind: "item", parts: citeParts(item) }
    return { kind: "text", parts: citeParts(line) }
  })
}

export function sourceDate(source: { published_at: string | null; fetched_at: string }): string {
  return source.published_at
    ? `发布于 ${source.published_at.slice(0, 10)}`
    : `抓取于 ${source.fetched_at.slice(0, 10)}`
}

export const researchSteps = [
  { stage: "UNDERSTANDING", title: "理解需求", hint: "梳理问题，拆出要查的主题" },
  { stage: "SEARCHING", title: "检索公开资料", hint: "搜索公开网页并读取正文" },
  { stage: "ORGANIZING", title: "整理来源", hint: "汇总关键信息，标注来源" },
] as const

export type ResearchProgress = { stage: string; text: string }

// Latest agent.research.progress frame from an /agent/runs/{id}/events SSE chunk.
export function researchProgressFrom(stream: string): ResearchProgress | null {
  let latest: ResearchProgress | null = null
  for (const frame of stream.split(/\r?\n\r?\n/)) {
    if (!/^event: agent\.research\.progress$/m.test(frame)) continue
    const data = /^data: (.+)$/m.exec(frame)?.[1]
    if (!data) continue
    try {
      const payload = JSON.parse(data) as { stage?: unknown; text?: unknown }
      if (typeof payload.stage === "string")
        latest = { stage: payload.stage, text: typeof payload.text === "string" ? payload.text : "" }
    } catch { /* Ignore a partial frame; the next chunk repeats the cursor. */ }
  }
  return latest
}

// 重试 sends the kept question again; make sure it still asks for a search.
export function retryPrompt(question: string): string {
  const value = question.trim()
  return /帮我查|查一下|搜一下|检索/.test(value) ? value : `帮我查一下：${value}`
}
