/* A post in a list (V9 postRow): avatar column + content column — name, time, channel, visibility; the text
   (#topics and @handles are links), images, and the action bar (comment, like, save, share). Also the post menu,
   the delete flow, sharing and the image lightbox, which the detail page uses too. */
import {
  type QueryClient,
  type UseInfiniteQueryResult,
  useQueryClient,
} from "@tanstack/react-query"
import {
  type ReactNode,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react"
import { FollowsService, type MediaPublic, type PostPublic } from "@/client"
import { MEDIA_PX, useMediaUrl } from "../../api/base"
import { useMe } from "../../api/me"
import { Ico } from "../../core/icons"
import { Av, ErrorBlank, Loading } from "../../core/kit"
import {
  closeLayer,
  openAlert,
  openLayer,
  openMenu,
  registerLayerCtl,
  toast,
} from "../../core/layers"
import { phoneRect, reduce } from "../../core/motion"
import { type Nav, useNav } from "../../core/nav"
import { fmtAgo } from "../../core/util"
import { emojiNodes } from "../../stickers/EmojiText"
import { PostStickers } from "../../stickers/StickerView"
import { errText, openMutualDm } from "../contacts/people"
import { openShare } from "../msgs/share"
import { send as sendToTiro } from "../tiros/runs"
import {
  aiDeclared,
  type Ch,
  cnt,
  flat,
  forgetPost,
  isLong,
  isPinned,
  type Pages,
  pinInChannel,
  postLink,
  prefetchComments,
  removeFromChannel,
  removePost,
  toggleLike,
  toggleSave,
  useChannels,
  useProfile,
  VIS,
  visOf,
  watchRow,
} from "./api"

/* ---------------- rich text ---------------- */
const TOKEN =
  /(?<![\p{L}\p{N}_])#([\p{L}\p{N}_]{1,40})|(?<![A-Za-z0-9_.@-])@([a-z][a-z0-9_-]{2,31})(?![a-z0-9_-])/gu

/** line breaks, and emoji of ours drawn with our emoji art (stickers/EmojiText.tsx) */
function lines(s: string, key: string): ReactNode[] {
  const parts = s.split("\n")
  return parts.flatMap((t, i) => {
    const e = emojiNodes(t, `${key}-${i}e`)
    const run = typeof e === "string" ? [e] : e
    return i ? [<br key={`${key}-${i}`} />, ...run] : run
  })
}

/** #topic and @handle become links; `topics` (from the server) limits which #words count as topics */
export function RichText({
  text,
  topics,
}: {
  text: string
  topics?: string[]
}) {
  const nav = useNav()
  const out: ReactNode[] = []
  let last = 0
  for (const m of text.matchAll(TOKEN)) {
    const at = m.index ?? 0
    const slug = m[1]?.toLowerCase()
    if (slug && topics && !topics.includes(slug)) continue
    if (at > last) out.push(...lines(text.slice(last, at), `t${at}`))
    if (slug)
      out.push(
        <button
          type="button"
          className="topic"
          key={`h${at}`}
          onClick={(e) => {
            e.stopPropagation()
            void nav.push({ n: "topic", id: slug })
          }}
        >
          #{m[1]}
        </button>,
      )
    else
      out.push(
        <button
          type="button"
          className="mention"
          key={`m${at}`}
          onClick={(e) => {
            e.stopPropagation()
            void nav.push({ n: "person", id: m[2] })
          }}
        >
          @{m[2]}
        </button>,
      )
    last = at + m[0].length
  }
  if (last < text.length) out.push(...lines(text.slice(last), "end"))
  return <>{out}</>
}

/* ---------------- people ---------------- */
/** an author's avatar: my own photo, or the photo on their public profile */
export function AuthorAv({
  userId,
  name,
  handle,
  media,
  cls = "",
}: {
  userId: string
  name: string
  handle?: string | null
  /** avatar media id when the caller already has it (null: they have none); leave out to look it up */
  media?: string | null
  cls?: string
}) {
  const me = useMe()
  const self = !!me.id && userId === me.id
  const known = media !== undefined
  const prof = useProfile(self || known ? null : handle)
  const src = useMediaUrl(
    self ? null : known ? media : prof.data?.avatar_media_id,
    MEDIA_PX.avatar,
  )
  return (
    <Av
      name={name}
      id={userId}
      src={self ? me.avatarUrl : src}
      cls={cls}
      self={self}
    />
  )
}

export function openAuthor(
  nav: Nav,
  who: { id: string; handle?: string | null },
  meId: string,
) {
  if (who.id && who.id === meId) return void nav.push({ n: "me" })
  if (who.handle) return void nav.push({ n: "person", id: who.handle })
  void nav.push({ n: "person", p: { userId: who.id } })
}

/* ---------------- share, menu, delete ---------------- */
export function sharePost(p: PostPublic) {
  const t = p.body.replace(/\s+/g, " ").trim() || "[表情]"
  const link = postLink(p.id)
  openShare({
    kind: "post",
    id: p.id,
    title: `${p.author_name}：${t.slice(0, 28)}${t.length > 28 ? "…" : ""}`,
    ...(aiDeclared(p) ? { sub: "含 AI 生成内容", ai: true } : {}),
    link,
  })
}

function askDelete(p: PostPublic, nav: Nav, qc: QueryClient) {
  openAlert("删除这条帖子？", "评论会一起删除，无法恢复。", [
    { label: "取消" },
    {
      label: "删除",
      style: "danger",
      onClick: async () => {
        /* optimistic: leave the post page and drop it from the lists at once; it comes back if the delete fails */
        const cur = nav.cur()
        const done = removePost(qc, p)
        if (cur.n === "post" && cur.id === p.id) await nav.pop()
        if (!(await done)) return
        forgetPost(qc, p.id)
        toast("已删除")
      },
    },
  ])
}

export function openPostMenu(
  anchor: HTMLElement,
  p: PostPublic,
  nav: Nav,
  qc: QueryClient,
  meId: string,
  /** 社群频道页：管理员多出置顶、删帖 */
  mod?: Ch,
) {
  const share = {
    icon: "share" as const,
    label: "分享",
    onClick: () => sharePost(p),
  }
  const manage = mod?.can_manage && p.channel_id === mod.id ? mod : undefined
  const pinned = manage?.pinned_post_id === p.id
  const modItems = manage
    ? [
        {
          icon: "pin" as const,
          label: pinned ? "取消置顶" : "置顶",
          onClick: () => void pinInChannel(qc, manage, pinned ? null : p.id),
        },
        ...(p.author_id === meId
          ? []
          : [
              {
                icon: "trash" as const,
                label: "从频道删除",
                danger: true,
                onClick: () =>
                  openAlert("删除这条帖子？", "作者和所有人都不会再看到它。", [
                    { label: "取消" },
                    {
                      label: "删除",
                      style: "danger",
                      onClick: () => void removeFromChannel(qc, manage, p),
                    },
                  ]),
              },
            ]),
      ]
    : []
  openMenu(
    anchor,
    p.author_id === meId
      ? [
          share,
          ...modItems,
          "sep",
          {
            icon: "trash",
            label: "删除",
            danger: true,
            onClick: () => askDelete(p, nav, qc),
          },
        ]
      : [
          share,
          ...modItems,
          {
            icon: "person",
            label: "查看主页",
            onClick: () =>
              openAuthor(
                nav,
                { id: p.author_id, handle: p.author_handle },
                meId,
              ),
          },
          "sep",
          {
            icon: "flag",
            label: "举报",
            onClick: () =>
              void nav.push({ n: "report", p: { kind: "post", id: p.id } }),
          },
        ],
    { label: "帖子" },
  )
}

/* ---------------- images ---------------- */
/** height / width of images already seen, so a list lays out the same when it comes back */
const ratios = new Map<string, number>()
const clampR = (r: number) => Math.min(1.25, Math.max(0.5625, r))

function Lightbox({
  src,
  id,
  w,
  h,
  from,
}: {
  src: string
  /** media id: the full picture replaces the thumbnail once it is loaded */
  id?: string
  w: number
  h: number
  from: Element | null
}) {
  const full = useMediaUrl(id)
  const lb = useRef<HTMLDivElement>(null)
  const img = useRef<HTMLImageElement>(null)
  useLayoutEffect(() => {
    const el = lb.current
    const im = img.current
    const P = document.querySelector<HTMLElement>(".phone")
    if (!el || !im || !P) return
    const W = P.offsetWidth
    const H = P.offsetHeight
    const k = Math.min(W / w, (H - 120) / h)
    const to = { w: w * k, h: h * k, x: (W - w * k) / 2, y: (H - h * k) / 2 }
    Object.assign(im.style, {
      width: `${to.w}px`,
      height: `${to.h}px`,
      left: `${to.x}px`,
      top: `${to.y}px`,
    })
    const fr = from?.isConnected ? phoneRect(from) : null
    const tf = () =>
      fr
        ? `translate(${fr.x - to.x}px,${fr.y - to.y}px) scale(${fr.w / to.w},${fr.h / to.h})`
        : "scale(.96)"
    const d = reduce() ? 0 : 260
    const e = "cubic-bezier(.23,1,.32,1)"
    el.animate(
      [
        { backgroundColor: "rgba(0,0,0,0)" },
        { backgroundColor: "rgba(0,0,0,.92)" },
      ],
      {
        duration: d,
        fill: "forwards",
        easing: e,
      },
    )
    im.animate(
      [
        { transform: tf(), opacity: fr ? 1 : 0 },
        { transform: "none", opacity: 1 },
      ],
      { duration: d, easing: e },
    )
    registerLayerCtl({
      close: async () => {
        el.animate(
          [
            { backgroundColor: "rgba(0,0,0,.92)" },
            { backgroundColor: "rgba(0,0,0,0)" },
          ],
          {
            duration: d * 0.8,
            fill: "forwards",
          },
        )
        await im
          .animate([{ transform: "none" }, { transform: tf() }], {
            duration: d * 0.8,
            easing: e,
            fill: "forwards",
          })
          .finished.catch(() => {})
      },
      stop: () => {},
    })
  }, [from, w, h])
  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: Escape closes every layer (LayerHost); a tap anywhere closes the picture
    <div
      className="lb"
      role="dialog"
      aria-modal="true"
      aria-label="图片"
      ref={lb}
      onClick={() => void closeLayer()}
    >
      <img ref={img} src={full ?? src} alt="" />
      <button
        type="button"
        className="lb-x circle"
        aria-label="关闭"
        onClick={() => void closeLayer()}
      >
        <Ico n="close" />
      </button>
    </div>
  )
}

export function openLightbox(btn: HTMLElement) {
  const im = btn.querySelector("img")
  if (!im?.src || !im.naturalWidth) return
  openLayer(
    <Lightbox
      src={im.src}
      id={btn.dataset.media}
      w={im.naturalWidth}
      h={im.naturalHeight}
      from={im}
    />,
    "alert",
  )
}

function Pic({
  m,
  i,
  n,
  more,
}: {
  m: MediaPublic
  i: number
  n: number
  more: number
}) {
  const url = useMediaUrl(m.id, MEDIA_PX.grid)
  return (
    <button
      type="button"
      className="pm-i"
      data-media={m.id}
      aria-label={n > 1 ? `查看第 ${i + 1} 张图片` : "查看图片"}
      onClick={(e) => openLightbox(e.currentTarget)}
    >
      {url ? <img src={url} alt="" decoding="async" /> : null}
      {more ? <span className="more-n">+{more}</span> : null}
    </button>
  )
}

function One({ m, big }: { m: MediaPublic; big?: boolean }) {
  const url = useMediaUrl(m.id, MEDIA_PX.one)
  const [r, setR] = useState(() => ratios.get(m.id) ?? 0.75)
  return (
    <div
      className={`pm one ${big ? "big" : ""}`}
      style={{ aspectRatio: (1 / r).toFixed(4) }}
    >
      <button
        type="button"
        className="pm-i"
        data-media={m.id}
        aria-label="查看图片"
        onClick={(e) => openLightbox(e.currentTarget)}
      >
        {url ? (
          <img
            src={url}
            alt=""
            decoding="async"
            onLoad={(e) => {
              const im = e.currentTarget
              if (!im.naturalWidth) return
              const k = clampR(im.naturalHeight / im.naturalWidth)
              ratios.set(m.id, k)
              setR(k)
            }}
          />
        ) : null}
      </button>
    </div>
  )
}

export function PostMedia({ p, big }: { p: PostPublic; big?: boolean }) {
  const ms = p.media.filter((m) => m.mime_type.startsWith("image/"))
  if (!ms.length) return null
  if (ms.length === 1) return <One m={ms[0]} big={big} />
  return (
    <div className={`pm n${Math.min(ms.length, 4)} ${big ? "big" : ""}`}>
      {ms.slice(0, 4).map((m, i) => (
        <Pic
          key={m.id}
          m={m}
          i={i}
          n={ms.length}
          more={i === 3 && ms.length > 4 ? ms.length - 4 : 0}
        />
      ))}
    </div>
  )
}

/* ---------------- action bar ---------------- */
/** a count that rolls to its new value instead of jumping (V9 rollCount) */
function Roll({ text, up }: { text: string; up: boolean }) {
  const ref = useRef<HTMLSpanElement>(null)
  const prev = useRef(text)
  useLayoutEffect(() => {
    const n = ref.current
    const old = prev.current
    prev.current = text
    if (!n || old === text || reduce()) return
    for (const x of n.querySelectorAll(".n-in.out")) x.remove()
    const out = document.createElement("span")
    out.className = "n-in out"
    out.textContent = old
    n.append(out)
    const e = "cubic-bezier(.23,1,.32,1)"
    out
      .animate(
        [
          { transform: "translateY(0)", opacity: 1 },
          { transform: `translateY(${up ? -90 : 90}%)`, opacity: 0 },
        ],
        { duration: 240, easing: e, fill: "forwards" },
      )
      .finished.then(() => out.remove())
      .catch(() => out.remove())
    n.querySelector(".n-in:not(.out)")?.animate(
      [
        { transform: `translateY(${up ? 90 : -90}%)`, opacity: 0 },
        { transform: "translateY(0)", opacity: 1 },
      ],
      { duration: 240, easing: e },
    )
  }, [text, up])
  return (
    <span className="n" ref={ref}>
      <span className="n-in">{text}</span>
    </span>
  )
}

export function PostActs({
  p,
  onComment,
}: {
  p: PostPublic
  onComment?: () => void
}) {
  const nav = useNav()
  const qc = useQueryClient()
  const [likeFx, setLikeFx] = useState("")
  const [saveFx, setSaveFx] = useState("")
  const fx = likeFx === "burst" && !p.liked ? "" : likeFx
  return (
    <footer className="post-acts">
      <button
        type="button"
        className="pa pa-cmt-open"
        aria-label={`评论${p.comment_count ? ` ${p.comment_count}` : ""}`}
        onClick={() =>
          onComment
            ? onComment()
            : void nav.push({ n: "post", id: p.id, p: { focus: 1 } })
        }
      >
        <span className="pa-ic">
          <Ico n="reply" />
        </span>
        <Roll text={cnt(p.comment_count)} up />
      </button>
      <button
        type="button"
        className={`pa pa-like ${p.liked ? "on" : ""} ${fx}`}
        aria-label={`喜欢 ${p.like_count}`}
        aria-pressed={p.liked}
        onClick={() => {
          setLikeFx(reduce() ? "" : p.liked ? "unlike" : "burst")
          void toggleLike(qc, p)
        }}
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
        <Roll text={cnt(p.like_count)} up={p.liked} />
      </button>
      <button
        type="button"
        className={`pa pa-save ${p.bookmarked ? "on" : ""} ${saveFx}`}
        aria-label={p.bookmarked ? "取消收藏" : "收藏"}
        aria-pressed={p.bookmarked}
        onClick={async () => {
          setSaveFx(reduce() ? "" : p.bookmarked ? "sv-unpop" : "sv-pop")
          const on = await toggleSave(qc, p)
          if (on === true)
            toast("已收藏", "bookmarkf", {
              label: "查看收藏",
              onClick: () => {
                if (nav.cur().n !== "saved") void nav.push({ n: "saved" })
              },
            })
          else if (on === false) toast("已取消收藏", "bookmark")
        }}
      >
        <span className="pa-ic">
          <Ico n={p.bookmarked ? "bookmarkf" : "bookmark"} />
        </span>
        <span className="n">
          <span className="n-in" />
        </span>
      </button>
      <button
        type="button"
        className="pa pa-post-share"
        aria-label="分享"
        onClick={() => sharePost(p)}
      >
        <span className="pa-ic">
          <Ico n="share" />
        </span>
        <span className="n">
          <span className="n-in" />
        </span>
      </button>
    </footer>
  )
}

/* ---------------- the row ---------------- */
export function VisTag({ p }: { p: PostPublic }) {
  const vis = visOf(p.visibility)
  return (
    <>
      {vis !== "PUBLIC" ? (
        <>
          <span className="dot">·</span>
          <span className="vis">
            <Ico n={vis === "SELF" ? "lock" : "users"} />
            {VIS[vis].short}
          </span>
        </>
      ) : null}
      {aiDeclared(p) ? (
        <>
          <span className="dot">·</span>
          <span className="vis ai-tag">
            <Ico n="spark" />
            AI 生成
          </span>
        </>
      ) : null}
    </>
  )
}

interface PostSupplyDemand {
  seeking?: string[]
  offering?: string[]
  summary?: string
}

export function PostSupplyDemandBar({ p }: { p: PostPublic }) {
  const nav = useNav()
  const qc = useQueryClient()
  const me = useMe()
  const [busy, setBusy] = useState(false)
  const sd = (p as PostPublic & { supply_demand?: PostSupplyDemand | null })
    .supply_demand
  const seeking = sd?.seeking ?? []
  const offering = sd?.offering ?? []
  if (!seeking.length && !offering.length) return null
  const mine = !!me.id && p.author_id === me.id

  const connect = async (e: React.MouseEvent<HTMLButtonElement>) => {
    e.stopPropagation()
    if (busy) return
    if (mine) {
      const target = seeking.length ? seeking.join("、") : offering.join("、")
      nav.switchTab("tiros")
      void sendToTiro(qc, {
        session: null,
        text: `帮我找能对接这几个方向的人：${target}`,
      })
      return
    }
    setBusy(true)
    try {
      await FollowsService.follow({
        path: { user_id: p.author_id },
        throwOnError: true,
      })
      const c = await openMutualDm(qc, p.author_id)
      if (c.conversation_id) {
        toast("已关注作者并开启私信对接", "check")
        void nav.push({
          n: "chat",
          id: String(c.conversation_id),
          p: { kind: "dm", contactId: c.id },
        })
      }
    } catch (err) {
      toast(errText(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="post-sd">
      <div className="post-sd-tags">
        <span className="post-sd-badge">
          <Ico n="spark" /> 供需
        </span>
        {seeking.length ? (
          <span className="post-sd-line">
            在找：<b>{seeking.join(" · ")}</b>
          </span>
        ) : null}
        {offering.length ? (
          <span className="post-sd-line">
            可提供：<b>{offering.join(" · ")}</b>
          </span>
        ) : null}
      </div>
      <button
        type="button"
        className="btn tinted sm press post-sd-btn"
        disabled={busy}
        onClick={(e) => void connect(e)}
      >
        {mine ? "让 Tiro 找人" : busy ? "连接中…" : "我能对接"}
      </button>
    </div>
  )
}

export function PostRow({
  p,
  inChannel,
  mod,
}: {
  p: PostPublic
  inChannel?: string
  /** 社群频道页传频道：管理员的菜单多出置顶、删帖；置顶的帖子带标记 */
  mod?: Ch
}) {
  const nav = useNav()
  const qc = useQueryClient()
  const me = useMe()
  const chs = useChannels()
  const [open, setOpen] = useState(false)
  const ch =
    p.channel_id && p.channel_id !== inChannel
      ? chs.data?.find((c) => c.id === p.channel_id)
      : undefined
  const long = isLong(p.body)
  const author = () =>
    openAuthor(nav, { id: p.author_id, handle: p.author_handle }, me.id)
  const openPost = () => {
    if (nav.cur().n === "post" && nav.cur().id === p.id) return
    void nav.push({ n: "post", id: p.id })
  }
  const row = useRef<HTMLElement>(null)
  useEffect(() => {
    const el = row.current
    return el ? watchRow(qc, el, p) : undefined
  }, [qc, p])
  return (
    <article
      ref={row}
      className={`post ${long ? "long" : ""} ${open ? "open" : ""}`}
      data-pid={p.id}
      /* the comments start loading on finger down (or mouse over), not after the page has opened */
      onPointerDown={() => prefetchComments(qc, p.id)}
      onPointerEnter={(e) => {
        if (e.pointerType === "mouse") prefetchComments(qc, p.id)
      }}
    >
      <button
        type="button"
        className="post-av"
        tabIndex={-1}
        aria-label={p.author_name}
        onClick={author}
      >
        <AuthorAv
          userId={p.author_id}
          name={p.author_name}
          handle={p.author_handle}
          media={p.author_avatar_media_id ?? null}
        />
      </button>
      <div className="post-main">
        <header className="post-meta">
          <button type="button" className="post-name" onClick={author}>
            {p.author_name}
          </button>
          <span className="post-sub">
            <time dateTime={p.created_at}>{fmtAgo(p.created_at)}</time>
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
            <VisTag p={p} />
            {mod && isPinned(p) ? (
              <>
                <span className="dot">·</span>
                <span className="vis pin-tag">置顶</span>
              </>
            ) : null}
          </span>
          <button
            type="button"
            className="post-more"
            aria-label="更多"
            aria-haspopup="menu"
            onClick={(e) =>
              openPostMenu(e.currentTarget, p, nav, qc, me.id, mod)
            }
          >
            <Ico n="more" />
          </button>
        </header>
        {/* biome-ignore lint/a11y/useSemanticElements: rich text with its own #topic and @ buttons; an <a> cannot hold buttons */}
        <div
          className="post-text"
          role="link"
          tabIndex={0}
          onClick={openPost}
          onKeyDown={(e) => {
            if (e.key === "Enter" && e.target === e.currentTarget) openPost()
          }}
        >
          <RichText text={p.body} topics={p.topics} />
        </div>
        {long && !open ? (
          <button
            type="button"
            className="expand"
            onClick={() => setOpen(true)}
          >
            展开
          </button>
        ) : null}
        <PostStickers p={p} />
        <PostMedia p={p} />
        <PostSupplyDemandBar p={p} />
        <PostActs p={p} />
      </div>
    </article>
  )
}

/* ---------------- a list of posts with paging ---------------- */
interface Paged {
  hasNextPage: boolean
  isFetchingNextPage: boolean
  isFetchNextPageError: boolean
  fetchNextPage: () => Promise<unknown>
}

/** the end of a paged list: loads the next page as it comes near, or offers a retry */
export function MoreRow({ q }: { q: Paged }) {
  const end = useRef<HTMLDivElement>(null)
  const {
    hasNextPage,
    isFetchingNextPage,
    isFetchNextPageError,
    fetchNextPage,
  } = q
  useEffect(() => {
    const el = end.current
    if (!el || !hasNextPage || isFetchingNextPage || isFetchNextPageError)
      return
    const io = new IntersectionObserver(
      (es) => {
        if (es.some((x) => x.isIntersecting)) void fetchNextPage()
      },
      { root: el.closest(".scroll"), rootMargin: "0px 0px 600px 0px" },
    )
    io.observe(el)
    return () => io.disconnect()
  }, [hasNextPage, isFetchingNextPage, isFetchNextPageError, fetchNextPage])
  if (isFetchNextPageError)
    return (
      <div className="more-row">
        <button
          type="button"
          className="link"
          onClick={() => void fetchNextPage()}
        >
          没有加载出来，点这里重试
        </button>
      </div>
    )
  if (!hasNextPage) return null
  return (
    <div className="more-row" ref={end}>
      {isFetchingNextPage ? "正在加载…" : ""}
    </div>
  )
}

export function PostList({
  q,
  inChannel,
  mod,
  empty,
}: {
  q: UseInfiniteQueryResult<Pages>
  inChannel?: string
  mod?: Ch
  empty: ReactNode
}) {
  const posts = flat(q.data)
  if (q.isPending) return <Loading />
  if (q.isError && !posts.length)
    return <ErrorBlank error={q.error} retry={() => void q.refetch()} />
  if (!posts.length) return <>{empty}</>
  return (
    <>
      {posts.map((p) => (
        <PostRow key={p.id} p={p} inChannel={inChannel} mod={mod} />
      ))}
      <MoreRow q={q} />
    </>
  )
}
