/* 发现 › 关注: posts from the people I follow (GET /feed/following), newest first, paged like the other lists
   (its key sits under K.lists, so likes, saves, deletes and author renames patch it too). When it is empty:
   a line on what goes here and 推荐关注 (GET /feed/following/suggestions) with optimistic 关注 buttons. */
import {
  type InfiniteData,
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { useState } from "react"
import type { FollowSummary, PostPublic } from "@/client"
import { authFetch, MEDIA_PX, useMediaUrl } from "../../api/base"
import { Av } from "../../core/kit"
import { useNav } from "../../core/nav"
import { FollowBtn } from "../contacts/Follows"
import { LIMIT, notePosts, type Page } from "./api"
import { PostList } from "./PostRow"

export const FOLLOWING = "@following"
const KEY = ["tiros", "feed", "list", "following", ""] as const
const SKEY = ["tiros", "feed", "follow-suggest"] as const

async function call<T>(path: string): Promise<T> {
  const res = await authFetch(path)
  const data = await res.json().catch(() => null)
  if (!res.ok) throw { response: { status: res.status, data } }
  return data as T
}

export function useFollowingList(enabled = true) {
  return useInfiniteQuery<
    Page,
    Error,
    InfiniteData<Page, string | null>,
    readonly unknown[],
    string | null
  >({
    queryKey: KEY,
    enabled,
    staleTime: 30_000,
    initialPageParam: null,
    queryFn: async ({ pageParam }) => {
      const qs = new URLSearchParams({ limit: String(LIMIT) })
      if (pageParam) qs.set("cursor", pageParam)
      const items = await call<PostPublic[]>(`/feed/following?${qs}`)
      notePosts(items)
      return { items, full: items.length >= LIMIT }
    },
    getNextPageParam: (last, all) => {
      if (!last.full) return undefined
      for (let i = all.length - 1; i >= 0; i--) {
        const it = all[i].items
        if (it.length) return it[it.length - 1].cursor ?? it[it.length - 1].id
      }
      return undefined
    },
  })
}

interface Suggestion {
  user_id: string
  handle: string
  display_name: string
  avatar_media_id: string | null
  headline: string | null
  institution: string | null
  reason: string
}

function SuggestRow({
  s,
  on,
  setOn,
}: {
  s: Suggestion
  on: boolean
  setOn: (v: boolean) => void
}) {
  const nav = useNav()
  const avatar = useMediaUrl(s.avatar_media_id, MEDIA_PX.avatar)
  const sub =
    [s.reason, s.headline].filter(Boolean).join(" · ") || `@${s.handle}`
  return (
    <div className="crow compact">
      <button
        type="button"
        className="pcell press"
        onClick={() => void nav.push({ n: "person", id: s.handle })}
      >
        <Av name={s.display_name} id={s.user_id} src={avatar} />
        <span className="nm">
          <b>{s.display_name}</b>
          <small>{sub}</small>
        </span>
      </button>
      <FollowBtn
        userId={s.user_id}
        name={s.display_name}
        iFollow={on}
        followsMe={false}
        onChange={(x: FollowSummary) => setOn(x.i_follow)}
      />
    </div>
  )
}

function Suggestions() {
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: SKEY,
    staleTime: 5 * 60_000,
    queryFn: () => call<Suggestion[]>("/feed/following/suggestions?limit=6"),
  })
  /* who I followed from here: the list stays put while I tap through it, then one tap shows their posts */
  const [on, setOn] = useState<Record<string, boolean>>({})
  const added = Object.values(on).some(Boolean)
  if (!q.data?.length) return null
  return (
    <div className="fol-sug">
      <div className="fol-sug-h">推荐关注</div>
      {q.data.map((s) => (
        <SuggestRow
          key={s.user_id}
          s={s}
          on={!!on[s.user_id]}
          setOn={(v) => setOn((m) => ({ ...m, [s.user_id]: v }))}
        />
      ))}
      {added ? (
        <button
          type="button"
          className="btn line sm fol-go"
          onClick={() => {
            void qc.invalidateQueries({ queryKey: KEY })
            void qc.invalidateQueries({ queryKey: SKEY })
          }}
        >
          看看他们的帖子
        </button>
      ) : null}
    </div>
  )
}

export function FollowingFeed() {
  const q = useFollowingList()
  return (
    <PostList
      q={q}
      empty={
        <>
          <div className="blank fol-blank">
            关注感兴趣的同学，他们发的帖子会出现在这里。
          </div>
          <Suggestions />
        </>
      }
    />
  )
}
