/* 发现 data: post lists (feed, channel, topic, saved), one post, its comments, channels, author profiles;
   cache patches shared by every list, and the device-local bits (channel order, last channel, recent searches,
   the post draft), kept per signed-in user. */
import {
  type InfiniteData,
  type QueryClient,
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import {
  type ChannelPublic,
  type CommentPublic,
  ContentService,
  type PostPublic,
  PublicProfilesService,
} from "@/client"
import { authFetch, ifMatch, token } from "../../api/base"
import type { IconName } from "../../core/icons"
import { errorText } from "../../core/kit"
import { toast } from "../../core/layers"
import type { Nav } from "../../core/nav"

export const LIMIT = 20
/** one fetched page: the posts still shown (deletes and unsaves take them out), and whether the server
    filled it, so the list goes on after it */
export type Page = { items: PostPublic[]; full: boolean }
export type Pages = InfiniteData<Page, string | null>
export type ListKind = "ch" | "topic" | "saved"

export const K = {
  lists: ["tiros", "feed", "list"] as const,
  list: (kind: ListKind, arg = "") =>
    ["tiros", "feed", "list", kind, arg] as const,
  post: (id: string) => ["tiros", "feed", "post", id] as const,
  comments: (id: string) => ["tiros", "feed", "comments", id] as const,
  channels: ["tiros", "feed", "channels"] as const,
  profile: (handle: string) => ["tiros", "feed", "profile", handle] as const,
  search: (cat: string, q: string) =>
    ["tiros", "feed", "search", cat, q] as const,
  people: ["tiros", "feed", "people"] as const,
}

/** compose rises from the bottom; from a channel it starts in that channel */
export const openCompose = (nav: Nav, channelId?: string | null) =>
  void nav.push({ n: "compose", id: channelId || undefined }, { up: true })

/** 发现 keeps a scroll position per channel ("" is 综合) */
export const feedPos: Record<string, number> = {}

/* ---------------- small text helpers ---------------- */
/** counts on actions: 0 → '', 12345 → 1.2万 */
export const cnt = (n: number) =>
  n
    ? n >= 10000
      ? `${(n / 10000).toFixed(n >= 100000 ? 0 : 1).replace(/\.0$/, "")}万`
      : String(n)
    : ""
export const isLong = (t: string) => t.length > 150 || t.split("\n").length > 5
/** the post's absolute link (same format as components/mobile/postLink.ts) */
export function postLink(id: string): string {
  const url = new URL("/", window.location.origin)
  url.searchParams.set("post", id.toLowerCase())
  return url.toString()
}

/** the author marked the post as containing AI-generated content (「含 AI 生成内容」) */
export const aiDeclared = (p: PostPublic) => !!p.ai_declared

export type Vis = "PUBLIC" | "MUTUAL" | "SELF" | "ONLY" | "EXCEPT" | "CONTACTS"
/** full label (picker, composer, post detail) and the short one in a post's meta line */
export const VIS: Record<
  Vis,
  { label: string; short: string; icon: IconName }
> = {
  PUBLIC: { label: "公开可见", short: "", icon: "globe" },
  MUTUAL: { label: "互相关注可见", short: "互关可见", icon: "users" },
  SELF: { label: "仅自己可见", short: "仅自己", icon: "lock" },
  ONLY: { label: "只给谁看", short: "只给谁看", icon: "userplus" },
  EXCEPT: { label: "不给谁看", short: "不给谁看", icon: "removeuser" },
  /* 12-12 前的旧值，服务器已改成 MUTUAL；旧缓存里还可能有 */
  CONTACTS: { label: "互相关注可见", short: "互关可见", icon: "users" },
}
export const visOf = (v: string | null | undefined): Vis =>
  v && v in VIS ? (v as Vis) : "PUBLIC"

/* ---------------- who's who: names seen on posts, follow lists and contacts ---------------- */
export interface Person {
  id: string
  name: string
  handle?: string | null
  avatar?: string | null
}
const people = new Map<string, Person>()
export function notePerson(p: Person) {
  const old = people.get(p.id)
  people.set(p.id, {
    ...old,
    ...p,
    handle: p.handle ?? old?.handle ?? null,
    avatar: p.avatar ?? old?.avatar ?? null,
  })
}
export function notePosts(ps: PostPublic[]) {
  for (const p of ps)
    notePerson({
      id: p.author_id,
      name: p.author_name,
      handle: p.author_handle,
      avatar: p.author_avatar_media_id,
    })
}
function noteCommenters(cs: CommentPublic[]) {
  for (const c of cs)
    if (!c.deleted && c.author_display_name)
      notePerson({
        id: c.author_id,
        name: c.author_display_name,
        handle: c.author_handle,
        avatar: c.author_avatar_media_id,
      })
}
export const knownPerson = (id: string) => people.get(id)
export const personByHandle = (handle: string) => {
  for (const p of people.values()) if (p.handle === handle) return p
  return undefined
}

/** public profile of an author (avatar, institution); null when it is not public */
export function useProfile(handle: string | null | undefined) {
  return useQuery({
    queryKey: K.profile(handle ?? ""),
    enabled: !!handle,
    staleTime: 10 * 60_000,
    retry: false,
    queryFn: async () => {
      try {
        const p = (
          await PublicProfilesService.profilesGetPublicProfile({
            path: { handle: String(handle) },
            throwOnError: true,
          })
        ).data
        notePerson({
          id: p.user_id,
          name: p.display_name,
          handle: p.handle,
          avatar: p.avatar_media_id,
        })
        return p
      } catch (e) {
        if ((e as { response?: { status?: number } }).response?.status === 404)
          return null
        throw e
      }
    },
  })
}

/* ---------------- post lists ---------------- */
async function fetchList(
  kind: ListKind,
  arg: string,
  cursor: string | null,
): Promise<Page> {
  const query = { cursor: cursor ?? undefined, limit: LIMIT }
  const res =
    kind === "saved"
      ? await ContentService.bookmarkedPosts({ query, throwOnError: true })
      : kind === "topic"
        ? await ContentService.topicPosts({
            path: { slug: arg },
            query,
            throwOnError: true,
          })
        : await ContentService.feed({
            query: { ...query, channel_id: arg || undefined },
            throwOnError: true,
          })
  notePosts(res.data)
  return { items: res.data, full: res.data.length >= LIMIT }
}

/* the next page starts after the last post shown; the server's cursor (time + id) still works when that
   post has been deleted or hidden since */
function nextCursor(last: Page, all: Page[]) {
  if (!last.full) return undefined
  for (let i = all.length - 1; i >= 0; i--) {
    const it = all[i].items
    if (it.length) {
      const p = it[it.length - 1]
      return p.cursor ?? p.id
    }
  }
  return undefined
}

/** kind "ch" with arg "" is 综合; a channel id gives that channel; "topic" takes a slug */
export function usePostList(kind: ListKind, arg = "", enabled = true) {
  return useInfiniteQuery<
    Page,
    Error,
    Pages,
    readonly unknown[],
    string | null
  >({
    queryKey: K.list(kind, arg),
    enabled,
    queryFn: ({ pageParam }) => fetchList(kind, arg, pageParam),
    initialPageParam: null,
    getNextPageParam: nextCursor,
    staleTime: 30_000,
  })
}

export const flat = (d: Pages | undefined) =>
  d?.pages.flatMap((pg) => pg.items) ?? []

function findCached(qc: QueryClient, id: string): PostPublic | undefined {
  for (const [, d] of qc.getQueriesData<Pages>({ queryKey: K.lists })) {
    const hit = flat(d).find((p) => p.id === id)
    if (hit) return hit
  }
  return undefined
}

/** one post; null when it does not exist or is not visible to me */
export function usePost(id: string | null | undefined, qc?: QueryClient) {
  return useQuery({
    queryKey: K.post(id ?? ""),
    enabled: !!id,
    staleTime: 15_000,
    initialData: () => (qc && id ? findCached(qc, id) : undefined),
    initialDataUpdatedAt: 0,
    retry: (n, e) =>
      (e as { response?: { status?: number } }).response?.status !== 404 &&
      n < 2,
    queryFn: async () => {
      try {
        const p = (
          await ContentService.getPost({
            path: { post_id: String(id) },
            throwOnError: true,
          })
        ).data
        notePosts([p])
        return p
      } catch (e) {
        const s = (e as { response?: { status?: number } }).response?.status
        if (s === 404 || s === 422) return null
        throw e
      }
    },
  })
}

/* ---------------- cache patches: every list and the post itself change together ---------------- */
export function patchPost(
  qc: QueryClient,
  id: string,
  fn: (p: PostPublic) => PostPublic,
) {
  /* nothing changed -> the same objects, so the lists don't redraw (a count check runs on every comment load) */
  qc.setQueriesData<Pages>({ queryKey: K.lists }, (d) => {
    if (!d) return d
    let changed = false
    const pages = d.pages.map((pg) => {
      if (!pg.items.some((p) => p.id === id)) return pg
      const items = pg.items.map((p) => {
        if (p.id !== id) return p
        const q = fn(p)
        if (q !== p) changed = true
        return q
      })
      return changed ? { ...pg, items } : pg
    })
    return changed ? { ...d, pages } : d
  })
  qc.setQueryData<PostPublic | null>(K.post(id), (p) => (p ? fn(p) : p))
}

export function dropFromList(
  qc: QueryClient,
  key: readonly unknown[],
  id: string,
) {
  qc.setQueriesData<Pages>({ queryKey: key }, (d) =>
    d
      ? {
          ...d,
          pages: d.pages.map((pg) =>
            pg.items.some((p) => p.id === id)
              ? { ...pg, items: pg.items.filter((p) => p.id !== id) }
              : pg,
          ),
        }
      : d,
  )
}

/** a new post shows at the top of 综合 and of its channel right away */
export function prependPost(qc: QueryClient, p: PostPublic) {
  const keys = [
    K.list("ch", ""),
    ...(p.channel_id ? [K.list("ch", p.channel_id)] : []),
  ]
  for (const key of keys)
    qc.setQueryData<Pages>(key, (d) =>
      d?.pages.length && !flat(d).some((x) => x.id === p.id)
        ? {
            ...d,
            pages: [
              { ...d.pages[0], items: [p, ...d.pages[0].items] },
              ...d.pages.slice(1),
            ],
          }
        : d,
    )
  qc.setQueryData(K.post(p.id), p)
  for (const t of p.topics)
    void qc.invalidateQueries({ queryKey: K.list("topic", t) })
}

const status = (e: unknown) =>
  (e as { response?: { status?: number } }).response?.status

export async function toggleLike(qc: QueryClient, p: PostPublic) {
  const on = !p.liked
  const set = (liked: boolean) =>
    patchPost(qc, p.id, (x) =>
      x.liked === liked
        ? x
        : {
            ...x,
            liked,
            like_count: Math.max(0, x.like_count + (liked ? 1 : -1)),
          },
    )
  set(on)
  try {
    if (on)
      await ContentService.likePost({
        path: { post_id: p.id },
        throwOnError: true,
      })
    else
      await ContentService.unlikePost({
        path: { post_id: p.id },
        throwOnError: true,
      })
  } catch (e) {
    set(!on)
    toast(errorText(e))
  }
}

/** returns whether it is saved now; the caller shows the toast (it knows where 查看收藏 leads) */
export async function toggleSave(
  qc: QueryClient,
  p: PostPublic,
): Promise<boolean | null> {
  const on = !p.bookmarked
  const set = (bookmarked: boolean) =>
    patchPost(qc, p.id, (x) => ({ ...x, bookmarked }))
  set(on)
  try {
    if (on)
      await ContentService.bookmarkPost({
        path: { post_id: p.id },
        throwOnError: true,
      })
    else
      await ContentService.unbookmarkPost({
        path: { post_id: p.id },
        throwOnError: true,
      })
  } catch (e) {
    set(!on)
    toast(errorText(e))
    return null
  }
  if (on) void qc.invalidateQueries({ queryKey: K.list("saved") })
  else window.setTimeout(() => dropFromList(qc, K.list("saved"), p.id), 240)
  return on
}

/* ---------------- 社群频道（付费组织开的，ChannelPublic 的新字段生成的 client 里还没有） ---------------- */
export type Ch = ChannelPublic & {
  community_id?: string | null
  community_name?: string | null
  can_manage?: boolean
  pinned_post_id?: string | null
}
export const isPinned = (p: PostPublic) =>
  !!(p as PostPublic & { pinned?: boolean }).pinned

async function chCall(path: string, init: RequestInit) {
  const res = await authFetch(path, {
    ...init,
    headers: { "Content-Type": "application/json" },
  })
  const data = res.status === 204 ? null : await res.json().catch(() => null)
  if (!res.ok) throw { response: { status: res.status, data } }
  return data
}

/** 社群频道：群主或管理员开通（一个群一个） */
export async function createOrgChannel(
  qc: QueryClient,
  communityId: string,
  name: string,
): Promise<Ch> {
  const ch = (await chCall("/channels", {
    method: "POST",
    body: JSON.stringify({ community_id: communityId, name }),
  })) as Ch
  qc.setQueryData<Ch[]>(K.channels, (list) =>
    list ? [...list.filter((x) => x.id !== ch.id), ch] : list,
  )
  void qc.invalidateQueries({ queryKey: K.channels })
  return ch
}

/** 社群频道管理员置顶 / 取消置顶（postId null） */
export async function pinInChannel(
  qc: QueryClient,
  ch: Ch,
  postId: string | null,
) {
  try {
    await chCall(`/channels/${ch.id}/pin`, {
      method: "PUT",
      body: JSON.stringify({ post_id: postId }),
    })
    qc.setQueryData<Ch[]>(K.channels, (list) =>
      list?.map((x) => (x.id === ch.id ? { ...x, pinned_post_id: postId } : x)),
    )
    await qc.invalidateQueries({ queryKey: K.list("ch", ch.id) })
    toast(postId ? "已置顶" : "已取消置顶")
  } catch (e) {
    toast(errorText(e))
  }
}

/** 社群频道管理员删别人的帖子（先从列表拿掉，失败放回） */
export async function removeFromChannel(
  qc: QueryClient,
  ch: Ch,
  p: PostPublic,
) {
  const before = qc.getQueriesData<Pages>({ queryKey: K.lists })
  dropFromList(qc, K.lists, p.id)
  try {
    await chCall(`/channels/${ch.id}/posts/${p.id}`, {
      method: "DELETE",
    })
    toast("已删除")
  } catch (e) {
    for (const [k, d] of before) qc.setQueryData(k, d)
    toast(`没删掉：${errorText(e)}`)
  }
}

/** delete my post (If-Match on its version; a stale version is re-read once). Optimistic: it leaves every list
   at once and comes back (lists refetched) if the server says no. */
export async function removePost(
  qc: QueryClient,
  p: PostPublic,
): Promise<boolean> {
  const del = (version: number) =>
    ContentService.deletePost({
      path: { post_id: p.id },
      headers: ifMatch(version),
      throwOnError: true,
    })
  const before = qc.getQueriesData<Pages>({ queryKey: K.lists })
  dropFromList(qc, K.lists, p.id)
  try {
    try {
      await del(p.version)
    } catch (e) {
      if (status(e) !== 412) throw e
      const fresh = (
        await ContentService.getPost({
          path: { post_id: p.id },
          throwOnError: true,
        })
      ).data
      await del(fresh.version)
    }
  } catch (e) {
    if (status(e) !== 404) {
      for (const [k, d] of before) qc.setQueryData(k, d)
      toast(`没删掉：${errorText(e)}`)
      return false
    }
  }
  return true
}

/** after I change my name, Tiros 号 or avatar: every cached post and comment of mine (feed lists, post pages,
   comment threads, profile post lists) shows the new one at once instead of the old one until a refetch, and
   the lists refetch in the background. Others see it on their next refetch (lists are stale after 30 s). */
export function patchAuthor(
  qc: QueryClient,
  userId: string,
  a: { name?: string; handle?: string | null; avatar?: string | null },
) {
  if (!userId) return
  const old = people.get(userId)
  notePerson({ id: userId, name: a.name ?? old?.name ?? "", ...a })
  const fields: Record<string, unknown> = {}
  if (a.name !== undefined) {
    fields.author_name = a.name
    fields.author_display_name = a.name
  }
  if (a.handle !== undefined) fields.author_handle = a.handle
  if (a.avatar !== undefined) fields.author_avatar_media_id = a.avatar
  const fix = (v: unknown, depth = 0): unknown => {
    if (depth > 6 || !v || typeof v !== "object") return v
    if (Array.isArray(v)) {
      let changed = false
      const out = v.map((x) => {
        const y = fix(x, depth + 1)
        if (y !== x) changed = true
        return y
      })
      return changed ? out : v
    }
    const o = v as Record<string, unknown>
    let out: Record<string, unknown> | null = null
    const set = (k: string, x: unknown) => {
      out = out ?? { ...o }
      out[k] = x
    }
    for (const k of Object.keys(o)) {
      const y = fix(o[k], depth + 1)
      if (y !== o[k]) set(k, y)
    }
    if (o.author_id === userId)
      for (const [k, x] of Object.entries(fields))
        if (k in o && o[k] !== x) set(k, x)
    return out ?? o
  }
  const mine = {
    predicate: (q: { queryKey: readonly unknown[] }) =>
      q.queryKey[0] === "tiros" &&
      (q.queryKey[1] === "feed" || q.queryKey[1] === "people"),
  }
  qc.setQueriesData(mine, (d: unknown) => fix(d))
  void qc.invalidateQueries({ queryKey: K.lists })
}

/** after a delete (and after its page has gone): the post reads as gone, its comments are dropped */
export function forgetPost(qc: QueryClient, id: string) {
  qc.setQueryData(K.post(id), null)
  qc.removeQueries({ queryKey: K.comments(id) })
}

/* ---------------- comments ---------------- */
/** a comment still on its way to the server (id "tmp:<client id>") */
export type TmpComment = CommentPublic & { _state?: "sending" | "failed" }

/* Comments sent from this device, kept until a list read from the server has them. A list request that was
   already on its way when the comment was sent (opening a post and commenting at once, a refetch on focus)
   comes back without it: without this the comment vanished from the page while the count outside had gone
   up (12-12 「外面显示两条，进去只有一条」). post id -> (tmp id -> the tmp comment or the server's copy) */
const sentHere = new Map<
  string,
  Map<string, { c: CommentPublic; at: number }>
>()
const SENT_KEEP = 10 * 60_000

function mergeSent(postId: string, list: CommentPublic[]): CommentPublic[] {
  const m = sentHere.get(postId)
  if (!m) return list
  const ids = new Set(list.map((x) => x.id))
  const out = [...list]
  for (const [k, v] of m) {
    if (ids.has(v.c.id) || Date.now() - v.at > SENT_KEEP) m.delete(k)
    else out.push(v.c)
  }
  if (!m.size) sentHere.delete(postId)
  return out
}

/** what the post page draws as comments: not deleted (「该评论已删除」 is not counted), not failed to send.
    The server counts the same way (content.py shown_comment_clauses). */
export const shownComments = (list: CommentPublic[]) =>
  list.filter((x) => !x.deleted && (x as TmpComment)._state !== "failed").length

/** the post's comment_count (feed rows, post page) follows the loaded comment list, so the number outside
    always matches what the page shows */
function syncCount(
  qc: QueryClient,
  postId: string,
  list = qc.getQueryData<CommentPublic[]>(K.comments(postId)),
) {
  if (!list || list.length >= 1000) return
  const n = shownComments(list)
  /* only touch the caches when a number is off: a write redraws every list that holds the post */
  const off = (p: PostPublic | null | undefined) =>
    !!p && p.id === postId && p.comment_count !== n
  if (
    !off(qc.getQueryData<PostPublic | null>(K.post(postId))) &&
    !qc
      .getQueriesData<Pages>({ queryKey: K.lists })
      .some(([, d]) => flat(d).some(off))
  )
    return
  patchPost(qc, postId, (p) =>
    p.comment_count === n ? p : { ...p, comment_count: n },
  )
}

const commentsQuery = (qc: QueryClient, postId: string) => ({
  queryKey: K.comments(postId),
  staleTime: 15_000,
  queryFn: async () => {
    const all: CommentPublic[] = []
    let cursor: string | undefined
    for (let i = 0; i < 10; i++) {
      const page = (
        await ContentService.listComments({
          path: { post_id: postId },
          query: { cursor, limit: 100 },
          throwOnError: true,
        })
      ).data
      noteCommenters(page)
      all.push(...page)
      if (page.length < 100) break
      cursor = page[page.length - 1].id
    }
    const list = mergeSent(postId, all)
    syncCount(qc, postId, list)
    return list
  },
})

export function useComments(postId: string, enabled = true) {
  const qc = useQueryClient()
  return useQuery({ ...commentsQuery(qc, postId), enabled })
}

/** start loading a post's comments before its page opens (finger down on a feed row, mouse over it, the row
    sitting on screen): the request no longer waits for the tap, the page push and the first render */
export function prefetchComments(qc: QueryClient, postId: string) {
  if (!postId) return
  void qc.prefetchQuery(commentsQuery(qc, postId))
}

/* rows that stay on screen a moment have their comments loaded quietly, one post at a time (a few KB each) */
const seen = new Set<string>()
const waiting: string[] = []
let pumping = false
let visQc: QueryClient | null = null
async function pump() {
  if (pumping || !visQc) return
  pumping = true
  while (waiting.length) {
    const id = waiting.shift() as string
    await visQc.prefetchQuery(commentsQuery(visQc, id)).catch(() => undefined)
  }
  pumping = false
}
let io: IntersectionObserver | null = null
const timers = new WeakMap<Element, number>()
/** watch a feed row: on screen for 1.2 s -> its comments are prefetched (posts with 1–60 comments only) */
export function watchRow(qc: QueryClient, el: Element, p: PostPublic) {
  if (
    typeof IntersectionObserver === "undefined" ||
    !p.comment_count ||
    p.comment_count > 60 ||
    seen.has(p.id)
  )
    return () => {}
  visQc = qc
  io ??= new IntersectionObserver(
    (entries) => {
      for (const e of entries) {
        const id = (e.target as HTMLElement).dataset.pid
        if (!id) continue
        window.clearTimeout(timers.get(e.target))
        if (!e.isIntersecting) continue
        timers.set(
          e.target,
          window.setTimeout(() => {
            if (seen.has(id)) return
            seen.add(id)
            io?.unobserve(e.target)
            waiting.push(id)
            void pump()
          }, 1200),
        )
      }
    },
    { threshold: 0.6 },
  )
  io.observe(el)
  return () => {
    window.clearTimeout(timers.get(el))
    io?.unobserve(el)
  }
}

export async function toggleCommentLike(qc: QueryClient, c: CommentPublic) {
  const on = !c.liked
  const set = (liked: boolean) =>
    qc.setQueryData<CommentPublic[]>(K.comments(c.post_id), (list) =>
      list?.map((x) =>
        x.id === c.id && x.liked !== liked
          ? {
              ...x,
              liked,
              like_count: Math.max(0, x.like_count + (liked ? 1 : -1)),
            }
          : x,
      ),
    )
  set(on)
  try {
    if (on)
      await ContentService.likeComment({
        path: { comment_id: c.id },
        throwOnError: true,
      })
    else
      await ContentService.unlikeComment({
        path: { comment_id: c.id },
        throwOnError: true,
      })
  } catch (e) {
    set(!on)
    toast(errorText(e))
  }
}

/** deletes a comment (its author or the post's author). One with replies stays as 「该评论已删除」.
    Optimistic: it goes (or greys out) at once and comes back if the server says no. */
export async function removeComment(
  qc: QueryClient,
  c: CommentPublic,
): Promise<boolean> {
  const sent = sentHere.get(c.post_id)
  if (sent) for (const [k, v] of sent) if (v.c.id === c.id) sent.delete(k)
  const before = qc.getQueryData<CommentPublic[]>(K.comments(c.post_id))
  qc.setQueryData<CommentPublic[]>(K.comments(c.post_id), (list) => {
    if (!list) return list
    const kept = list.some((x) => x.parent_id === c.id)
    return kept
      ? list.map((x) =>
          x.id === c.id
            ? {
                ...x,
                deleted: true,
                body: "该评论已删除",
                media: [],
                liked: false,
              }
            : x,
        )
      : list.filter((x) => x.id !== c.id)
  })
  const count = (d: number) =>
    patchPost(qc, c.post_id, (p) => ({
      ...p,
      comment_count: Math.max(0, p.comment_count + d),
    }))
  count(-1)
  try {
    await ContentService.deleteComment({
      path: { comment_id: c.id },
      throwOnError: true,
    })
  } catch (e) {
    if (status(e) !== 404) {
      qc.setQueryData(K.comments(c.post_id), before)
      count(1)
      toast(`没删掉：${errorText(e)}`)
      return false
    }
  }
  void qc.invalidateQueries({ queryKey: K.comments(c.post_id) })
  return true
}

/** my new comment shows at once (dimmed while it goes up) and the count goes up with it */
export function addComment(qc: QueryClient, c: TmpComment) {
  const m = sentHere.get(c.post_id) ?? new Map()
  sentHere.set(c.post_id, m)
  m.set(c.id, { c, at: Date.now() })
  const list = qc.getQueryData<CommentPublic[]>(K.comments(c.post_id))
  if (list) {
    qc.setQueryData<CommentPublic[]>(
      K.comments(c.post_id),
      list.some((x) => x.id === c.id) ? list : [...list, c],
    )
    syncCount(qc, c.post_id)
  } else
    patchPost(qc, c.post_id, (p) => ({
      ...p,
      comment_count: p.comment_count + 1,
    }))
}

/** a comment on its way changes state (sending / failed): the page and the count follow */
export function patchSent(
  qc: QueryClient,
  postId: string,
  tmpId: string,
  f: (c: TmpComment) => TmpComment,
) {
  const v = sentHere.get(postId)?.get(tmpId)
  if (v) v.c = f(v.c as TmpComment)
  qc.setQueryData<CommentPublic[]>(K.comments(postId), (list) =>
    list?.map((x) => (x.id === tmpId ? f(x as TmpComment) : x)),
  )
  syncCount(qc, postId)
}

/** the server saved it: its copy takes the tmp one's place (added if a refetch had dropped the tmp one) */
export function confirmComment(
  qc: QueryClient,
  tmpId: string,
  c: CommentPublic,
) {
  const v = sentHere.get(c.post_id)?.get(tmpId)
  if (v) v.c = c
  qc.setQueryData<CommentPublic[]>(K.comments(c.post_id), (list) => {
    if (!list) return list
    if (list.some((x) => x.id === c.id))
      return list.filter((x) => x.id !== tmpId)
    return list.some((x) => x.id === tmpId)
      ? list.map((x) => (x.id === tmpId ? c : x))
      : [...list, c]
  })
  syncCount(qc, c.post_id)
}

/* ---------------- channels ---------------- */
export function useChannels() {
  return useQuery({
    queryKey: K.channels,
    staleTime: 5 * 60_000,
    queryFn: async () =>
      (await ContentService.listChannels({ throwOnError: true })).data,
  })
}

/** joined channels in the order the user joined them (kept on this device) */
export function joinedInOrder(
  list: ChannelPublic[] | undefined,
): ChannelPublic[] {
  const joined = (list ?? []).filter((c) => c.joined)
  const order = local.get<string[]>("order", [])
  const at = (c: ChannelPublic) => {
    const i = order.indexOf(c.id)
    return i < 0 ? order.length + joined.indexOf(c) : i
  }
  return [...joined].sort((a, b) => at(a) - at(b))
}

/** join / leave a channel. Optimistic: the switch flips at once, the server's copy replaces it, a failure flips it back */
export async function setJoined(
  qc: QueryClient,
  c: ChannelPublic,
  join: boolean,
): Promise<boolean> {
  const before = qc.getQueryData<ChannelPublic[]>(K.channels)
  const order = local.get<string[]>("order", [])
  const lastCh = local.get("ch", "")
  qc.setQueryData<ChannelPublic[]>(K.channels, (list) =>
    list?.map((x) => (x.id === c.id ? { ...x, joined: join } : x)),
  )
  if (join) {
    const ids = joinedInOrder(before).map((x) => x.id)
    local.set("order", [...ids.filter((x) => x !== c.id), c.id])
  } else {
    local.set(
      "order",
      order.filter((x) => x !== c.id),
    )
    if (lastCh === c.id) local.set("ch", "")
  }
  try {
    const res = join
      ? await ContentService.joinChannel({
          path: { channel_id: c.id },
          throwOnError: true,
        })
      : await ContentService.leaveChannel({
          path: { channel_id: c.id },
          throwOnError: true,
        })
    const fresh = res.data
    qc.setQueryData<ChannelPublic[]>(K.channels, (list) =>
      list?.map((x) => (x.id === c.id ? { ...x, ...fresh } : x)),
    )
    return true
  } catch (e) {
    qc.setQueryData(K.channels, before)
    local.set("order", order)
    local.set("ch", lastCh)
    toast(`${join ? "加入" : "退出"}没成功：${errorText(e)}`)
    return false
  }
}

/** first letter or character of a channel's name, for its square glyph */
export const chGlyph = (name: string) =>
  name.replace(/[^一-龥A-Za-z]/g, "").slice(0, 1)

/* ---------------- device-local, per signed-in user ---------------- */
function userKey(): string {
  try {
    const part = token().split(".")[1] ?? ""
    const json = JSON.parse(atob(part.replace(/-/g, "+").replace(/_/g, "/")))
    return String(json.sub ?? "")
  } catch {
    return ""
  }
}
export const local = {
  get<T>(name: string, fallback: T): T {
    try {
      const raw = localStorage.getItem(`tiros.feed.${name}.${userKey()}`)
      return raw == null ? fallback : (JSON.parse(raw) as T)
    } catch {
      return fallback
    }
  },
  set(name: string, value: unknown) {
    try {
      if (value == null)
        localStorage.removeItem(`tiros.feed.${name}.${userKey()}`)
      else
        localStorage.setItem(
          `tiros.feed.${name}.${userKey()}`,
          JSON.stringify(value),
        )
    } catch {
      /* storage full or blocked: the setting lives for this session only */
    }
  },
}

export function rememberSearch(q: string) {
  const t = q.trim()
  if (!t) return
  local.set(
    "recent",
    [t, ...local.get<string[]>("recent", []).filter((x) => x !== t)].slice(
      0,
      8,
    ),
  )
}

/* ---------------- the post draft ---------------- */
export interface Draft {
  text: string
  channelId: string | null
  vis: Vis
  audience: Person[]
  ai: boolean
  /** uploaded, not yet bound images */
  media: string[]
  /** stickers picked from the 😊 panel (content_json of each) */
  stickers?: Record<string, string>[]
  last?: { vis: "ONLY" | "EXCEPT"; audience: Person[] } | null
}
export const loadDraft = () => local.get<Draft | null>("draft", null)
export const saveDraft = (d: Draft | null) => local.set("draft", d)
