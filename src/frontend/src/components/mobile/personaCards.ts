import type { ProfileCards } from "@/client"

export const boards = [
  { id: "doing", title: "正在做什么" },
  { id: "help", title: "希望获得什么帮助" },
  { id: "offer", title: "我能提供什么帮助" },
] as const
export type Board = (typeof boards)[number]["id"]

export const offerLists = [
  { key: "projects", label: "参与过的项目" },
  { key: "competitions", label: "比赛" },
  { key: "internships", label: "实习经历" },
  { key: "works", label: "作品链接" },
] as const

export const insightGroups = [
  { category: "STYLE", title: "性格与做事风格" },
  { category: "INTEREST", title: "兴趣方向" },
] as const

export const visibilityName = { PUBLIC: "公开", CONTACTS: "仅联系人", PRIVATE: "仅自己可见" }

export function boardSummary(cards: ProfileCards | null | undefined, board: Board): string {
  if (board === "doing") {
    const doing = cards?.doing
    return [doing?.status, doing?.project, doing?.progress, doing?.role].filter(Boolean).join(" · ")
  }
  if (board === "help") {
    const help = cards?.help_wanted
    return [help?.options?.join("、"), help?.note].filter(Boolean).join(" · ")
  }
  const offer = cards?.can_offer
  return offerLists.map(({ key, label }) => offer?.[key]?.length ? `${label} ${offer[key]!.length}` : "")
    .filter(Boolean).join(" · ")
}

export function cardsEmpty(cards: ProfileCards | null | undefined): boolean {
  return boards.every((board) => !boardSummary(cards, board.id))
}

// Featured tags must stay a subset of the chosen tags (≤3), and at most 10 tags overall.
export function toggleTag(tags: string[], featured: string[], tag: string, max = 10) {
  const known = tags.some((item) => item.toLowerCase() === tag.toLowerCase())
  if (known) {
    const keep = (item: string) => item.toLowerCase() !== tag.toLowerCase()
    return { tags: tags.filter(keep), featured: featured.filter(keep) }
  }
  return tags.length >= max ? null : { tags: [...tags, tag], featured }
}

export function toggleFeatured(featured: string[], tag: string, max = 3): string[] | null {
  if (featured.includes(tag)) return featured.filter((item) => item !== tag)
  return featured.length >= max ? null : [...featured, tag]
}
