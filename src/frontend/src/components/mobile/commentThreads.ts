export function orderCommentThreads<T extends { id: string; parent_id: string | null }>(items: T[]): T[] {
  const ids = new Set(items.map((item) => item.id))
  const replies = new Map<string, T[]>()
  const roots: T[] = []
  for (const item of items) {
    if (item.parent_id && ids.has(item.parent_id)) {
      const children = replies.get(item.parent_id) ?? []
      children.push(item)
      replies.set(item.parent_id, children)
    } else roots.push(item)
  }
  return roots.flatMap((item) => [item, ...(replies.get(item.id) ?? [])])
}
