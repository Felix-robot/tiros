/* 社团版 / 赛事版的群工具（后端 api/routes/org.py）：群公告、@所有人、主办方群发、组队卡片、组队统计。
   没开通时后端回 402 PLAN_REQUIRED，detail 是中文说明。 */
import { useQuery } from "@tanstack/react-query"
import { authFetch } from "./base"

export interface OrgState {
  features: string[]
  is_admin: boolean
  announcement: { text: string; updated_at: string; version: number } | null
  can_at_all: boolean
  /** null = 不限 */
  at_all_left: number | null
  broadcasts_left: number | null
  /** 这个群开的社群频道（社团版 / 赛事版，一个群一个） */
  channel?: { id: string; name: string } | null
}
export interface TeamCard {
  id: string
  user_id: string
  name: string
  avatar_media_id: string | null
  skills: string
  looking_for: string
  roles: string[]
  team_size: number
  have_count: number
  note: string
  status: "OPEN" | "FULL"
  mine: boolean
  applied: boolean
  applicant_count: number
  applicants: {
    user_id: string
    name: string
    avatar_media_id: string | null
  }[]
  updated_at: string
}
export interface TeamCardIn {
  skills: string
  looking_for: string
  roles: string[]
  team_size: number
  have_count: number
  note: string
}
export interface TeamStats {
  total: number
  teamed: number
  seeking: number
  silent: number
  card_count: number
  open_cards: number
  rows: { user_id: string; name: string; state: string }[]
}

export const ok = {
  state: (cid: string) => ["tiros", "org", "state", cid] as const,
  cards: (cid: string) => ["tiros", "org", "cards", cid] as const,
  stats: (cid: string) => ["tiros", "org", "stats", cid] as const,
}

export async function orgCall<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await authFetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  })
  const data = res.status === 204 ? null : await res.json().catch(() => null)
  if (!res.ok) throw { response: { status: res.status, data } }
  return data as T
}

export const useOrg = (cid: string | undefined) =>
  useQuery({
    queryKey: ok.state(cid ?? ""),
    queryFn: () => orgCall<OrgState>(`/communities/${cid}/org`),
    enabled: !!cid,
    staleTime: 30_000,
  })
export const useTeamCards = (cid: string) =>
  useQuery({
    queryKey: ok.cards(cid),
    queryFn: () => orgCall<TeamCard[]>(`/communities/${cid}/team-cards`),
  })
export const useTeamStats = (cid: string) =>
  useQuery({
    queryKey: ok.stats(cid),
    queryFn: () => orgCall<TeamStats>(`/communities/${cid}/team-stats`),
  })

export const putAnnouncement = (cid: string, text: string) =>
  orgCall<OrgState["announcement"]>(`/communities/${cid}/announcement`, {
    method: "PUT",
    body: JSON.stringify({ text }),
  })
export const sendBroadcast = (
  cid: string,
  b: { title: string; text: string; remind: boolean },
) =>
  orgCall<{ message_id: string; left: number }>(
    `/communities/${cid}/broadcasts`,
    { method: "POST", body: JSON.stringify(b) },
  )
export const saveCard = (cid: string, c: TeamCardIn) =>
  orgCall<TeamCard>(`/communities/${cid}/team-cards/me`, {
    method: "PUT",
    body: JSON.stringify(c),
  })
export const cardAction = (id: string, a: "full" | "reopen") =>
  orgCall<TeamCard>(`/team-cards/${id}:${a}`, { method: "POST" })
export const deleteCard = (id: string) =>
  orgCall<null>(`/team-cards/${id}`, { method: "DELETE" })
export const applyCard = (id: string, note: string) =>
  orgCall<{
    card: TeamCard
    via: "dm" | "follow" | "recorded"
    conversation_id: string | null
  }>(`/team-cards/${id}:apply`, {
    method: "POST",
    body: JSON.stringify({ note }),
  })

export async function exportTeamStats(cid: string) {
  const res = await authFetch(`/communities/${cid}/team-stats.csv`)
  if (!res.ok) {
    const data = await res.json().catch(() => null)
    throw { response: { status: res.status, data } }
  }
  const url = URL.createObjectURL(await res.blob())
  const a = document.createElement("a")
  a.href = url
  a.download = "组队统计.csv"
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 5000)
}
