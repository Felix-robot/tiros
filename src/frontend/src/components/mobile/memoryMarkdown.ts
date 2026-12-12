export function memoryText(content: Record<string, unknown>): string {
  return String(
    content.text ??
      content.summary ??
      Object.values(content)
        .filter((value) => typeof value === "string")
        .join(" · ") ??
      "",
  )
}

export function parseMemoryMarkdown(source: string): string[] {
  const lines = source.split(/\r?\n/u)
    .map((line) => /^\s*[-*]\s+(.+)$/u.exec(line)?.[1]?.trim())
    .filter((line): line is string => Boolean(line))
  if (!lines.length || lines.length > 50 || lines.some((line) => line.length > 500)) {
    throw new Error("请提供 1–50 条项目符号记忆，每条不超过 500 字。")
  }
  return [...new Set(lines)]
}

export function formatMemoryMarkdown(contents: Record<string, unknown>[]): string {
  return ["# 已确认的记忆", "", ...contents.map((content) =>
    `- ${memoryText(content).replace(/\s+/gu, " ")}`)].join("\n")
}
