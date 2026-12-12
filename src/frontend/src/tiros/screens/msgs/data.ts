/* Messages group: data access, device-only chat state, link helpers and readable errors.
   Groups and direct chats carry their unread count, pin, mute and hide on the server; matching chats carry
   their unread count. Matching-chat pin / mute / hide, "mark unread" and clear stay on this device. */
import {
  type QueryClient,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { useSyncExternalStore } from "react"
import {
  CommunitiesService,
  type CommunityDirectoryItem,
  type CommunityMemberSettingPublic,
  type CommunityMemberSettingUpdate,
  type CommunityPublic,
  type ConnectionChatSummary,
  type ConnectionPublic,
  ContactsService,
  type DirectConversationPublic,
  type DirectConversationSettingPublic,
  type DirectConversationSettingUpdate,
  MarketplaceService,
  MessagingService,
  type RoomPublic,
} from "@/client"
import { qk, useMe } from "../../api/me"
import { errorText } from "../../core/kit"
import { toast } from "../../core/layers"
import type { Nav } from "../../core/nav"
import { clientId } from "../../core/util"

/* ---------------- query keys (all start with "tiros") ---------------- */
export const K = {
  groups: ["tiros", "msgs", "groups"] as const,
  group: (id: string) => ["tiros", "msgs", "group", id] as const,
  room: (cid: string) => ["tiros", "msgs", "room", cid] as const,
  last: (roomId: string, n: number, seq = 0) =>
    ["tiros", "msgs", "last", roomId, n, seq] as const,
  lastAll: ["tiros", "msgs", "last"] as const,
  roomMsgs: (roomId: string) => ["tiros", "msgs", "room-msgs", roomId] as const,
  tirosHit: (messageId: string) =>
    ["tiros", "msgs", "tiros-hit", messageId] as const,
  dms: qk.dmList,
  dmLast: (id: string, seq: number) =>
    ["tiros", "msgs", "dm-last", id, seq] as const,
  dmMsgs: (id: string) => ["tiros", "msgs", "dm-msgs", id] as const,
  contacts: ["tiros", "msgs", "contacts"] as const,
  connChats: ["tiros", "msgs", "conn-chats"] as const,
  connChat: (id: string) => ["tiros", "msgs", "conn-chat", id] as const,
  connections: ["tiros", "msgs", "connections"] as const,
  invites: ["tiros", "msgs", "invites"] as const,
  dir: (cid: string) => ["tiros", "msgs", "dir", cid] as const,
  setting: (cid: string) => ["tiros", "msgs", "setting", cid] as const,
  invite: (cid: string) => ["tiros", "msgs", "invite", cid] as const,
  inviteHistory: (cid: string) =>
    ["tiros", "msgs", "invite-history", cid] as const,
  dmSetting: (id: string) => ["tiros", "msgs", "dm-setting", id] as const,
  reports: ["tiros", "msgs", "reports"] as const,
}

/* ---------------- time: the API sends UTC; a value without a zone is read as UTC, never local ---------------- */
export function ms(t: string | null | undefined): number {
  if (!t) return 0
  const v = Date.parse(/(?:z|[+-]\d\d:?\d\d)$/i.test(t) ? t : `${t}Z`)
  return Number.isFinite(v) ? v : 0
}

/** 12月17日 */
export const monthDay = (t: number) => {
  const x = new Date(t)
  return `${x.getMonth() + 1}月${x.getDate()}日`
}

/* ---------------- readable errors ---------------- */
const CJK = /[㐀-鿿]/
const CODES: Record<string, string> = {
  GROUP_TIROS_DISABLED: "管理员关闭了 @Tiro 找人",
  CHAT_NOT_OPEN: "在对方回复之前，你只能向对方发送一条消息。",
  CHAT_UNAVAILABLE: "暂时无法给对方发消息",
  MEMBER_MUTED: "你在这个群里被禁言了",
  ROOM_NOT_FOUND: "这个群聊不存在，或你已不在群里",
  COMMUNITY_NOT_FOUND: "这个群聊不存在，或你已不在群里",
  COMMUNITY_OWNER_CANNOT_LEAVE: "群主不能退出群聊，可以解散",
  COMMUNITY_VERSION_MISMATCH: "群资料刚被修改过，请再试一次",
  COMMUNITY_SETTING_VERSION_MISMATCH: "设置刚被修改过，请再试一次",
  COMMUNITY_NAME_INVALID: "请填写名称",
  MEMBERSHIP_NOT_FOUND: "这位成员已不在群里，或你没有权限",
  MESSAGE_NOT_FOUND: "消息不存在或已被撤回",
  MESSAGE_RECALL_EXPIRED: "发出超过 2 分钟的消息不能撤回",
  CONVERSATION_NOT_FOUND: "这个对话不存在",
  CONNECTION_NOT_FOUND: "这个对话不存在",
  IDEMPOTENCY_CONFLICT: "这条消息已经发过了",
  MEDIA_NOT_FOUND: "文件上传没有完成，请重试",
  INVITE_UNAVAILABLE: "邀请码不可用",
  INVITE_NOT_FOUND: "邀请码不可用",
  GROUP_TIROS_NOT_FOUND: "这条消息没有 Tiro 结果",
}
const STATUS: Record<number, string> = {
  400: "内容不符合要求，请检查后再试。",
  401: "登录已过期，请重新登录。",
  403: "没有权限做这件事。",
  404: "内容不存在或已被删除。",
  409: "没有完成，请刷新后再试。",
  412: "内容刚被修改过，请刷新后再试。",
  413: "文件太大了。",
  422: "填写的内容格式不对，请检查后再试。",
  429: "操作太频繁了，请稍后再试。",
}
export const httpStatus = (e: unknown) =>
  (e as { response?: { status?: number } } | null)?.response?.status ?? 0

/** the server's own Chinese message when it has one (rate limits, invite codes …), else one written for the code or status */
export function msgErr(e: unknown): string {
  const r = (
    e as {
      response?: {
        status?: number
        data?: { detail?: unknown; code?: unknown }
      }
    } | null
  )?.response
  const detail = r?.data?.detail
  if (typeof detail === "string" && CJK.test(detail)) return errorText(e)
  const code = typeof r?.data?.code === "string" ? r.data.code : ""
  if (code && CODES[code]) return CODES[code]
  if (!r && e instanceof Error && CJK.test(e.message)) return e.message
  const st = r?.status ?? 0
  if (st >= 500) return "服务器出了点问题，请稍后再试。"
  if (STATUS[st]) return STATUS[st]
  return errorText(e)
}

/* ---------------- links ---------------- */
const CODE_RE = /^[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{6}$/
export const CODE_CHARS = /[^ABCDEFGHJKLMNPQRSTUVWXYZ23456789]/g
export const isCode = (s: string) => CODE_RE.test(s)
/** a 6-character code, or a link that carries one (/join/CODE or ?join=CODE) */
export function codeFrom(text: string): string | null {
  const t = text.trim()
  if (CODE_RE.test(t.toUpperCase())) return t.toUpperCase()
  return joinCodeOfLink(t)
}
export function joinCodeOfLink(t: string): string | null {
  const m =
    /\/join\/([A-Za-z0-9]{6})(?:[/?#\s]|$)/.exec(t) ??
    /[?&]join=([A-Za-z0-9]{6})(?:[&#\s]|$)/.exec(t)
  const c = m?.[1].toUpperCase() ?? ""
  return CODE_RE.test(c) ? c : null
}
export function handleOfLink(t: string): string | null {
  const m =
    /\/u\/([A-Za-z][A-Za-z0-9_-]{2,31})(?:[/?#\s]|$)/.exec(t) ??
    /[?&]profile=([A-Za-z][A-Za-z0-9_-]{2,31})(?:[&#\s]|$)/.exec(t)
  return m ? m[1].toLowerCase() : null
}
export function postOfLink(t: string): string | null {
  const m = /[?&]post=([0-9a-fA-F-]{36})(?:[&#\s]|$)/.exec(t)
  return m ? m[1].toLowerCase() : null
}
export const postLink = (id: string) => `${window.location.origin}/?post=${id}`
export const profileLink = (handle: string) =>
  `${window.location.origin}/?profile=${handle}`

/* shared things travel as a message: readable text for any client, plus content_json where the chat keeps it */
export interface ShareInfo {
  kind: "post" | "profile" | "group"
  id: string
  title: string
  sub?: string
  link: string
  note?: string
  /** the shared thing is AI-generated: implicit label ai_generated in the card json */
  ai?: boolean
}
/** one line, trimmed, at most `max` characters: post bodies carry line breaks */
export function cleanTitle(t: string, max = 40): string {
  const v = t.replace(/\s+/g, " ").trim()
  return v.length <= max ? v : `${v.slice(0, max - 1).trimEnd()}…`
}
/** an address (with or without the scheme), an id path or a query: never shown as text */
export const looksLikeLink = (t: string) =>
  /:\/\/|^[\w.-]+(:\d+)?\/|[?&](post|profile|join)=|[0-9a-f]{8}-[0-9a-f]{4}-/i.test(
    t,
  )
export const SHARE_LABEL = {
  post: "帖子",
  group: "群聊",
  profile: "个人主页",
} as const
/** how a share reads in one line (lists, quotes, notifications): 「[帖子] 标题」 */
export const sharePreview = (s: ShareInfo) =>
  `[${SHARE_LABEL[s.kind]}] ${s.title}`
export const shareText = (s: ShareInfo) =>
  `[分享] ${cleanTitle(s.title)}\n${s.link}${s.note ? `\n${s.note}` : ""}`
export const shareJson = (s: ShareInfo): Record<string, unknown> => ({
  type: "share",
  kind: s.kind,
  id: s.id,
  title: cleanTitle(s.title),
  sub: cleanTitle(s.sub ?? "", 80),
  link: s.link,
  note: s.note ?? "",
  ...(s.ai ? { ai_generated: true } : {}),
})
function kindOfLink(
  link: string,
): { kind: ShareInfo["kind"]; id: string } | null {
  const post = postOfLink(link)
  if (post) return { kind: "post", id: post }
  const code = joinCodeOfLink(link)
  if (code) return { kind: "group", id: code }
  const handle = handleOfLink(link)
  if (handle) return { kind: "profile", id: handle }
  return null
}
export function parseShare(
  content: string,
  json?: Record<string, unknown> | null,
): ShareInfo | null {
  if (
    json &&
    json.type === "share" &&
    typeof json.link === "string" &&
    typeof json.title === "string"
  ) {
    const k =
      json.kind === "post" || json.kind === "profile" || json.kind === "group"
        ? json.kind
        : null
    if (k)
      return {
        kind: k,
        id: String(json.id ?? ""),
        title: cleanTitle(json.title) || "分享",
        /* older post cards carried the bare address as the second line */
        sub:
          typeof json.sub === "string" && json.sub && !looksLikeLink(json.sub)
            ? cleanTitle(json.sub, 80)
            : undefined,
        link: json.link,
        note:
          typeof json.note === "string" && json.note ? json.note : undefined,
      }
  }
  /* text form 「[分享] 标题\n链接\n附言」; older titles could run over several lines */
  const t = content.trim()
  if (!t.startsWith("[分享]")) return null
  const lines = t.slice(4).split("\n")
  const at = lines.findIndex((l) => /^https?:\/\/\S+$/.test(l.trim()))
  if (at < 0) return null
  const link = lines[at].trim()
  const k = kindOfLink(link)
  const title = cleanTitle(lines.slice(0, at).join(" "))
  if (!k || !title) return null
  return {
    kind: k.kind,
    id: k.id,
    title,
    link,
    note:
      lines
        .slice(at + 1)
        .join("\n")
        .trim() || undefined,
  }
}
/** where a Tiros link leads inside the app */
export function routeOfLink(link: string): { n: string; id: string } | null {
  const k = kindOfLink(link)
  if (!k) return null
  return k.kind === "post"
    ? { n: "post", id: k.id }
    : k.kind === "group"
      ? { n: "joincode", id: k.id }
      : { n: "person", id: k.id }
}

/** one id per browser, sent with invite-code lookups so the server can throttle guessing per device */
export function deviceId(): string {
  const key = "tiros.deviceId"
  let v = localStorage.getItem(key)
  if (!v) {
    v = clientId()
    localStorage.setItem(key, v)
  }
  return v
}

/* ---------------- device-only chat state ---------------- */
export interface LocalChat {
  pinned?: boolean
  muted?: boolean
  /** 不显示: hidden until something newer than this arrives */
  hiddenAt?: number
  /** 标为未读 */
  unread?: boolean
  /** 清空聊天记录: messages up to this seq (groups, direct chats) or time (matching chats) stay hidden here */
  clearedSeq?: number
  clearedAt?: number
  /** messages deleted on this device */
  gone?: string[]
  bg?: string
  bgImg?: string
  /** 群公告条点了 ×：这一版公告（version）不再显示 */
  hiddenAnn?: number
}
type Store = Record<string, Record<string, LocalChat>>
const LKEY = "tiros.msgs.local"
const EMPTY: LocalChat = {}
let store: Store = readStore()
let storeVer = 0
const storeSubs = new Set<() => void>()
function readStore(): Store {
  try {
    const v = JSON.parse(localStorage.getItem(LKEY) ?? "{}")
    return v && typeof v === "object" ? (v as Store) : {}
  } catch {
    return {}
  }
}
export function localOf(uid: string, key: string): LocalChat {
  return store[uid]?.[key] ?? EMPTY
}
export function setLocal(
  uid: string,
  key: string,
  patch: Partial<LocalChat> | ((c: LocalChat) => Partial<LocalChat>),
) {
  if (!uid) return
  const cur = localOf(uid, key)
  const next = { ...cur, ...(typeof patch === "function" ? patch(cur) : patch) }
  store = { ...store, [uid]: { ...(store[uid] ?? {}), [key]: next } }
  storeVer++
  try {
    localStorage.setItem(LKEY, JSON.stringify(store))
  } catch {
    /* storage full: the change still holds for this visit */
  }
  for (const f of storeSubs) f()
}
const subscribeStore = (f: () => void) => {
  storeSubs.add(f)
  return () => {
    storeSubs.delete(f)
  }
}
/** re-renders when any device-only chat state changes; returns a reader for the signed-in account */
export function useLocal() {
  const me = useMe()
  useSyncExternalStore(subscribeStore, () => storeVer)
  return {
    uid: me.id,
    get: (key: string) => localOf(me.id, key),
    set: (key: string, patch: Partial<LocalChat>) =>
      setLocal(me.id, key, patch),
  }
}
export const chatKey = (kind: "group" | "dm" | "conn", id: string) =>
  `${kind === "group" ? "g" : kind === "dm" ? "d" : "c"}:${id}`

/* ---------------- groups ---------------- */
export const groupsQuery = {
  queryKey: K.groups,
  queryFn: async () => (await CommunitiesService.getCommunities()).data,
  staleTime: 15_000,
}
export function useGroups() {
  return useQuery({
    ...groupsQuery,
    /* the inbox signal for groups (unread counts, last_message_seq); TanStack pauses it while the page is hidden */
    refetchInterval: 30_000,
  })
}
/** dissolved (archived) groups are still listed by the API; the app treats them as gone */
export const liveGroups = (l: CommunityPublic[] | undefined) =>
  (l ?? []).filter((g) => g.status !== "ARCHIVED")
export const isAdmin = (g: CommunityPublic | undefined) =>
  g?.my_role === "OWNER" || g?.my_role === "MODERATOR"
export const roleName = (r: string | undefined) =>
  r === "OWNER" ? "群主" : r === "MODERATOR" ? "管理员" : ""

export function useGroup(cid: string | undefined) {
  const qc = useQueryClient()
  return useQuery({
    queryKey: K.group(cid ?? ""),
    enabled: !!cid,
    queryFn: async () =>
      (
        await CommunitiesService.getCommunity({
          path: { community_id: String(cid) },
        })
      ).data,
    initialData: () =>
      qc.getQueryData<CommunityPublic[]>(K.groups)?.find((g) => g.id === cid),
    initialDataUpdatedAt: () => qc.getQueryState(K.groups)?.dataUpdatedAt,
    staleTime: 10_000,
  })
}

export function patchGroupCache(
  qc: QueryClient,
  cid: string,
  patch: Partial<CommunityPublic>,
) {
  qc.setQueryData<CommunityPublic[]>(K.groups, (l) =>
    l?.map((g) => (g.id === cid ? { ...g, ...patch } : g)),
  )
  qc.setQueryData<CommunityPublic>(K.group(cid), (g) =>
    g ? { ...g, ...patch } : g,
  )
}

export function useMySetting(cid: string | undefined) {
  return useQuery({
    queryKey: K.setting(cid ?? ""),
    enabled: !!cid,
    queryFn: async () =>
      (
        await CommunitiesService.getMyCommunitySetting({
          path: { community_id: String(cid) },
        })
      ).data,
    staleTime: 30_000,
  })
}

/** PATCH /settings/me with the version it needs; one retry when someone (another device) changed it meanwhile */
export async function patchMySetting(
  qc: QueryClient,
  cid: string,
  patch: CommunityMemberSettingUpdate,
) {
  const get = async () =>
    (
      await CommunitiesService.getMyCommunitySetting({
        path: { community_id: cid },
      })
    ).data
  const send = async (v: number) =>
    (
      await CommunitiesService.patchMyCommunitySetting({
        path: { community_id: cid },
        headers: { "if-match": `"${v}"` },
        body: patch,
      })
    ).data
  /* the list and the group page change at once; put back if the server says no */
  const before = {
    list: qc.getQueryData<CommunityPublic[]>(K.groups),
    one: qc.getQueryData<CommunityPublic>(K.group(cid)),
  }
  patchGroupCache(qc, cid, {
    ...("alias" in patch ? { my_alias: patch.alias ?? undefined } : {}),
    ...(patch.pinned != null ? { my_pinned: patch.pinned } : {}),
    ...(patch.mute_mode != null ? { my_mute_mode: patch.mute_mode } : {}),
    ...(patch.hidden != null ? { my_hidden: patch.hidden } : {}),
  })
  let res: CommunityMemberSettingPublic
  try {
    let cur =
      qc.getQueryData<CommunityMemberSettingPublic>(K.setting(cid)) ??
      (await get())
    try {
      res = await send(cur.version)
    } catch (e) {
      if (httpStatus(e) !== 412) throw e
      cur = await get()
      res = await send(cur.version)
    }
  } catch (e) {
    qc.setQueryData(K.groups, before.list)
    qc.setQueryData(K.group(cid), before.one)
    throw e
  }
  qc.setQueryData(K.setting(cid), res)
  patchGroupCache(qc, cid, {
    my_alias: res.alias,
    my_pinned: res.pinned,
    my_mute_mode: res.mute_mode,
    my_hidden: res.hidden,
  })
  return res
}

/** a direct chat's pin / mute / hide (PATCH /conversations/{id}/settings/me; version 0 before the first save) */
export async function patchDmSetting(
  qc: QueryClient,
  id: string,
  patch: DirectConversationSettingUpdate,
) {
  const get = async () =>
    (
      await MessagingService.getMyConversationSetting({
        path: { conversation_id: id },
      })
    ).data
  const send = async (v: number) =>
    (
      await MessagingService.patchMyConversationSetting({
        path: { conversation_id: id },
        headers: { "if-match": `"${v}"` },
        body: patch,
      })
    ).data
  /* the chat list changes at once; put back if the server says no */
  const before = qc.getQueryData<DirectConversationPublic[]>(K.dms)
  qc.setQueryData<DirectConversationPublic[]>(K.dms, (l) =>
    l?.map((c) =>
      c.id === id
        ? {
            ...c,
            ...(patch.pinned != null ? { my_pinned: patch.pinned } : {}),
            ...(patch.mute_mode != null
              ? { my_mute_mode: patch.mute_mode }
              : {}),
            ...(patch.hidden != null ? { my_hidden: patch.hidden } : {}),
          }
        : c,
    ),
  )
  let res: DirectConversationSettingPublic
  try {
    let cur =
      qc.getQueryData<DirectConversationSettingPublic>(K.dmSetting(id)) ??
      (await get())
    try {
      res = await send(cur.version)
    } catch (e) {
      if (httpStatus(e) !== 412) throw e
      cur = await get()
      res = await send(cur.version)
    }
  } catch (e) {
    qc.setQueryData(K.dms, before)
    throw e
  }
  qc.setQueryData(K.dmSetting(id), res)
  qc.setQueryData<DirectConversationPublic[]>(K.dms, (l) =>
    l?.map((c) =>
      c.id === id
        ? {
            ...c,
            my_pinned: res.pinned,
            my_mute_mode: res.mute_mode,
            my_hidden: res.hidden,
          }
        : c,
    ),
  )
  return res
}

/** mark a matching chat read up to a message (the opening message's id is the connection id) */
export async function markConnRead(
  qc: QueryClient,
  connId: string,
  lastId?: string,
) {
  let id = lastId
  if (!id) {
    const chat = await qc.fetchQuery({ ...connChatQuery(connId), staleTime: 0 })
    id = chat.messages[chat.messages.length - 1]?.id ?? connId
  }
  qc.setQueryData<ConnectionChatSummary[]>(K.connChats, (l) =>
    l?.map((c) => (c.id === connId ? { ...c, unread_count: 0 } : c)),
  )
  try {
    await MarketplaceService.postConnectionReadCursor({
      path: { connection_id: connId },
      body: { last_read_message_id: id },
    })
  } finally {
    void qc.invalidateQueries({ queryKey: K.connChats })
  }
}

/* a community is its group chat: the oldest active general room */
export async function fetchRoom(cid: string): Promise<RoomPublic | null> {
  const rooms = (
    await MessagingService.getRooms({ path: { community_id: cid } })
  ).data
  const live = rooms
    .filter((r) => r.status === "ACTIVE")
    .sort((a, b) => ms(a.created_at) - ms(b.created_at))
  return live.find((r) => r.room_type === "GENERAL") ?? live[0] ?? null
}
export const roomQuery = (cid: string) => ({
  queryKey: K.room(cid),
  queryFn: () => fetchRoom(cid),
  staleTime: Number.POSITIVE_INFINITY,
})

/** open a group's chat from anywhere (the room id is looked up once and kept) */
export async function openGroupChat(
  nav: Nav,
  qc: QueryClient,
  cid: string,
  o: { replace?: boolean } = {},
) {
  try {
    const room = await qc.fetchQuery(roomQuery(cid))
    if (!room) {
      toast("这个群聊暂时打不开")
      return
    }
    const r = { n: "chat", id: room.id, p: { kind: "group", communityId: cid } }
    if (o.replace) nav.replace(r)
    else await nav.push(r)
  } catch (e) {
    toast(msgErr(e))
  }
}

/* members (names, handles, avatars, roles); every page up to a few hundred */
export const dirQuery = (cid: string) => ({
  queryKey: K.dir(cid),
  staleTime: 60_000,
  queryFn: async (): Promise<CommunityDirectoryItem[]> => {
    const all: CommunityDirectoryItem[] = []
    let cursor: string | null | undefined
    for (let i = 0; i < 10; i++) {
      const page = (
        await CommunitiesService.getCommunityDirectory({
          path: { community_id: cid },
          query: { limit: 100, cursor },
        })
      ).data
      all.push(...page.items)
      cursor = page.next_cursor
      if (!cursor) break
    }
    return all
  },
})
export function useDirectory(cid: string | undefined) {
  return useQuery({ ...dirQuery(cid ?? ""), enabled: !!cid })
}

/* ---------------- direct chats and matching chats ---------------- */
export const dmsQuery = {
  queryKey: K.dms,
  queryFn: async () => (await MessagingService.getConversations()).data,
  staleTime: 15_000,
}
export function useDms() {
  return useQuery({ ...dmsQuery, refetchInterval: 30_000 })
}
export function useContacts() {
  return useQuery({
    queryKey: K.contacts,
    queryFn: async () => (await ContactsService.getContacts()).data,
    /* a contact accepted on the other side brings a new 私信 whose name comes from here (useChatList refetches then) */
    staleTime: 60_000,
  })
}
export function useConnChats() {
  return useQuery({
    queryKey: K.connChats,
    queryFn: async () => (await MarketplaceService.listConnectionChats()).data,
    refetchInterval: 60_000,
    staleTime: 30_000,
  })
}
/** every connection I am part of (to know who is on the other side of a matching chat) */
export function useConnections() {
  return useQuery({
    queryKey: K.connections,
    queryFn: async () =>
      (await MarketplaceService.listConnections({ query: { limit: 100 } }))
        .data,
    staleTime: 5 * 60_000,
  })
}
/** 协作邀请: pending connections where I am the one asked */
export function useInvites() {
  return useQuery({
    queryKey: K.invites,
    queryFn: async () =>
      (
        await MarketplaceService.listConnections({
          query: { role: "recipient", status: "PENDING", limit: 50 },
        })
      ).data,
    refetchInterval: 120_000,
    staleTime: 60_000,
  })
}
export const peerOf = (c: ConnectionPublic | undefined, me: string) =>
  c ? (c.requester_id === me ? c.recipient_id : c.requester_id) : ""

/* one matching chat: its messages (the opening message first when there is no older page) */
export const connChatQuery = (id: string) => ({
  queryKey: K.connChat(id),
  staleTime: 3_000,
  queryFn: async () =>
    (
      await MarketplaceService.listConnectionMessages({
        path: { connection_id: id },
        query: { limit: 50 },
      })
    ).data,
})

/* the newest message of a direct chat (for the list) */
export const dmLastQuery = (id: string, seq: number) => ({
  queryKey: K.dmLast(id, seq),
  /* keyed by the conversation's next seq: a new message changes the key, nothing to poll */
  staleTime: 10 * 60_000,
  queryFn: async () =>
    (
      await MessagingService.getDirectMessages({
        path: { conversation_id: id },
        query: { limit: 1 },
      })
    ).data,
})

/* the newest messages of a group (the list shows the last one and looks for @ in the unread ones) */
export const lastQuery = (roomId: string, n: number, seq = 0) => ({
  queryKey: K.last(roomId, n, seq),
  /* keyed by the group's last_message_seq from /communities: refetched only when a message arrives */
  staleTime: 10 * 60_000,
  queryFn: async () =>
    (
      await MessagingService.getMessages({
        path: { room_id: roomId },
        query: { limit: n },
      })
    ).data,
})
