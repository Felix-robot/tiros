/* 通知 (12-12): GET /notifications/feed (newest first, who did it with name / avatar / follow state),
   GET /notifications/unread for the red dot on 我 and the bell (polled, same 30 s as the chat list),
   POST /notifications/me:read_all when the page opens. Hand-written types (src/client is not regenerated). */
import {
  type InfiniteData,
  type QueryClient,
  useInfiniteQuery,
  useQuery,
} from "@tanstack/react-query"
import { orgCall } from "./org"

export interface NotifItem {
  id: string
  event_type: string
  created_at: string
  read_at: string | null
  actor_id: string | null
  actor_name: string | null
  actor_handle: string | null
  actor_avatar_media_id: string | null
  i_follow: boolean
  follows_me: boolean
  post_id: string | null
  post_excerpt: string | null
  comment_excerpt: string | null
  community_id: string | null
  community_name: string | null
}
export interface NotifPage {
  items: NotifItem[]
  next_cursor: string | null
  unread: number
}

/* 12-12 CTO: 新关注 (follows, groups, invitations) live in 消息; 互动 (comments, replies) in 发现 */
export type NotifGroup = "social" | "posts"
export interface NotifUnread {
  unread: number
  social: number
  posts: number
  has_social: boolean
}

export const nk = {
  feed: (g: NotifGroup) => ["tiros", "notifs", "feed", g] as const,
  feedAll: ["tiros", "notifs", "feed"] as const,
  unread: ["tiros", "notifs", "unread"] as const,
}

export function useNotifUnread(enabled = true) {
  return useQuery({
    queryKey: nk.unread,
    enabled,
    queryFn: () => orgCall<NotifUnread>("/notifications/unread"),
    refetchInterval: 30_000,
    staleTime: 15_000,
  })
}

export function useNotifFeed(g: NotifGroup) {
  return useInfiniteQuery({
    queryKey: nk.feed(g),
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) =>
      orgCall<NotifPage>(
        `/notifications/feed?group=${g}&limit=20${pageParam ? `&cursor=${encodeURIComponent(pageParam)}` : ""}`,
      ),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    refetchInterval: 30_000,
    staleTime: 0,
  })
}

/** opening a list: its dot goes at once; the rows keep their unread look until the next fetch */
export async function readAllNotifs(qc: QueryClient, g: NotifGroup) {
  qc.setQueryData<NotifUnread>(nk.unread, (u) =>
    u ? { ...u, [g]: 0, unread: u.unread - u[g] } : u,
  )
  try {
    await orgCall(`/notifications/me:read_all?group=${g}`, { method: "POST" })
  } catch {
    void qc.invalidateQueries({ queryKey: nk.unread })
  }
}

/** after 回关 from a row: every row from that person flips (optimistic; the caller puts it back on failure) */
export function patchNotifActor(
  qc: QueryClient,
  actorId: string,
  iFollow: boolean,
) {
  qc.setQueriesData<InfiniteData<NotifPage>>({ queryKey: nk.feedAll }, (d) =>
    d
      ? {
          ...d,
          pages: d.pages.map((p) => ({
            ...p,
            items: p.items.map((i) =>
              i.actor_id === actorId ? { ...i, i_follow: iFollow } : i,
            ),
          })),
        }
      : d,
  )
}
