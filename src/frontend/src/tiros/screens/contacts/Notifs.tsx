/* 通知 ({n:"notifs"}, from the bell on 我; 12-12 CTO): who followed me (with 回关, optimistic), comments and replies
   on my posts (open the post), group join requests and answers, 协作邀请, new 「Tiro 眼中的你」 descriptions.
   Newest first, 20 a page; opening the page marks everything read (the dot on 我 goes at once). Chat messages are
   not here: they live in 消息. Data: api/notifs.ts. */
import { useQueryClient } from "@tanstack/react-query"
import { useEffect, useRef } from "react"
import { MEDIA_PX, useMediaUrl } from "../../api/base"
import {
  type NotifGroup,
  type NotifItem,
  patchNotifActor,
  readAllNotifs,
  useNotifFeed,
} from "../../api/notifs"
import type { IconName } from "../../core/icons"
import { Ico } from "../../core/icons"
import { Av, Blank, ErrorBlank, Loading, NavBar } from "../../core/kit"
import { type Route, useNav } from "../../core/nav"
import { fmtTime } from "../../core/util"
import { FollowBtn } from "./Follows"
import { rememberHandle } from "./people"

const FOLLOWS = new Set(["user.followed", "contact.requested"])

function line(n: NotifItem): { act: string; detail?: string | null } {
  const g = n.community_name ? `「${n.community_name}」` : "群聊"
  switch (n.event_type) {
    case "user.followed":
    case "contact.requested":
      return { act: "关注了你" }
    case "contact.accepted":
      return { act: "和你互相关注了" }
    case "post.commented":
      return {
        act: "评论了你的帖子",
        detail: n.comment_excerpt ?? (n.post_excerpt ? null : "评论已删除"),
      }
    case "post.replied":
      return { act: "回复了你的评论", detail: n.comment_excerpt }
    case "community.join_requested":
      return { act: `申请加入${g}` }
    case "community.join_approved":
      return { act: `你加入${g}的申请已通过` }
    case "community.join_rejected":
      return { act: `你加入${g}的申请没有通过` }
    case "INVITATION_SENT":
      return { act: "邀请你一起协作" }
    case "introduction.accepted":
      return { act: "接受了你的协作邀请" }
    case "profile.insights.generated":
      return { act: "Tiro 整理了几条对你的新描述，去看看" }
    default:
      return { act: "有一条新通知" }
  }
}

const ICON: Record<string, IconName> = {
  "community.join_approved": "users",
  "community.join_rejected": "users",
  "profile.insights.generated": "star4",
}

function Row({ n, fresh }: { n: NotifItem; fresh: boolean }) {
  const nav = useNav()
  const qc = useQueryClient()
  const avatar = useMediaUrl(n.actor_avatar_media_id, MEDIA_PX.avatar)
  const name = n.actor_name || "Tiros 用户"
  const { act, detail } = line(n)
  const person = () => {
    if (!n.actor_id) return
    rememberHandle(n.actor_id, n.actor_handle)
    void nav.push(
      n.actor_handle
        ? { n: "person", id: n.actor_handle }
        : { n: "person", p: { userId: n.actor_id } },
    )
  }
  const open = () => {
    if (n.post_id) return void nav.push({ n: "post", id: n.post_id })
    if (n.event_type === "profile.insights.generated")
      return void nav.push({ n: "insights" })
    if (n.community_id && n.event_type !== "community.join_rejected")
      return void nav.push({ n: "group", id: n.community_id })
    person()
  }
  const follow = FOLLOWS.has(n.event_type) && n.actor_id
  return (
    <div className={`nt-row${fresh ? " fresh" : ""}`}>
      {n.actor_id ? (
        <button
          type="button"
          className="nt-av press"
          aria-label={`${name}，个人主页`}
          onClick={person}
        >
          <Av name={name} id={n.actor_id} src={avatar} />
        </button>
      ) : (
        <span className="nt-av gi-lg" aria-hidden="true">
          <Ico n={ICON[n.event_type] ?? "bell"} />
        </span>
      )}
      <button type="button" className="nt-body press" onClick={open}>
        <span className="nt-t">
          {n.actor_id ? <b>{name}</b> : null}
          {n.actor_id ? " " : null}
          {act}
        </span>
        {detail ? <span className="nt-d">{detail}</span> : null}
        {n.post_excerpt ? (
          <span className="nt-q">「{n.post_excerpt}」</span>
        ) : null}
        <span className="nt-time">{fmtTime(n.created_at)}</span>
      </button>
      {follow && n.actor_id ? (
        <span className="nt-act">
          <FollowBtn
            userId={n.actor_id}
            name={name}
            iFollow={n.i_follow}
            followsMe={n.follows_me}
            onChange={(s) =>
              patchNotifActor(qc, String(n.actor_id), !!s.i_follow)
            }
          />
        </span>
      ) : null}
    </div>
  )
}

export function NotifsScreen({ r }: { r: Route }) {
  const qc = useQueryClient()
  const g: NotifGroup = r.id === "posts" ? "posts" : "social"
  const feed = useNotifFeed(g)
  /* rows unread when the page opened keep their tint while it stays open */
  const fresh = useRef<Set<string> | null>(null)
  const items = feed.data?.pages.flatMap((p) => p.items) ?? []
  if (feed.data && !fresh.current)
    fresh.current = new Set(items.filter((i) => !i.read_at).map((i) => i.id))
  const loaded = !!feed.data
  const latest = items[0]?.id
  useEffect(() => {
    if (loaded) void readAllNotifs(qc, g)
  }, [loaded, latest, qc, g])

  let body
  if (feed.isPending) body = <Loading />
  else if (feed.isError && !items.length)
    body = <ErrorBlank error={feed.error} retry={() => void feed.refetch()} />
  else if (!items.length)
    body = (
      <Blank title={g === "posts" ? "还没有互动" : "还没有新关注"}>
        {g === "posts"
          ? "有人评论或回复你的帖子时，会出现在这里。"
          : "有人关注你、申请进群或邀请你协作时，会出现在这里。"}
      </Blank>
    )
  else
    body = (
      <>
        <div className="nt-list">
          {items.map((n) => (
            <Row key={n.id} n={n} fresh={!!fresh.current?.has(n.id)} />
          ))}
        </div>
        {feed.hasNextPage ? (
          <button
            type="button"
            className="more-row"
            disabled={feed.isFetchingNextPage}
            onClick={() => void feed.fetchNextPage()}
          >
            {feed.isFetchingNextPage ? "正在加载…" : "加载更多"}
          </button>
        ) : null}
      </>
    )
  return (
    <>
      <NavBar t={g === "posts" ? "互动" : "新关注"} />
      <div className="scroll nt-scroll" id="pg-notifs">
        {body}
      </div>
    </>
  )
}
