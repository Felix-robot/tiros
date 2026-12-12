/* People: shared data for profiles, follows, the profile editors and the settings pages that touch them.
   12-12 (CTO): 联系人 = 互相关注. The app no longer sends 联系人申请; useContactPeople still merges old contacts,
   accepted connections and mutual follows (it knows each one's conversation for 私信). */
import { type QueryClient, useQuery } from "@tanstack/react-query"
import {
  CommunitiesService,
  type ContactPublic,
  ContactsService,
  FollowsService,
  type FollowUser,
  MarketplaceService,
  MessagingService,
  PersonaService,
  type ProfileCards,
  PublicProfilesService,
  type PublicProfileUpsert,
  type PublicProfileView,
} from "@/client"
import { postShareUrl } from "@/components/mobile/postLink"
import { profileShareUrl } from "@/components/mobile/profileLink"
import { authFetch, ifMatch } from "../../api/base"
import { qk, useFollowSummary } from "../../api/me"
import { errorText } from "../../core/kit"
import { confirmDialog } from "../../core/layers"

export const pk = {
  contacts: ["tiros", "people", "contacts"] as const,
  relations: ["tiros", "people", "contact-relations"] as const,
  groups: ["tiros", "people", "groups"] as const,
  profile: (handle: string) => ["tiros", "people", "profile", handle] as const,
  page: (userId: string) => ["tiros", "people", "page", userId] as const,
  resolve: (userId: string) => ["tiros", "people", "resolve", userId] as const,
  posts: (handle: string) => ["tiros", "people", "posts", handle] as const,
  replies: (handle: string) => ["tiros", "people", "replies", handle] as const,
  post: (id: string) => ["tiros", "people", "post", id] as const,
  channels: ["tiros", "people", "channels"] as const,
  blocks: ["tiros", "people", "blocks"] as const,
  tags: ["tiros", "people", "my-tags"] as const,
  cards: ["tiros", "people", "my-cards"] as const,
  insights: ["tiros", "people", "my-insights"] as const,
  library: ["tiros", "people", "tag-library"] as const,
  follows: (userId: string, which: string) =>
    ["tiros", "people", "follows", userId, which] as const,
  privacy: ["tiros", "people", "privacy"] as const,
  notif: ["tiros", "people", "notif-prefs"] as const,
}

/* ---------------- user id → handle (the API keys public pages by handle, relations by user id) ---------------- */
const handles = new Map<string, string>()
export function rememberHandle(userId?: string | null, handle?: string | null) {
  if (userId && handle) handles.set(userId, handle)
}
export const knownHandle = (userId: string) => handles.get(userId) ?? null

/** the link a QR code or a share carries (`/?profile=<handle>`); the app router opens it as {n:"person", id: handle} */
export function profileLink(handle: string) {
  try {
    return profileShareUrl(location.origin, handle)
  } catch {
    return `${location.origin}/?profile=${encodeURIComponent(handle)}`
  }
}
export function postLink(id: string) {
  try {
    return postShareUrl(location.origin, id)
  } catch {
    return `${location.origin}/?post=${encodeURIComponent(id)}`
  }
}

/* ---------------- readable errors: the API's `detail` is often English, so map codes and fields ---------------- */
const CHANGED = "内容在别处改过了，已重新加载，请再试一次。"
const CODE_TEXT: Record<string, string> = {
  HANDLE_TAKEN: "这个 Tiros 号已经有人用了，换一个试试。",
  VERSION_CONFLICT: CHANGED,
  PUBLIC_PROFILE_VERSION_MISMATCH: CHANGED,
  PRIVACY_VERSION_MISMATCH: CHANGED,
  IF_MATCH_REQUIRED: CHANGED,
  FOLLOWS_PRIVATE: "对方没有公开关注列表。",
  REPLY_HISTORY_PRIVATE: "回复记录没有公开。",
  CANNOT_FOLLOW_SELF: "不能关注自己。",
  CONTACT_TARGET_NOT_FOUND: "找不到这个人，对方可能没有公开主页。",
  CONTACT_REQUEST_EXISTS: "你们之间已经有一条联系人申请了。",
  CONTACT_NOT_FOUND: "这条联系人申请已经处理过了。",
  CONTACT_VERSION_MISMATCH: "这条联系人申请已经变了，请刷新后再试。",
  FEATURE_NOT_AVAILABLE: "这个功能暂未开放。",
  PUBLIC_PROFILE_NOT_FOUND: "主页不存在，或对方没有公开主页。",
  USER_NOT_FOUND: "这个用户不存在或已注销。",
  INSIGHT_NOT_FOUND: "这条描述已经不存在了。",
  TAG_INVALID: "标签不符合要求：最多 10 个，每个最多 20 个字。",
  TAG_EMPTY: "标签不能为空。",
  MEDIA_TOO_LARGE: "图片太大了，请换一张小一点的。",
  MEDIA_INVALID_IMAGE: "这张图片读不出来，请换一张。",
  MEDIA_INVALID_FILE: "这张图片读不出来，请换一张。",
  MEDIA_TYPE_MISMATCH: "请选择 PNG、JPEG 或 WebP 图片。",
  MEDIA_QUOTA_EXCEEDED: "上传的图片太多了，请稍后再试。",
  MEDIA_SCANNER_UNAVAILABLE: "图片检查服务暂时不可用，请稍后再试。",
  MEDIA_MALWARE_DETECTED: "这个文件没有通过安全检查。",
}
const DETAIL_TEXT: Record<string, string> = {
  "Incorrect password": "当前密码不对。",
  "New password cannot be the same as the current one":
    "新密码不能和当前密码一样。",
  "User with this email already exists": "这个邮箱已经被其他账号使用。",
  "Super users are not allowed to delete themselves":
    "管理员账号不能在这里注销。",
}
const FIELD_TEXT: [RegExp, string][] = [
  [
    /^handle$/,
    "Tiros 号需要 3–32 位，以小写字母开头，只能用小写字母、数字、_ 和 -",
  ],
  [/^display_name$/, "名字需要 1–80 个字"],
  [/^bio$/, "简介最多 1000 个字"],
  [/^institution$/, "学校 / 机构最多 120 个字"],
  [/^doing\.summary$/, "「在做什么」描述最多 300 个字"],
  [/^doing\.project$/, "当前项目最多 30 个字"],
  [/^doing\.role$/, "我的角色最多 30 个字"],
  [/^help_wanted\.note$/, "「希望获得什么帮助」描述最多 300 个字"],
  [/^can_offer\.summary$/, "「我能提供什么帮助」描述最多 300 个字"],
  [/^can_offer\.\w+\.\d+\.url$/, "链接需以 http:// 或 https:// 开头"],
  [/^can_offer\.\w+\.\d+/, "每条最多 200 个字"],
  [/^can_offer\.\w+$/, "每组最多 5 条"],
  [/^tags/, "最多 10 个标签，每个最多 20 个字"],
  [/^featured/, "代表标签最多 3 个，而且要在已选的标签里"],
  [/^text$/, "每条最多 20 个字"],
  [/password/, "密码需要 8–128 位"],
  [/^email$/, "邮箱格式不对"],
]
const hasZh = (s: string) => /[一-鿿]/.test(s)

export function errText(e: unknown): string {
  const any = e as {
    message?: string
    response?: {
      status?: number
      data?: {
        code?: string
        detail?: unknown
        errors?: { field?: string; message?: string }[]
      }
    }
  } | null
  const status = any?.response?.status
  const d = any?.response?.data
  if (e instanceof Error && !any?.response && hasZh(e.message)) return e.message
  if (d?.code && CODE_TEXT[d.code]) return CODE_TEXT[d.code]
  if (Array.isArray(d?.errors) && d.errors.length) {
    const out: string[] = []
    for (const er of d.errors) {
      const msg = String(er.message ?? "").replace(/^Value error,\s*/, "")
      if (hasZh(msg)) out.push(msg)
      else {
        const hit = FIELD_TEXT.find(([re]) => re.test(er.field ?? ""))
        if (hit) out.push(hit[1])
      }
    }
    return out.length
      ? [...new Set(out)].join("；")
      : "填写的内容格式不对，请检查后再试。"
  }
  const detail = typeof d?.detail === "string" ? d.detail : ""
  if (DETAIL_TEXT[detail]) return DETAIL_TEXT[detail]
  if (detail && hasZh(detail)) return detail
  if (status === 412 || status === 428) return CHANGED
  if (status === 409) return "和已有的内容冲突，请刷新后再试。"
  if (status === 400 || status === 422) return "没有成功，请检查填写的内容。"
  return errorText({
    message: any?.message,
    response: status ? { status } : undefined,
  })
}

export const statusOf = (e: unknown) =>
  (e as { response?: { status?: number } } | null)?.response?.status

/* ---------------- consent before personal information becomes visible to others ---------------- */
const CONSENT_KEY = "tiros-consent-publish"
const CONSENT_MSG = {
  page: "公开后，登录 Tiros 的人都能打开你的主页，看到你的名字、头像、简介、学校 / 机构、代表标签和公开的帖子。随时可以在 设置 › 隐私 里改回「仅自己」。",
  insight:
    "确认后，这条由 AI 生成的描述会按你选的范围显示在你的主页上：所有人可见，或只有你的联系人可见。随时可以改回仅自己可见，或者删除。",
  cards:
    "公开后，能打开你主页的人都能看到你填写的三板块。随时可以在三板块页关掉「公开三板块」。",
}
export const hasPublishConsent = () => {
  try {
    return !!localStorage.getItem(CONSENT_KEY)
  } catch {
    return false
  }
}
/** asks once per device; resolves true when the user agreed (now or before) */
export async function ensurePublishConsent(
  kind: keyof typeof CONSENT_MSG,
): Promise<boolean> {
  if (hasPublishConsent()) return true
  const ok = await confirmDialog({
    title: "公开你的个人信息？",
    msg: CONSENT_MSG[kind],
    ok: "同意并公开",
    cancel: "暂不公开",
  })
  if (ok) {
    try {
      localStorage.setItem(CONSENT_KEY, new Date().toISOString().slice(0, 10))
    } catch {
      /* private mode: ask again next time */
    }
  }
  return ok
}

/* ---------------- lists ---------------- */
export interface PersonLite {
  id: string
  name: string
  handle: string | null
  avatarId: string | null
  /** matched and both accepted */
  contact: boolean
  mutual: boolean
  conversationId: string | null
  /** the contact relation id, when the contact came from GET /contacts */
  contactId: string | null
  /** 一句话介绍 from their page, when they have one */
  headline: string | null
}

async function allFollows(
  userId: string,
  which: "following" | "followers",
): Promise<FollowUser[]> {
  const out: FollowUser[] = []
  let cursor: string | null | undefined
  for (let i = 0; i < 20; i++) {
    const opts = {
      path: { user_id: userId },
      query: { limit: 50, cursor },
      throwOnError: true as const,
    }
    const page = (
      which === "following"
        ? await FollowsService.listFollowing(opts)
        : await FollowsService.listFollowers(opts)
    ).data
    out.push(...page.items)
    cursor = page.next_cursor
    if (!cursor) break
  }
  return out
}

/** name (and handle, when the page is searchable) for a user id that came without them */
/** someone's person page (name and 一句话介绍); null when hidden or gone */
async function personPage(userId: string) {
  try {
    return (
      await PersonaService.getPersonPage({
        path: { user_id: userId },
        throwOnError: true,
      })
    ).data
  } catch {
    return null
  }
}

/* 一句话介绍 lives on the public page (GET /users/{id}/page does not return it yet) */
async function headlineOf(userId: string, handle: string | null) {
  if (handle)
    try {
      return (
        (
          await PublicProfilesService.profilesGetPublicProfile({
            path: { handle },
            throwOnError: true,
          })
        ).data.headline || null
      )
    } catch {
      /* not public */
    }
  return (await personPage(userId))?.headline || null
}

async function identify(userId: string): Promise<{
  name: string
  handle: string | null
  avatarId: string | null
  headline: string | null
}> {
  const page = await personPage(userId)
  const name = page?.display_name || page?.full_name || ""
  const headline = page?.headline || null
  const known = knownHandle(userId)
  if (known) return { name, handle: known, avatarId: null, headline }
  if (name) {
    try {
      const hits = (
        await PublicProfilesService.profilesSearchPeople({
          query: { q: name, limit: 20 },
          throwOnError: true,
        })
      ).data
      const hit = hits.find((h) => h.user_id === userId)
      if (hit) {
        rememberHandle(userId, hit.handle)
        return {
          name: hit.display_name || name,
          handle: hit.handle,
          avatarId: hit.avatar_media_id,
          headline: hit.headline || headline,
        }
      }
    } catch {
      /* search is best effort */
    }
  }
  return { name, handle: null, avatarId: null, headline }
}

export function useBlocks() {
  return useQuery({
    queryKey: pk.blocks,
    queryFn: async () => {
      const list = (await MarketplaceService.listBlocks({ throwOnError: true }))
        .data
      for (const b of list) rememberHandle(b.user_id, b.handle)
      return list
    },
    staleTime: 5 * 60_000,
  })
}

/** the peer's avatar on a GET /contacts row (same visibility rule as their profile page); null when hidden or unset */
export const avatarOf = (c: ContactPublic) =>
  (c as { avatar_media_id?: string | null }).avatar_media_id ?? null

export function useContactPeople(meId: string) {
  return useQuery({
    queryKey: pk.contacts,
    enabled: !!meId,
    staleTime: 30_000,
    queryFn: async (): Promise<PersonLite[]> => {
      const [contacts, conns, following, convs, blocks] = await Promise.all([
        ContactsService.getContacts({ throwOnError: true }).then((r) => r.data),
        MarketplaceService.listConnections({
          query: { status: "ACCEPTED", limit: 100 },
          throwOnError: true,
        }).then((r) => r.data),
        allFollows(meId, "following"),
        MessagingService.getConversations({ throwOnError: true })
          .then((r) => r.data)
          .catch(() => []),
        MarketplaceService.listBlocks({ throwOnError: true })
          .then((r) => r.data)
          .catch(() => []),
      ])
      const blocked = new Set(blocks.map((b) => b.user_id))
      const byId = new Map<string, PersonLite>()
      const unnamed: string[] = []
      for (const c of contacts) {
        if (c.status !== "ACCEPTED" || blocked.has(c.peer_id)) continue
        rememberHandle(c.peer_id, c.peer_handle)
        byId.set(c.peer_id, {
          id: c.peer_id,
          name: c.peer_name,
          handle: c.peer_handle || null,
          avatarId: avatarOf(c),
          contact: true,
          mutual: false,
          conversationId: c.conversation_id,
          contactId: c.id,
          headline: null,
        })
      }
      for (const f of following) {
        if (!f.follows_me || blocked.has(f.user_id)) continue
        rememberHandle(f.user_id, f.handle)
        const p = byId.get(f.user_id)
        if (p) {
          p.mutual = true
          p.avatarId = f.avatar_media_id ?? p.avatarId
          p.handle = p.handle || f.handle || null
          continue
        }
        byId.set(f.user_id, {
          id: f.user_id,
          name: f.display_name ?? "",
          handle: f.handle ?? null,
          avatarId: f.avatar_media_id ?? null,
          contact: false,
          mutual: true,
          conversationId: null,
          contactId: null,
          headline: null,
        })
        if (!f.display_name) unnamed.push(f.user_id)
      }
      for (const c of conns) {
        const peer = c.requester_id === meId ? c.recipient_id : c.requester_id
        if (blocked.has(peer)) continue
        const conv = convs.find((v) => v.connection_id === c.id)
        const p = byId.get(peer)
        if (p) {
          p.contact = true
          p.conversationId = p.conversationId ?? conv?.id ?? null
          continue
        }
        byId.set(peer, {
          id: peer,
          name: "",
          handle: null,
          avatarId: null,
          contact: true,
          mutual: false,
          conversationId: conv?.id ?? null,
          contactId: null,
          headline: null,
        })
        unnamed.push(peer)
      }
      await Promise.all(
        [...byId.values()].map(async (p) => {
          if (unnamed.includes(p.id)) {
            const who = await identify(p.id)
            p.name = p.name || who.name || "Tiros 用户"
            p.handle = p.handle || who.handle
            p.avatarId = p.avatarId || who.avatarId
            p.headline = who.headline || (await headlineOf(p.id, p.handle))
            return
          }
          p.headline = await headlineOf(p.id, p.handle)
        }),
      )
      return [...byId.values()]
    },
  })
}

export function useGroupsCount() {
  return useQuery({
    queryKey: pk.groups,
    queryFn: async () =>
      (await CommunitiesService.getCommunities({ throwOnError: true })).data,
    staleTime: 60_000,
  })
}

/** a handle for a profile opened by user id ({n:"person", p:{userId}}); null when the page is not searchable */
export function useHandleFor(userId: string | null) {
  return useQuery({
    queryKey: pk.resolve(userId ?? ""),
    enabled: !!userId,
    staleTime: 5 * 60_000,
    queryFn: async () => {
      const id = String(userId)
      return knownHandle(id) ?? (await identify(id)).handle
    },
  })
}

/* ---------------- my persona ---------------- */
export function useMyTags() {
  return useQuery({
    queryKey: pk.tags,
    queryFn: async () =>
      (await PersonaService.getMyTags({ throwOnError: true })).data,
  })
}
export function useMyCards() {
  return useQuery({
    queryKey: pk.cards,
    queryFn: async () =>
      (await PersonaService.getMyCards({ throwOnError: true })).data,
  })
}
export function useMyInsights() {
  return useQuery({
    queryKey: pk.insights,
    queryFn: async () =>
      (await PersonaService.getMyInsights({ throwOnError: true })).data,
  })
}
export function useTagLibrary() {
  return useQuery({
    queryKey: pk.library,
    queryFn: async () =>
      (await PersonaService.getTagLibrary({ throwOnError: true })).data,
    staleTime: 60 * 60_000,
  })
}

/** tags, cards and the marketplace profile share one version on the server: refresh all after any write */
export function refreshPersona(qc: QueryClient, meId?: string) {
  void qc.invalidateQueries({ queryKey: pk.tags })
  void qc.invalidateQueries({ queryKey: pk.cards })
  void qc.invalidateQueries({ queryKey: pk.insights })
  if (meId) void qc.invalidateQueries({ queryKey: pk.page(meId) })
}

/** after a follow, block or unblock: counts, lists and the contacts page */
export function refreshRelations(qc: QueryClient, ...userIds: string[]) {
  for (const id of userIds)
    if (id) void qc.invalidateQueries({ queryKey: qk.followSummary(id) })
  void qc.invalidateQueries({ queryKey: ["tiros", "people", "follows"] })
  void qc.invalidateQueries({ queryKey: pk.contacts })
  void qc.invalidateQueries({ queryKey: pk.relations })
  /* the messages screens keep their own copy of GET /contacts (names of 私信 peers) */
  void qc.invalidateQueries({ queryKey: ["tiros", "msgs", "contacts"] })
}

/* ---------------- 联系人申请 ---------------- */
/** every pending and accepted contact relation (GET /contacts), both directions */
export function useContactRelations(enabled = true) {
  return useQuery({
    queryKey: pk.relations,
    enabled,
    staleTime: 0,
    refetchInterval: 30_000,
    queryFn: async () => {
      const list = (await ContactsService.getContacts({ throwOnError: true }))
        .data
      for (const c of list) rememberHandle(c.peer_id, c.peer_handle)
      return list
    },
  })
}
/** where I stand with someone found in a search: 互相关注 / 已关注 / 关注了你, or null (12-12: 联系人 = 互相关注) */
export function useRelationLabel(
  meId: string,
  userId: string | null | undefined,
) {
  const sum = useFollowSummary(userId && userId !== meId ? userId : null)
  if (!userId || userId === meId || !sum.data) return null
  if (sum.data.mutual) return "互相关注"
  if (sum.data.i_follow) return "已关注"
  if (sum.data.follows_me) return "关注了你"
  return null
}
/** requests waiting for my answer */
export const incomingRequests = (
  list: ContactPublic[] | undefined,
  meId: string,
) =>
  (list ?? []).filter((c) => c.status === "PENDING" && c.recipient_id === meId)

/* contact requests are optimistic: the relation list (which drives 已申请 / 通过申请 / the requests page) changes
   at once and is put back if the server says no; callers show the error */
function patchRelations(
  qc: QueryClient,
  f: (l: ContactPublic[]) => ContactPublic[],
) {
  const before = qc.getQueryData<ContactPublic[]>(pk.relations)
  void qc.cancelQueries({ queryKey: pk.relations })
  if (before) qc.setQueryData(pk.relations, f(before))
  return () => {
    if (before) qc.setQueryData(pk.relations, before)
  }
}
export async function requestContact(
  qc: QueryClient,
  handle: string,
  peer?: { id: string; name: string; meId: string },
) {
  const undo = peer
    ? patchRelations(qc, (l) => [
        ...l.filter((x) => x.peer_id !== peer.id),
        {
          id: `tmp:${peer.id}`,
          peer_id: peer.id,
          peer_handle: handle,
          peer_name: peer.name,
          status: "PENDING",
          requester_id: peer.meId,
          recipient_id: peer.id,
          conversation_id: null,
          version: 0,
          updated_at: new Date().toISOString(),
        },
      ])
    : () => {}
  try {
    const v = (
      await ContactsService.postContactRequest({
        body: { handle },
        throwOnError: true,
      })
    ).data
    refreshRelations(qc)
    return v
  } catch (e) {
    undo()
    throw e
  }
}
export async function decideContact(
  qc: QueryClient,
  c: ContactPublic,
  accept: boolean,
) {
  const opts = {
    path: { contact_id: c.id },
    headers: ifMatch(c.version),
    throwOnError: true,
  } as const
  const undo = patchRelations(qc, (l) =>
    l.map((x) =>
      x.id === c.id ? { ...x, status: accept ? "ACCEPTED" : "DECLINED" } : x,
    ),
  )
  try {
    const v = accept
      ? (await ContactsService.postAcceptContact(opts)).data
      : (await ContactsService.postDeclineContact(opts)).data
    refreshRelations(qc, c.peer_id)
    void qc.invalidateQueries({ queryKey: qk.dmList })
    return v
  } catch (e) {
    undo()
    throw e
  }
}

/* ---------------- my public page: every write sends the whole record with If-Match ---------------- */
export async function putPublicProfile(
  cur: PublicProfileView,
  patch: Partial<PublicProfileUpsert>,
) {
  const body: PublicProfileUpsert = {
    handle: cur.handle,
    display_name: cur.display_name,
    headline: cur.headline ?? "",
    bio: cur.bio,
    institution: cur.institution,
    visibility: cur.visibility === "PRIVATE" ? "PRIVATE" : "PUBLIC",
    search_visible: cur.search_visible,
    recommend_visible: cur.recommend_visible,
    reply_history_visible: cur.reply_history_visible,
    ...patch,
  }
  return (
    await PublicProfilesService.profilesPutMyPublicProfile({
      body,
      headers: ifMatch(cur.version),
      throwOnError: true,
    })
  ).data
}

/* ---------------- labels ---------------- */
export const VIS_NAME: Record<string, string> = {
  PUBLIC: "公开",
  CONTACTS: "仅联系人",
  PRIVATE: "仅自己可见",
}
export const INSIGHT_GROUPS: ["STYLE" | "INTEREST", string][] = [
  ["STYLE", "性格与做事风格"],
  ["INTEREST", "兴趣方向"],
]
export type BoardId = "doing" | "help" | "offer"
export const BOARDS: [BoardId, string][] = [
  ["doing", "在做什么"],
  ["help", "希望获得什么帮助"],
  ["offer", "我能提供什么帮助"],
]
export type OfferKey = "projects" | "competitions" | "internships" | "works"
export const OFFER_LISTS: [OfferKey, string, string][] = [
  ["projects", "项目", "参与过的项目"],
  ["competitions", "比赛", "比赛"],
  ["internships", "实习", "实习经历"],
  ["works", "作品", "作品链接"],
]
/** one line per board, prioritizing the natural-language description over rigid tags */
export function boardSummary(
  c: ProfileCards | null | undefined,
  b: BoardId,
): string {
  if (b === "doing")
    return (
      c?.doing?.summary ||
      [c?.doing?.project, c?.doing?.role, c?.doing?.status, c?.doing?.progress]
        .filter(Boolean)
        .join(" · ")
    )
  if (b === "help")
    return (
      c?.help_wanted?.note || (c?.help_wanted?.options ?? []).join("、")
    )
  return (
    c?.can_offer?.summary ||
    OFFER_LISTS.map(([k, short]) => {
      const n = c?.can_offer?.[k]?.length ?? 0
      return n ? `${short} ${n}` : ""
    })
      .filter(Boolean)
      .join(" · ")
  )
}
export const cardsEmpty = (c: ProfileCards | null | undefined) =>
  BOARDS.every(([b]) => !boardSummary(c, b))

export const fmtN = (n: number) =>
  n >= 10000 ? `${(n / 10000).toFixed(n >= 100000 ? 0 : 1)}万` : String(n)

/* ---------------- 互相关注 → 直接私信 ---------------- */
/** POST /contacts/mutual/{id}: when we follow each other the server makes us contacts and returns the
    conversation once either side follows the other; no follow gets 403 (FOLLOW_REQUIRED) */
export async function openMutualDm(
  qc: QueryClient,
  userId: string,
): Promise<ContactPublic> {
  const res = await authFetch(`/contacts/mutual/${userId}`, { method: "POST" })
  const data = await res.json().catch(() => null)
  if (!res.ok) throw { response: { status: res.status, data } }
  refreshRelations(qc, userId)
  /* the chat finds its peer's name through the conversation list, which has the new conversation only now */
  void qc.invalidateQueries({ queryKey: qk.dmList })
  return data as ContactPublic
}
