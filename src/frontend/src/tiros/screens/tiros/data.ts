/* Data for the Personal Agent screens: query keys (all start with "tiros", so the shell's refresh-on-return reaches
   them), the queries, the current conversation, the preference write, and how memory content reads as text. */
import {
  infiniteQueryOptions,
  type QueryClient,
  useInfiniteQuery,
  useQuery,
} from "@tanstack/react-query"
import { useSyncExternalStore } from "react"
import {
  type AgentMessagePublic,
  type AgentPreferencePublic,
  type AgentPreferenceUpdate,
  AgentService,
  type AgentSessionPublic,
  MarketplaceService,
  PersonaService,
} from "@/client"
import { ifMatch } from "../../api/base"
import { errorText } from "../../core/kit"

export const ak = {
  sessions: ["tiros", "agent", "sessions"] as const,
  messages: (sid: string) => ["tiros", "agent", "messages", sid] as const,
  pref: ["tiros", "agent", "pref"] as const,
  memories: ["tiros", "agent", "memories"] as const,
  proposals: ["tiros", "agent", "proposals"] as const,
  quota: ["tiros", "agent", "quota"] as const,
  requests: ["tiros", "agent", "requests"] as const,
  request: (id: string) => ["tiros", "agent", "requests", id] as const,
  conns: ["tiros", "agent", "conns"] as const,
  matchRun: (id: string) => ["tiros", "agent", "match-run", id] as const,
  matchResults: (id: string) =>
    ["tiros", "agent", "match-results", id] as const,
  matchFor: (requestId: string, runId: string) =>
    ["tiros", "agent", "match-for", requestId, runId] as const,
}

/** readable text for agent API errors: version conflicts and the run-pending guard get their own words */
export function agentErrorText(e: unknown): string {
  const r = (
    e as { response?: { status?: number; data?: { detail?: unknown } } } | null
  )?.response
  const code = (r?.data?.detail as { code?: string } | undefined)?.code
  if (r?.status === 412 || code === "VERSION_CONFLICT")
    return "内容已在别处更新，已刷新，请再试一次。"
  if (code === "SESSION_RUN_PENDING")
    return "这段对话还有任务没完成，完成后再删除。"
  if (code === "RUN_NOT_RETRYABLE") return "这次任务已经结束，不能再重试。"
  if (code === "QUEUE_UNAVAILABLE") return "服务暂时忙不过来，请稍后再试。"
  return errorText(e)
}

/* ---------------- conversations ---------------- */
export const sessionsQuery = {
  queryKey: ak.sessions,
  queryFn: async () =>
    (
      await AgentService.listAgentSessions({
        query: { limit: 100 },
        throwOnError: true,
      })
    ).data,
  staleTime: 60_000,
}
export function useSessions() {
  return useQuery(sessionsQuery)
}

/* the conversation on screen: an id the user picked, "" for a new one not started yet, null for the latest */
const SKEY = "tiros-agent-session"
let chosen: string | null = (() => {
  try {
    return localStorage.getItem(SKEY)
  } catch {
    return null
  }
})()
const sidSubs = new Set<() => void>()

/** pick a conversation; null starts a new one (made on its first message) */
export function chooseSession(id: string | null) {
  chosen = id ?? ""
  try {
    if (id) localStorage.setItem(SKEY, id)
    else localStorage.removeItem(SKEY)
  } catch {
    /* kept for this visit */
  }
  for (const f of sidSubs) f()
}

export function useCurrentSession() {
  const q = useSessions()
  const c = useSyncExternalStore(
    (f) => {
      sidSubs.add(f)
      return () => {
        sidSubs.delete(f)
      }
    },
    () => chosen,
  )
  const list = q.data
  let session: AgentSessionPublic | null = null
  if (c !== "" && list)
    session = (c ? list.find((s) => s.id === c) : undefined) ?? list[0] ?? null
  return { session, sid: session?.id ?? null, isNew: c === "", q }
}

const PAGE = 100
export const messagesQuery = (sid: string | null) =>
  infiniteQueryOptions({
    queryKey: ak.messages(sid ?? ""),
    initialPageParam: null as number | null,
    queryFn: async ({ pageParam }) =>
      (
        await AgentService.listAgentMessages({
          path: { session_id: String(sid) },
          query: pageParam
            ? { limit: PAGE, before_seq: pageParam }
            : { limit: PAGE },
          throwOnError: true,
        })
      ).data,
    getNextPageParam: (last: AgentMessagePublic[]) =>
      last.length >= PAGE ? (last[0]?.seq ?? null) : null,
    staleTime: 5_000,
  })
export function useMessages(sid: string | null) {
  return useInfiniteQuery({ ...messagesQuery(sid), enabled: !!sid })
}

/** the conversation the home screen will open (useCurrentSession's choice), as far as known without the network */
export function likelySession(qc: QueryClient): string | null {
  if (chosen === "") return null
  const list = qc.getQueryData(ak.sessions) as AgentSessionPublic[] | undefined
  return (
    (chosen && (!list || list.some((s) => s.id === chosen)) ? chosen : null) ??
    list?.[0]?.id ??
    null
  )
}

/* ---------------- preference (人设 and the two switches) ---------------- */
export const preferenceQuery = {
  queryKey: ak.pref,
  queryFn: async () =>
    (await AgentService.getMyAgentPreference({ throwOnError: true })).data,
  staleTime: 30_000,
}
export function usePreference() {
  return useQuery(preferenceQuery)
}

export const STYLE_MAX = 600

/** writes the whole preference with If-Match; on any failure the cached copy is refetched and the error rethrown */
export async function savePreference(
  qc: QueryClient,
  patch: Partial<
    Pick<
      AgentPreferenceUpdate,
      | "communication_style"
      | "use_memory"
      | "use_public_tags"
      | "agent_name"
      | "agent_look"
    >
  >,
): Promise<AgentPreferencePublic> {
  const cur =
    qc.getQueryData<AgentPreferencePublic>(ak.pref) ??
    (await AgentService.getMyAgentPreference({ throwOnError: true })).data
  /* the server applies only the fields sent, so a name or look change leaves the rest as it is */
  const body: AgentPreferenceUpdate = { ...patch }
  const style = body.communication_style
  if (style && style.length > STYLE_MAX)
    throw new Error(`人设最多 ${STYLE_MAX} 字，现在是 ${style.length} 字`)
  try {
    const res = (
      await AgentService.updateMyAgentPreference({
        body,
        headers: ifMatch(cur.version),
        throwOnError: true,
      })
    ).data
    qc.setQueryData(ak.pref, res)
    return res
  } catch (e) {
    void qc.invalidateQueries({ queryKey: ak.pref })
    throw e
  }
}

/* ---------------- memory ---------------- */
export function useMemories() {
  return useQuery({
    queryKey: ak.memories,
    queryFn: async () =>
      (await AgentService.listMemories({ throwOnError: true })).data,
    staleTime: 60_000,
  })
}

/** proposals in one state (PENDING = 待确认), newest first */
export function useProposals(
  status: "PENDING" | "APPROVED" | "REJECTED" = "PENDING",
) {
  return useQuery({
    queryKey: [...ak.proposals, status],
    queryFn: async () =>
      (
        await AgentService.listMemoryProposals({
          query: { status_filter: status },
          throwOnError: true,
        })
      ).data,
    staleTime: 60_000,
  })
}

type Content = Record<string, unknown> | null | undefined
const CARD_LABEL: Record<string, string> = {
  doing: "在做",
  help_wanted: "需要帮助",
  can_offer: "能提供",
}
const str = (v: unknown): string => {
  if (typeof v === "string") return v.trim()
  if (Array.isArray(v)) return v.map(str).filter(Boolean).join("、")
  if (v && typeof v === "object") {
    const o = v as Record<string, unknown>
    if (typeof o.text === "string") return str(o.text)
    const parts: string[] = []
    for (const k of [
      "summary",
      "note",
      "project",
      "role",
      "status",
      "progress",
      "options",
      "projects",
      "competitions",
      "internships",
      "works",
    ]) {
      if (k in o) {
        const s = str(o[k])
        if (s) parts.push(s)
      }
    }
    if (parts.length) return parts.join(" · ")
  }
  return ""
}

/** what a memory or a proposal says, one line per fact (tags are left to memTags) */
export function memLines(c: Content): string[] {
  if (!c) return []
  if (str(c.text)) return [str(c.text)]
  if (str(c.summary)) return [str(c.summary)]
  const out: string[] = []
  if (str(c.headline)) out.push(str(c.headline))
  if (str(c.bio)) out.push(str(c.bio))
  if (str(c.skills)) out.push(`技能：${str(c.skills)}`)
  if (str(c.location)) out.push(`所在地：${str(c.location)}`)
  if (c.cards && typeof c.cards === "object")
    for (const [k, v] of Object.entries(c.cards as Record<string, unknown>)) {
      const s = str(v)
      if (s) out.push(`${CARD_LABEL[k] ?? k}：${s}`)
    }
  if (!out.length)
    for (const [k, v] of Object.entries(c)) {
      if (k === "tags") continue
      const s = str(v)
      if (s) out.push(s)
    }
  return out
}

export const memText = (c: Content) => memLines(c).join("；")
export const memTags = (c: Content): string[] =>
  Array.isArray(c?.tags)
    ? (c.tags as unknown[]).filter(
        (t): t is string => typeof t === "string" && !!t.trim(),
      )
    : []

/* ---------------- find people ---------------- */
export const REQ_STATUS: Record<string, string> = {
  DRAFT: "草稿",
  OPEN: "正在找",
  PAUSED: "已暂停",
  FULFILLED: "已完成",
  CANCELLED: "已取消",
  EXPIRED: "已过期",
}

export function useRequests() {
  return useQuery({
    queryKey: ak.requests,
    queryFn: async () =>
      (
        await MarketplaceService.listRequests({
          query: { limit: 100 },
          throwOnError: true,
        })
      ).data,
    staleTime: 15_000,
  })
}

export function useRequest(id: string | null | undefined) {
  return useQuery({
    queryKey: ak.request(id ?? ""),
    enabled: !!id,
    queryFn: async () =>
      (
        await MarketplaceService.getRequest({
          path: { request_id: String(id) },
          throwOnError: true,
        })
      ).data,
    staleTime: 15_000,
  })
}

/** invitations this user sent, to show 等待回复 / 私信 on candidates */
export function useConnections() {
  return useQuery({
    queryKey: ak.conns,
    queryFn: async () =>
      (
        await MarketplaceService.listConnections({
          query: { role: "requester", limit: 100 },
          throwOnError: true,
        })
      ).data,
    staleTime: 15_000,
  })
}

/* a request matched again after an edit: the card that showed the first run now follows the newest one */
const RKEY = "tiros-agent-rerun"
function reruns(): Record<string, string> {
  try {
    return JSON.parse(localStorage.getItem(RKEY) ?? "{}") as Record<
      string,
      string
    >
  } catch {
    return {}
  }
}
export const latestRun = (runId: string) => reruns()[runId] ?? runId
export function setLatestRun(firstRunId: string, runId: string) {
  try {
    localStorage.setItem(
      RKEY,
      JSON.stringify({ ...reruns(), [firstRunId]: runId }),
    )
  } catch {
    /* kept for this visit by the caller's state */
  }
}

/* ---------------- web research quota ---------------- */
export const quotaQuery = {
  queryKey: ak.quota,
  queryFn: async () =>
    (await PersonaService.getWebResearchQuota({ throwOnError: true })).data,
  staleTime: 60_000,
}
export function useQuota() {
  return useQuery(quotaQuery)
}
