/* 帖子 (V9 post): the post in full, then its comments — mine first, then by time; replies fold under their
   comment and open in batches. The comment field sits in the dock; 回复 turns it into a reply, + adds one photo.
   A comment's author and the post's author can delete it; one with replies stays as 「该评论已删除」. */
import { type QueryClient, useQueryClient } from "@tanstack/react-query"
import {
  type ReactNode,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react"
import {
  type CommentCreate,
  type CommentPublic,
  ContentService,
  type MediaPublic,
  MediaService,
  type PostPublic,
} from "@/client"
import { MEDIA_PX, uploadMedia, useMediaUrl } from "../../api/base"
import { useMe } from "../../api/me"
import { Ico } from "../../core/icons"
import {
  Blank,
  Circle,
  Composer,
  ErrorBlank,
  errorText,
  Loading,
  NavBar,
  UpProg,
} from "../../core/kit"
import { openAlert, openContext, openMenu, toast } from "../../core/layers"
import { reduce } from "../../core/motion"
import { type Nav, type Route, useNav } from "../../core/nav"
import { clientId, fmtAgo, hm, toMs, uid } from "../../core/util"
import { STICKERS_KEY, saveSticker } from "../../stickers/api"
import { bigEmojiCount, type StickerMessage } from "../../stickers/catalog"
import { StickerPanel } from "../../stickers/StickerPanel"
import {
  BigEmoji,
  isBigEmoji,
  PostStickers,
  StickerPic,
  stickerOf,
} from "../../stickers/StickerView"
import {
  addComment,
  aiDeclared,
  cnt,
  confirmComment,
  knownPerson,
  notePerson,
  patchSent,
  personByHandle,
  removeComment,
  type TmpComment,
  toggleCommentLike,
  useChannels,
  useComments,
  usePost,
  useProfile,
  VIS,
  visOf,
} from "./api"
import { useLongPress } from "./bits"
import {
  AuthorAv,
  openAuthor,
  openLightbox,
  openPostMenu,
  PostActs,
  PostMedia,
  PostSupplyDemandBar,
  RichText,
} from "./PostRow"

/** the photo waiting in the comment field: shown from the device at once, uploaded in the background */
interface Att {
  key: string
  local: string
  id: string | null
  /** upload progress 0–1 */
  prog?: number
}
const discard = (id: string | null) => {
  if (id)
    void MediaService.discardMedia({ path: { media_id: id } }).catch(() => {})
}

const fullTime = (t: string) => {
  const x = new Date(toMs(t))
  return `${hm(x.getTime())} · ${x.getFullYear()}年${x.getMonth() + 1}月${x.getDate()}日`
}

interface ReplyTo {
  /** the top-level comment the reply goes under (one level of replies) */
  parent: string
  name: string
  handle: string | null
  /** replying to a reply: the text starts with @handle so the thread shows who it answers */
  mention: boolean
}

/** a commenter, as the comment names them (my own name from my account) */
function whoOf(
  c: CommentPublic,
  me: { id: string; name: string; handle: string },
) {
  if (me.id && c.author_id === me.id)
    return { name: me.name || "我", handle: me.handle || null }
  return {
    name: c.author_display_name || knownPerson(c.author_id)?.name || "用户",
    handle: c.author_handle ?? null,
  }
}

/** a reply that starts with @handle answers that person: shown as 回复 名字： */
const LEAD = /^@([a-z][a-z0-9_-]{2,31})\s+/

function ToWho({
  handle,
  nav,
  meId,
}: {
  handle: string
  nav: Nav
  meId: string
}) {
  /* usually someone in this thread; else their public profile */
  const known = personByHandle(handle)
  const prof = useProfile(known ? null : handle)
  const name = known?.name ?? prof.data?.display_name ?? `@${handle}`
  const id = known?.id ?? prof.data?.user_id ?? ""
  return (
    <span className="to">
      回复{" "}
      <button
        type="button"
        onClick={() => openAuthor(nav, { id, handle }, meId)}
      >
        {name}
      </button>
      ：
    </span>
  )
}

function CmtLike({ c }: { c: CommentPublic }) {
  const qc = useQueryClient()
  const [pop, setPop] = useState(false)
  return (
    <button
      type="button"
      className={`cmt-like ${c.liked ? "on" : ""} ${pop && c.liked ? "sv-pop" : ""}`}
      aria-pressed={c.liked}
      aria-label={`喜欢 ${c.like_count}`}
      onClick={() => {
        setPop(!c.liked && !reduce())
        void toggleCommentLike(qc, c)
      }}
    >
      <Ico n={c.liked ? "heartf" : "heart"} />
      <span className="n">{cnt(c.like_count)}</span>
    </button>
  )
}

function CmtMedia({ m }: { m: MediaPublic }) {
  const local = (m as { local?: string }).local
  const fetched = useMediaUrl(local ? null : m.id, MEDIA_PX.grid)
  const src = local ?? fetched
  return (
    <button
      type="button"
      className="cmt-media"
      data-media={m.id}
      aria-label="查看图片"
      onClick={(e) => openLightbox(e.currentTarget)}
    >
      {src ? <img src={src} alt="" /> : null}
    </button>
  )
}

function askDeleteCmt(c: CommentPublic, kids: number, qc: QueryClient) {
  openAlert(
    "删除这条评论？",
    kids ? "回复会保留，这条评论显示为「该评论已删除」。" : "删除后无法恢复。",
    [
      { label: "取消" },
      {
        label: "删除",
        style: "danger",
        onClick: async () => {
          if (await removeComment(qc, c)) toast("已删除")
        },
      },
    ],
  )
}

const retries = new Map<string, () => void>()

function Cmt({
  c,
  reply,
  thread,
  postAuthor,
  kids = 0,
  onReply,
  children,
}: {
  c: CommentPublic
  /** a reply inside a thread (smaller, no thread of its own) */
  reply?: boolean
  /** the thread's own author (a reply to them needs no 回复 X：) */
  thread?: string | null
  /** the post's author may delete any comment under it */
  postAuthor: string
  /** replies under this comment */
  kids?: number
  onReply: (to: ReplyTo) => void
  children?: ReactNode
}) {
  const nav = useNav()
  const me = useMe()
  const qc = useQueryClient()
  const who = whoOf(c, me)
  const lead = reply ? LEAD.exec(c.body) : null
  const to = lead && lead[1] !== thread ? lead[1] : null
  const body = lead ? c.body.slice(lead[0].length) : c.body
  const tmpState = (c as TmpComment)._state
  const cj = (c as { content_json?: Record<string, unknown> | null })
    .content_json
  const stk = stickerOf(cj)
  const mine = c.author_id === me.id
  const canDelete = !!me.id && (mine || postAuthor === me.id)
  const answer = () =>
    onReply({
      parent: c.parent_id ?? c.id,
      name: who.name,
      handle: who.handle,
      mention: !!reply && !mine,
    })
  const press = useLongPress((pt) => {
    if (c.deleted) return
    openContext(
      pt.x,
      pt.y,
      [
        { icon: "reply", label: "回复", onClick: answer },
        ...(stk?.kind === "media"
          ? [
              {
                icon: "heart" as const,
                label: "收藏",
                onClick: () =>
                  void saveSticker(stk.mediaId).then(
                    () => {
                      void qc.invalidateQueries({ queryKey: STICKERS_KEY })
                      toast("已添加到表情收藏")
                    },
                    (e: Error) => toast(e.message),
                  ),
              },
            ]
          : []),
        ...(stk
          ? []
          : [
              {
                icon: "copy" as const,
                label: "复制",
                onClick: () =>
                  void navigator.clipboard?.writeText(c.body).then(
                    () => toast("已复制", "check"),
                    () => toast("复制失败"),
                  ),
              },
            ]),
        ...(mine
          ? []
          : [
              "sep" as const,
              {
                icon: "flag" as const,
                label: "举报",
                onClick: () =>
                  void nav.push({
                    n: "report",
                    p: { kind: "comment", id: c.id },
                  }),
              },
            ]),
        ...(canDelete
          ? [
              ...(mine ? ["sep" as const] : []),
              {
                icon: "trash" as const,
                label: "删除",
                danger: true,
                onClick: () => askDeleteCmt(c, kids, qc),
              },
            ]
          : []),
      ],
      { label: "评论" },
    )
  })
  if (c.deleted)
    return (
      <div className={`${reply ? "rp" : "cmt"} del`} data-cid={c.id}>
        <span className="cmt-av" aria-hidden="true">
          <span className={`av ${reply ? "xs" : "sm"} av-del`} />
        </span>
        <div className="cmt-main">
          <p className="cmt-text">该评论已删除</p>
          {children}
        </div>
      </div>
    )
  const author = () =>
    openAuthor(nav, { id: c.author_id, handle: who.handle }, me.id)
  return (
    <div
      className={`${reply ? "rp" : "cmt"}${tmpState ? ` cmt-tmp ${tmpState}` : ""}`}
      data-cid={c.id}
      {...(tmpState ? {} : press)}
    >
      <button
        type="button"
        className="cmt-av"
        tabIndex={-1}
        aria-label={who.name}
        onClick={author}
      >
        <AuthorAv
          userId={c.author_id}
          name={who.name}
          handle={who.handle}
          media={c.author_avatar_media_id ?? null}
          cls={reply ? "xs" : "sm"}
        />
      </button>
      <div className="cmt-main">
        <div className="cmt-meta">
          <button type="button" onClick={author}>
            {who.name}
          </button>
          <time dateTime={c.created_at}>{fmtAgo(c.created_at)}</time>
        </div>
        {stk || isBigEmoji(cj) ? (
          <div className="cmt-text cmt-stk">
            {to ? <ToWho handle={to} nav={nav} meId={me.id} /> : null}
            {stk ? (
              <StickerPic s={stk} label={body} />
            ) : (
              <BigEmoji text={body} />
            )}
          </div>
        ) : (
          <p className="cmt-text">
            {to ? <ToWho handle={to} nav={nav} meId={me.id} /> : null}
            <RichText text={body} />
          </p>
        )}
        {c.media?.[0] ? <CmtMedia m={c.media[0]} /> : null}
        {tmpState ? (
          <div className="cmt-acts">
            {tmpState === "failed" ? (
              <button
                type="button"
                className="ca cmt-retry"
                onClick={() => retries.get(c.id)?.()}
              >
                没发出去，点这里重试
              </button>
            ) : (
              <span className="ca">发送中…</span>
            )}
          </div>
        ) : (
          <div className="cmt-acts">
            <button type="button" className="ca" onClick={answer}>
              回复
            </button>
            {/* 12-12: long press is hard with a mouse (WeChat PC) and right click may be taken by the host, so
               my own comments show 删除 here too; the post's author still deletes others' from the menu */}
            {mine ? (
              <button
                type="button"
                className="ca"
                onClick={() => askDeleteCmt(c, kids, qc)}
              >
                删除
              </button>
            ) : null}
          </div>
        )}
        {children}
      </div>
      {tmpState ? null : <CmtLike c={c} />}
    </div>
  )
}

function Thread({
  c,
  postAuthor,
  replies,
  shown,
  setShown,
  onReply,
}: {
  c: CommentPublic
  postAuthor: string
  replies: CommentPublic[]
  /** replies on show; 0 when folded */
  shown: number
  setShown: (n: number) => void
  onReply: (to: ReplyTo) => void
}) {
  const ownerHandle = c.deleted ? null : (c.author_handle ?? null)
  const ref = useRef<HTMLDivElement>(null)
  /* keep the toggle where the finger is (V9 rerenderThread) */
  const keep = (n: number) => {
    const btn = ref.current?.querySelector<HTMLElement>(".rep-toggle")
    const sc = ref.current?.closest(".scroll")
    const t0 = btn?.getBoundingClientRect().top
    setShown(n)
    requestAnimationFrame(() => {
      const nb = ref.current?.querySelector<HTMLElement>(".rep-toggle")
      if (!nb || !sc || t0 == null) return
      const t1 = nb.getBoundingClientRect().top
      if (t1 < sc.getBoundingClientRect().top + 100) sc.scrollTop += t1 - t0
    })
  }
  const vis = Math.min(shown, replies.length)
  return (
    <div ref={ref} style={{ display: "contents" }}>
      <Cmt
        c={c}
        thread={ownerHandle}
        postAuthor={postAuthor}
        kids={replies.length}
        onReply={onReply}
      >
        {replies.length ? (
          <>
            <div className="replies" id={`rp-${c.id}`} hidden={!shown}>
              {shown
                ? replies
                    .slice(0, vis)
                    .map((x) => (
                      <Cmt
                        key={x.id}
                        c={x}
                        reply
                        thread={ownerHandle}
                        postAuthor={postAuthor}
                        onReply={onReply}
                      />
                    ))
                : null}
            </div>
            {!shown ? (
              <button
                type="button"
                className="rep-toggle"
                aria-expanded="false"
                aria-controls={`rp-${c.id}`}
                onClick={() => keep(3)}
              >
                <span className="rule" />
                展开 {replies.length} 条回复
                <Ico n="down" />
              </button>
            ) : vis < replies.length ? (
              <button
                type="button"
                className="rep-toggle"
                aria-controls={`rp-${c.id}`}
                onClick={() => keep(shown + 5)}
              >
                <span className="rule" />
                展开更多 {replies.length - vis} 条
                <Ico n="down" />
              </button>
            ) : (
              <button
                type="button"
                className="rep-toggle up"
                aria-expanded="true"
                aria-controls={`rp-${c.id}`}
                onClick={() => keep(0)}
              >
                <span className="rule" />
                收起
                <Ico n="down" />
              </button>
            )}
          </>
        ) : null}
      </Cmt>
    </div>
  )
}

const FIRST_DRAW = 8

function Comments({
  p,
  onReply,
  shown,
  setShown,
}: {
  p: PostPublic
  onReply: (to: ReplyTo) => void
  shown: Record<string, number>
  setShown: (id: string, n: number) => void
}) {
  const me = useMe()
  const q = useComments(p.id)
  /* the page (post, from the feed's copy) is drawn first; the comments follow in the next frames, the first
     FIRST_DRAW of a long thread before the rest, so neither the page push nor the first comments wait for
     drawing all of them (on a phone each comment costs several ms) */
  const [cap, setCap] = useState(0)
  const ready = !!q.data
  useEffect(() => {
    if (!ready) return
    let t = 0
    const f = requestAnimationFrame(() => {
      setCap(FIRST_DRAW)
      t = window.setTimeout(() => setCap(Number.POSITIVE_INFINITY), 60)
    })
    return () => {
      cancelAnimationFrame(f)
      window.clearTimeout(t)
    }
  }, [ready])
  if (q.isPending) return <Loading skel="list" />
  if (q.isError)
    return <ErrorBlank error={q.error} retry={() => void q.refetch()} />
  const all = q.data
  if (!all.length) return <p className="cmt-empty">还没有评论</p>
  const byTime = (a: CommentPublic, b: CommentPublic) =>
    toMs(a.created_at) - toMs(b.created_at)
  const kids = new Map<string, CommentPublic[]>()
  for (const c of all)
    if (c.parent_id) {
      const l = kids.get(c.parent_id)
      if (l) l.push(c)
      else kids.set(c.parent_id, [c])
    }
  const tops = all
    .filter((c) => !c.parent_id)
    .sort(
      (a, b) =>
        Number(b.author_id === me.id) - Number(a.author_id === me.id) ||
        byTime(a, b),
    )
  return (
    <>
      {tops.slice(0, cap).map((c) => (
        <Thread
          key={c.id}
          c={c}
          postAuthor={p.author_id}
          replies={(kids.get(c.id) ?? []).sort(byTime)}
          shown={shown[c.id] ?? 0}
          setShown={(n) => setShown(c.id, n)}
          onReply={onReply}
        />
      ))}
    </>
  )
}

export function PostScreen({ r }: { r: Route }) {
  const id = r.id ?? ""
  const nav = useNav()
  const qc = useQueryClient()
  const me = useMe()
  const q = usePost(id, qc)
  const p = q.data
  const chs = useChannels()
  const [reply, setReply] = useState<ReplyTo | null>(null)
  const [shown, setShownMap] = useState<Record<string, number>>({})
  const dock = useRef<HTMLDivElement>(null)
  const pending = useRef<{ body: string; key: string } | null>(null)
  const [att, setAtt] = useState<Att | null>(null)
  const attRef = useRef(att)
  attRef.current = att
  const fileIn = useRef<HTMLInputElement>(null)
  const sc = useRef<HTMLDivElement>(null)
  /* the comment field grows (reply line, photo, several lines of text): the last comment must still scroll
     clear of it on a short phone screen */
  const loaded = !!q.data
  useLayoutEffect(() => {
    const d = dock.current
    const s = sc.current
    if (!loaded || !d || !s) return
    const fit = () => {
      const room =
        s.getBoundingClientRect().bottom - d.getBoundingClientRect().top
      s.style.paddingBottom = `${Math.max(110, Math.ceil(room) + 16)}px`
    }
    fit()
    const ro = new ResizeObserver(fit)
    ro.observe(d)
    return () => ro.disconnect()
  }, [loaded])
  /* a photo picked but not sent is given back when the page closes */
  useEffect(
    () => () => {
      const a = attRef.current
      if (!a) return
      URL.revokeObjectURL(a.local)
      discard(a.id)
    },
    [],
  )
  const dropAtt = () => {
    const a = attRef.current
    if (!a) return
    URL.revokeObjectURL(a.local)
    discard(a.id)
    attRef.current = null
    setAtt(null)
  }
  const pickPhoto = (camera: boolean) => {
    const el = fileIn.current
    if (!el) return
    if (camera) el.setAttribute("capture", "environment")
    else el.removeAttribute("capture")
    el.value = ""
    el.click()
  }
  const onFile = async (f: File) => {
    dropAtt()
    const a: Att = { key: uid(), local: URL.createObjectURL(f), id: null }
    attRef.current = a
    setAtt(a)
    try {
      let shown = -1
      const mid = await uploadMedia(f, "COMMENT_IMAGE", {
        onProgress: (p) => {
          if (p < 1 && p - shown < 0.03) return
          shown = p
          if (attRef.current?.key === a.key)
            setAtt((cur) => (cur?.key === a.key ? { ...cur, prog: p } : cur))
        },
      })
      if (attRef.current?.key !== a.key) return discard(mid)
      const done = { ...a, id: mid }
      attRef.current = done
      setAtt(done)
    } catch (err) {
      if (attRef.current?.key === a.key) {
        URL.revokeObjectURL(a.local)
        attRef.current = null
        setAtt(null)
      }
      toast(errorText(err))
    }
  }
  const focusInput = () =>
    dock.current?.querySelector("textarea")?.focus({ preventScroll: true })

  useEffect(() => {
    if (!r.p?.focus) return
    const t = window.setTimeout(
      () =>
        dock.current?.querySelector("textarea")?.focus({ preventScroll: true }),
      reduce() ? 0 : 460,
    )
    return () => window.clearTimeout(t)
  }, [r.p?.focus])

  const flash = (cid: string) =>
    requestAnimationFrame(() =>
      requestAnimationFrame(() => {
        const n = dock.current
          ?.closest(".screen")
          ?.querySelector(`[data-cid="${cid}"]`)
        if (!n) return
        n.scrollIntoView({
          block: "nearest",
          behavior: reduce() ? "auto" : "smooth",
        })
        n.classList.add("flash")
      }),
    )

  const sendSticker = (m: StickerMessage) =>
    void send(m.content, m.content_json)
  const send = async (text: string, json?: Record<string, unknown>) => {
    if (!text) {
      toast("写几句文字再发送")
      return false
    }
    if (att && !att.id) {
      toast("图片还在上传，请稍等")
      return false
    }
    if (json && att) {
      toast("表情和图片请分开发")
      return false
    }
    const body =
      reply?.mention && reply.handle ? `@${reply.handle} ${text}` : text
    /* 1–3 emoji and nothing else show big, as in chat */
    const cjson =
      json ??
      (!att && body === text && bigEmojiCount(text)
        ? { type: "big_emoji" }
        : undefined)
    const sig = `${body}\u0000${att?.id ?? ""}`
    const key = pending.current?.body === sig ? pending.current.key : clientId()
    pending.current = null
    const parent = reply?.parent ?? null
    const media = att?.id ?? null
    /* optimistic: the comment shows at once (dimmed while it goes up), the composer clears; the server's copy
       replaces it, a failure leaves it in place with 重试 */
    const tmp: TmpComment = {
      id: `tmp:${key}`,
      post_id: id,
      author_id: me.id,
      parent_id: parent,
      body,
      created_at: new Date().toISOString(),
      like_count: 0,
      liked: false,
      author_display_name: me.name,
      author_handle: me.handle || null,
      author_avatar_media_id: me.avatarMediaId,
      media: att?.local
        ? [{ id: "tmp", local: att.local } as unknown as MediaPublic]
        : [],
      _state: "sending",
      ...(cjson ? { content_json: cjson } : {}),
    }
    notePerson({ id: me.id, name: me.name, handle: me.handle || null })
    addComment(qc, tmp)
    if (parent) setShownMap((m) => ({ ...m, [parent]: 999 }))
    const local = att?.local
    attRef.current = null
    setAtt(null)
    setReply(null)
    flash(tmp.id)
    const go = async () => {
      patchSent(qc, id, tmp.id, (x) => ({ ...x, _state: "sending" }))
      try {
        const c = (
          await ContentService.createComment({
            path: { post_id: id },
            body: {
              client_comment_id: key,
              body,
              parent_id: parent,
              media_id: media,
              ...(cjson ? { content_json: cjson } : {}),
            } as CommentCreate,
            throwOnError: true,
          })
        ).data
        retries.delete(tmp.id)
        confirmComment(qc, tmp.id, c)
        if (local) window.setTimeout(() => URL.revokeObjectURL(local), 30_000)
      } catch (e) {
        retries.set(tmp.id, () => void go())
        patchSent(qc, id, tmp.id, (x) => ({ ...x, _state: "failed" }))
        toast(`评论没发出去：${errorText(e)}`)
      }
    }
    void go()
    return true
  }

  if (!id || (!p && !q.isPending && !q.isError))
    return (
      <>
        <NavBar t="帖子" />
        <div className="scroll">
          <Blank title="帖子不存在">可能已被删除，或作者调整了可见范围。</Blank>
        </div>
      </>
    )
  if (!p)
    return (
      <>
        <NavBar t="帖子" />
        <div className="scroll">
          {q.isError ? (
            <ErrorBlank error={q.error} retry={() => void q.refetch()} />
          ) : (
            <Loading skel="post" />
          )}
        </div>
      </>
    )

  const mine = p.author_id === me.id
  const ch = p.channel_id
    ? chs.data?.find((c) => c.id === p.channel_id)
    : undefined
  const vis = visOf(p.visibility)
  const author = () =>
    openAuthor(nav, { id: p.author_id, handle: p.author_handle }, me.id)
  const sub = [
    p.author_handle ? `@${p.author_handle}` : "",
    mine ? me.institution : (p.author_institution ?? ""),
  ]
    .filter(Boolean)
    .join(" · ")
  return (
    <>
      <NavBar
        t="帖子"
        right={
          <Circle
            icon="more"
            label="更多"
            menu
            onClick={(el) => openPostMenu(el, p, nav, qc, me.id)}
          />
        }
      />
      <div className="scroll post-scroll" ref={sc}>
        <article className="pd" data-pid={p.id}>
          <header className="pd-head">
            <button type="button" className="pcell" onClick={author}>
              <AuthorAv
                userId={p.author_id}
                name={p.author_name}
                handle={p.author_handle}
                media={p.author_avatar_media_id ?? null}
              />
              <span className="nm">
                <b>{p.author_name}</b>
                {sub ? <small>{sub}</small> : null}
              </span>
            </button>
          </header>
          <div className="pd-text">
            <RichText text={p.body} topics={p.topics} />
          </div>
          <PostStickers p={p} big />
          <PostMedia p={p} big />
          <PostSupplyDemandBar p={p} />
          <p className="pd-time">
            {fullTime(p.created_at)}
            {ch ? (
              <>
                {" · "}
                <button
                  type="button"
                  className="post-ch"
                  onClick={() => void nav.push({ n: "channel", id: ch.id })}
                >
                  {ch.name}
                </button>
              </>
            ) : null}
            {vis !== "PUBLIC" ? ` · ${VIS[vis].label}` : ""}
            {aiDeclared(p) ? (
              <>
                {" · "}
                <span className="vis ai-tag">
                  <Ico n="spark" />
                  AI 生成
                </span>
              </>
            ) : null}
          </p>
          <PostActs
            p={p}
            onComment={() => {
              setReply(null)
              focusInput()
            }}
          />
        </article>
        <section className="cmts" aria-label="评论">
          <Comments
            p={p}
            shown={shown}
            setShown={(cid, n) => setShownMap((m) => ({ ...m, [cid]: n }))}
            onReply={(to) => {
              setReply(to)
              focusInput()
            }}
          />
        </section>
      </div>
      <div className="dock cdock" ref={dock}>
        <Composer
          placeholder={reply ? "写下你的回复" : "发表评论"}
          label={reply ? "写下你的回复" : "发表评论"}
          max={500}
          replyTo={reply ? `回复 ${reply.name}` : undefined}
          onClearReply={() => setReply(null)}
          onSend={(t) => send(t)}
          panel={(c) => (
            <StickerPanel onSend={sendSticker} onEmoji={c.insert} />
          )}
          canSendEmpty={!!att}
          plusLabel="添加照片"
          onPlus={(el) =>
            openMenu(
              el,
              [
                {
                  icon: "image",
                  label: "照片",
                  onClick: () => pickPhoto(false),
                },
                {
                  icon: "camera",
                  label: "拍摄",
                  onClick: () => pickPhoto(true),
                },
              ],
              { label: "添加到评论" },
            )
          }
          attachments={
            att ? (
              <div className={`cx-thumb ${att.id ? "" : "busy"}`}>
                <img src={att.local} alt="" />
                {att.id ? null : <UpProg prog={att.prog} />}
                <button
                  type="button"
                  className="cp-x"
                  aria-label="移除图片"
                  onClick={dropAtt}
                >
                  <Ico n="close" />
                </button>
              </div>
            ) : undefined
          }
        />
        <input
          ref={fileIn}
          type="file"
          accept="image/png,image/jpeg,image/webp"
          hidden
          onChange={(e) => {
            const f = e.currentTarget.files?.[0]
            if (f) void onFile(f)
          }}
        />
      </div>
    </>
  )
}
