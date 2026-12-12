/* A post in a profile's 帖子 tab and a reply in its 回复 tab (V9 postRow / replyItem markup).
   Kept local to the people screens; the post page itself belongs to the feed group. */
import { useQuery } from "@tanstack/react-query"
import { useState } from "react"
import {
  type ChannelPublic,
  type CommentPublic,
  ContentService,
  type PostPublic,
} from "@/client"
import { MEDIA_PX, useMediaUrl } from "../../api/base"
import { Ico } from "../../core/icons"
import { Av } from "../../core/kit"
import { openMenu, toast } from "../../core/layers"
import { useNav } from "../../core/nav"
import { fmtAgo } from "../../core/util"
import { EmojiText } from "../../stickers/EmojiText"
import { openShare } from "../msgs/share"
import { errText, pk, postLink } from "./people"

const VIS_SHORT: Record<string, [string, "lockk" | "users"]> = {
  CONTACTS: ["互关可见", "users"],
  MUTUAL: ["互关可见", "users"],
  SELF: ["自己", "lockk"],
  ONLY: ["部分人", "users"],
  EXCEPT: ["部分人", "users"],
}

export function useChannels() {
  return useQuery({
    queryKey: pk.channels,
    queryFn: async () =>
      (await ContentService.listChannels({ throwOnError: true }))
        .data as ChannelPublic[],
    staleTime: 10 * 60_000,
  })
}

function MediaCell({ id, onOpen }: { id: string; onOpen: () => void }) {
  const url = useMediaUrl(id, MEDIA_PX.one)
  return (
    <button
      type="button"
      className="pm-i"
      aria-label="查看图片"
      onClick={onOpen}
    >
      {url ? (
        <img
          src={url}
          alt=""
          loading="lazy"
          decoding="async"
          style={{ maxHeight: 420 }}
        />
      ) : null}
    </button>
  )
}

export function PostRow({
  p,
  avatarUrl,
  channels,
  self,
}: {
  p: PostPublic
  avatarUrl?: string | null
  channels?: ChannelPublic[]
  /** my own post: my avatar colour, as on my page */
  self?: boolean
}) {
  const nav = useNav()
  const [liked, setLiked] = useState(p.liked)
  const [likes, setLikes] = useState(p.like_count)
  const [saved, setSaved] = useState(p.bookmarked)
  const [burst, setBurst] = useState(false)
  const open = () => void nav.push({ n: "post", id: p.id })
  const author = () =>
    p.author_handle
      ? void nav.push({ n: "person", id: p.author_handle })
      : void nav.push({ n: "person", p: { userId: p.author_id } })
  const ch = p.channel_id
    ? channels?.find((c) => c.id === p.channel_id)
    : undefined
  const vis = VIS_SHORT[p.visibility]
  const imgs = p.media
    .filter((m) => m.mime_type.startsWith("image/"))
    .slice(0, 4)
  const long = p.body.length > 150 || p.body.split("\n").length > 5

  const like = async () => {
    const on = !liked
    setLiked(on)
    setLikes((n) => Math.max(0, n + (on ? 1 : -1)))
    if (on) {
      setBurst(true)
      window.setTimeout(() => setBurst(false), 900)
    }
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
      setLiked(!on)
      setLikes((n) => Math.max(0, n + (on ? -1 : 1)))
      toast(errText(e))
    }
  }
  const save = async () => {
    const on = !saved
    setSaved(on)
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
      toast(on ? "已收藏" : "已取消收藏", on ? "bookmarkf" : undefined)
    } catch (e) {
      setSaved(!on)
      toast(errText(e))
    }
  }
  const share = () =>
    openShare({
      kind: "post",
      id: p.id,
      title: `${p.author_name} 的帖子`,
      sub: p.ai_declared ? "含 AI 生成内容" : p.body.slice(0, 60),
      ai: !!p.ai_declared,
      link: postLink(p.id),
    })

  return (
    <article className={`post ${long ? "long" : ""}`} data-pid={p.id}>
      <button
        type="button"
        className="post-av"
        aria-label={p.author_name}
        tabIndex={-1}
        onClick={author}
      >
        <Av name={p.author_name} id={p.author_id} src={avatarUrl} self={self} />
      </button>
      <div className="post-main">
        <header className="post-meta">
          <button type="button" className="post-name" onClick={author}>
            {p.author_name}
          </button>
          <span className="post-sub">
            <time>{fmtAgo(p.created_at)}</time>
            {ch ? (
              <>
                <span className="dot">·</span>
                <button
                  type="button"
                  className="post-ch"
                  onClick={() => void nav.push({ n: "channel", id: ch.id })}
                >
                  {ch.name}
                </button>
              </>
            ) : null}
            {vis ? (
              <>
                <span className="dot">·</span>
                <span className="vis">
                  <Ico n={vis[1]} />
                  {vis[0]}
                </span>
              </>
            ) : null}
            {p.ai_declared ? (
              <>
                <span className="dot">·</span>
                <span className="vis ai-tag">AI 生成</span>
              </>
            ) : null}
          </span>
          <button
            type="button"
            className="post-more"
            aria-label="更多"
            onClick={(e) =>
              openMenu(e.currentTarget, [
                { icon: "expand", label: "查看帖子", onClick: open },
                { icon: "share", label: "分享", onClick: share },
              ])
            }
          >
            <Ico n="more" />
          </button>
        </header>
        {/* biome-ignore lint/a11y/useSemanticElements: same markup as the feed's post rows (V9 .post-text); the text opens the post */}
        <div
          className="post-text"
          role="link"
          tabIndex={0}
          onClick={open}
          onKeyDown={(e) => {
            if (e.key === "Enter") open()
          }}
        >
          <EmojiText text={p.body} />
        </div>
        {long ? (
          <button type="button" className="expand" onClick={open}>
            展开
          </button>
        ) : null}
        {imgs.length ? (
          <div
            className={`pm ${imgs.length === 1 ? "one" : `n${imgs.length}`}`}
          >
            {imgs.map((m) => (
              <MediaCell key={m.id} id={m.id} onOpen={open} />
            ))}
          </div>
        ) : null}
        <footer className="post-acts">
          <button
            type="button"
            className="pa pa-cmt-open"
            aria-label={`评论 ${p.comment_count}`}
            onClick={open}
          >
            <span className="pa-ic">
              <Ico n="reply" />
            </span>
            <span className="n">
              <span className="n-in">{p.comment_count || ""}</span>
            </span>
          </button>
          <button
            type="button"
            className={`pa pa-like ${liked ? "on" : ""} ${burst ? "burst" : ""}`}
            aria-label={`喜欢 ${likes}`}
            aria-pressed={liked}
            onClick={() => void like()}
          >
            <span className="pa-ic like-ic">
              <span className="lk-ring" aria-hidden="true" />
              <span className="lk-bits" aria-hidden="true">
                <i />
                <i />
                <i />
                <i />
                <i />
                <i />
                <i />
                <i />
              </span>
              <Ico n="heart" c="lk-o" />
              <Ico n="heartf" c="lk-f" />
            </span>
            <span className="n">
              <span className="n-in">{likes || ""}</span>
            </span>
          </button>
          <button
            type="button"
            className={`pa pa-save ${saved ? "on" : ""}`}
            aria-label={saved ? "取消收藏" : "收藏"}
            aria-pressed={saved}
            onClick={() => void save()}
          >
            <span className="pa-ic">
              <Ico n={saved ? "bookmarkf" : "bookmark"} />
            </span>
            <span className="n">
              <span className="n-in" />
            </span>
          </button>
          <button
            type="button"
            className="pa pa-post-share"
            aria-label="分享"
            onClick={share}
          >
            <span className="pa-ic">
              <Ico n="share" />
            </span>
            <span className="n">
              <span className="n-in" />
            </span>
          </button>
        </footer>
      </div>
    </article>
  )
}

/** a reply in the 回复 tab: the post it answers (when still visible), the reply, the time */
export function ReplyItem({
  c,
  selfId,
}: {
  c: CommentPublic
  selfId?: string
}) {
  const nav = useNav()
  const post = useQuery({
    queryKey: pk.post(c.post_id),
    queryFn: async () =>
      (
        await ContentService.getPost({
          path: { post_id: c.post_id },
          throwOnError: true,
        })
      ).data,
    staleTime: 5 * 60_000,
    retry: false,
  })
  const p = post.data
  const who = p
    ? p.author_id === selfId || p.author_id === c.author_id
      ? "自己"
      : p.author_name
    : null
  const ctx = p
    ? `回复 ${who}：${p.body.replace(/\s+/g, " ").slice(0, 40)}`
    : post.isError
      ? "回复了一条帖子"
      : "回复"
  return (
    <button
      type="button"
      className="ri"
      onClick={() => void nav.push({ n: "post", id: c.post_id })}
    >
      <span className="ri-ctx">{ctx}</span>
      <span className="ri-text">
        <EmojiText text={c.body} />
      </span>
      <time>{fmtAgo(c.created_at)}</time>
    </button>
  )
}
