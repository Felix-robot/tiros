/* 发现 (V9 feed, root tab): search capsule, the channel bar (综合 + 关注 + joined channels, + for more), the post
   list of the chosen channel with paging, and the compose button. Each channel keeps its own scroll position.
   关注 (people I follow) lives in Following.tsx under the id FOLLOWING. */
import { useLayoutEffect, useRef, useState } from "react"
import { useNotifUnread } from "../../api/notifs"
import { Ico } from "../../core/icons"
import { RootHdr } from "../../core/kit"
import { reduce } from "../../core/motion"
import { useNav } from "../../core/nav"
import {
  feedPos,
  joinedInOrder,
  local,
  openCompose,
  useChannels,
  usePostList,
} from "./api"
import { FOLLOWING, FollowingFeed } from "./Following"
import { PostList } from "./PostRow"

export function FeedScreen() {
  const nav = useNav()
  const posts = useNotifUnread().data?.posts ?? 0
  const chs = useChannels()
  const joined = joinedInOrder(chs.data)
  const [pick, setPick] = useState(() => local.get("ch", ""))
  /* a channel left elsewhere falls back to 综合 */
  const cur =
    chs.isSuccess &&
    pick &&
    pick !== FOLLOWING &&
    !joined.some((c) => c.id === pick)
      ? ""
      : pick
  const fol = cur === FOLLOWING
  const q = usePostList("ch", fol ? "" : cur, !fol)
  const sc = useRef<HTMLDivElement>(null)
  const bar = useRef<HTMLDivElement>(null)
  const restore = useRef<number | null>(null)

  const select = (id: string) => {
    const el = sc.current
    if (id === cur) {
      el?.scrollTo({ top: 0, behavior: reduce() ? "auto" : "smooth" })
      return
    }
    feedPos[cur] = el?.scrollTop ?? 0
    restore.current = feedPos[id] ?? 0
    local.set("ch", id || null)
    setPick(id)
  }

  /* a channel switch replaces the list in place (no transition: it is a frequent action) */
  // biome-ignore lint/correctness/useExhaustiveDependencies: runs after each channel switch
  useLayoutEffect(() => {
    bar.current
      ?.querySelector(".cht.on")
      ?.scrollIntoView({ inline: "nearest", block: "nearest" })
    if (restore.current == null || !sc.current) return
    sc.current.scrollTop = restore.current
    restore.current = null
  }, [cur])

  const c = joined.find((x) => x.id === cur)
  const tabs: [string, string][] = [
    ["", "综合"],
    [FOLLOWING, "关注"],
    ...joined.map((x): [string, string] => [x.id, x.name]),
  ]
  return (
    <>
      <RootHdr
        cls="with-tabs"
        right={
          <button
            type="button"
            className="circle glass mine-bell"
            aria-label={posts ? `互动，${posts} 条未读` : "互动"}
            onClick={() => void nav.push({ n: "notifs", id: "posts" })}
          >
            <Ico n="bell" />
            {posts ? <i className="ndot" aria-hidden="true" /> : null}
          </button>
        }
        center={
          <button
            type="button"
            className="search-cap glass"
            onClick={() => void nav.push({ n: "search" }, { fade: true })}
          >
            <Ico n="search" />
            <span>搜索帖子、话题和频道</span>
          </button>
        }
      />
      <nav className="chbar" aria-label="频道">
        <div className="chbar-in" role="tablist" ref={bar}>
          {tabs.map(([id, label]) => (
            <button
              type="button"
              role="tab"
              key={id || "all"}
              className={`cht ${id === cur ? "on" : ""}`}
              aria-selected={id === cur}
              title={label}
              onClick={() => select(id)}
            >
              {label}
            </button>
          ))}
        </div>
        <button
          type="button"
          className="ch-add"
          aria-label="发现更多频道"
          onClick={() => void nav.push({ n: "channels" })}
        >
          <Ico n="plus" />
        </button>
      </nav>
      <div className="scroll feed-scroll" ref={sc}>
        <div className="feedlist">
          {fol ? (
            <FollowingFeed />
          ) : (
            <PostList
              q={q}
              empty={
                <div className="blank">
                  <b>还没有帖子</b>
                  {c ? `在「${c.name}」发第一条` : null}
                </div>
              }
            />
          )}
        </div>
      </div>
      <button
        type="button"
        className="fab"
        aria-label="发帖"
        onClick={() => openCompose(nav, fol ? "" : cur)}
      >
        <Ico n="plus" />
      </button>
    </>
  )
}
