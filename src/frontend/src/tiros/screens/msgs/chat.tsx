/* 聊天 (V9 SCREENS.chat). Three kinds share one page:
   group  — room messages, live events (SSE, reconnecting from the last event), read cursor, @Tiros result cards
   dm     — a contact's conversation: polling and a read cursor
   conn   — a matching chat: the opening message first; the asker can send nothing more until the other replies
   Messages start under the toolbar and open at the latest one; a reader further up gets a 新消息 pill instead
   of being moved. Press and hold (or right-click) a message for 回复 · 复制 · 撤回/删除 · 举报. */
import {
  type QueryClient,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import {
  type CSSProperties,
  Fragment,
  type ReactNode,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react"
import {
  type ConnectionChat,
  type ConnectionPublic,
  type DirectMessagePublic,
  MarketplaceService,
  MediaService,
  type MessageAttachmentPublic,
  type MessagePublic,
  MessagingService,
  type RoomPublic,
} from "@/client"
import {
  authFetch,
  downloadMedia,
  MEDIA_PX,
  readEvents,
  type SseEvent,
  uploadMedia,
  useMediaUrl,
} from "../../api/base"
import { useMe } from "../../api/me"
import { Ico } from "../../core/icons"
import {
  Av,
  Blank,
  Circle,
  Composer,
  Hdr,
  Loading,
  type MentionOption,
} from "../../core/kit"
import { type MenuItem, openMenu, toast } from "../../core/layers"
import { reduce } from "../../core/motion"
import { type Nav, type Route, routeKey, useNav } from "../../core/nav"
import {
  clientId,
  dayLabel,
  fmtSize,
  fmtTime,
  hm,
  startOfDay,
} from "../../core/util"
import { STICKERS_KEY, saveSticker } from "../../stickers/api"
import { bigEmojiCount, type StickerMessage } from "../../stickers/catalog"
import { StickerPanel } from "../../stickers/StickerPanel"
import {
  BigEmoji,
  isBigEmoji,
  StickerPic,
  type StickerRef,
  stickerOf,
} from "../../stickers/StickerView"
import {
  chatKey,
  connChatQuery,
  httpStatus,
  isAdmin,
  K,
  markConnRead,
  ms,
  msgErr,
  parseShare,
  patchDmSetting,
  patchGroupCache,
  patchMySetting,
  peerOf,
  roomQuery,
  routeOfLink,
  type ShareInfo,
  sharePreview,
  useConnections,
  useContacts,
  useDirectory,
  useDms,
  useGroup,
  useGroups,
  useLocal,
} from "./data"
import { AnnounceBanner, NoticeCard, useAtAllOption } from "./org"
import { pickFile } from "./qr"
import {
  DmReceipt,
  GroupReceipt,
  useOnScreen,
  useRoomReceipts,
} from "./receipts"
import { isSummaryAsk, SummaryCard, summaryToast } from "./summary"
import { holdProps, justHeld, Linked, MAv, openViewer } from "./ui"

/* ---------------- one shape for the three kinds of message ---------------- */
interface Msg {
  id: string
  seq: number
  sender: string
  text: string
  json?: Record<string, unknown> | null
  at: number
  replyTo?: string | null
  /** the quoted message as the server describes it (direct chats) */
  quote?: { sender: string; name: string; text: string; recalled: boolean }
  deleted?: boolean
  hidden?: boolean
  att?: MessageAttachmentPublic[]
  pending?: Pending
  kind?: string
  /** 私聊: whether the other person has read my message; null when receipts are off */
  read?: boolean | null
}
interface Who {
  name: string
  handle?: string | null
  media?: string | null
}
interface Page<T> {
  items: T[]
  hasMore: boolean
}

/** a newer page merged into what is loaded; a page that does not reach it starts over */
function mergeNewer<T extends { id: string; seq: number }>(
  old: Page<T> | undefined,
  items: T[],
  hasMore: boolean,
): Page<T> {
  if (!old?.items.length) return { items, hasMore }
  const newestOld = old.items[old.items.length - 1].seq
  if (items.length && items[0].seq > newestOld + 1 && hasMore)
    return { items, hasMore: true }
  const byId = new Map(old.items.map((m) => [m.id, m]))
  for (const m of items) byId.set(m.id, m)
  return {
    items: [...byId.values()].sort((a, b) => a.seq - b.seq),
    hasMore: old.hasMore,
  }
}
function mergeOlder<T extends { id: string; seq: number }>(
  old: Page<T> | undefined,
  items: T[],
  hasMore: boolean,
): Page<T> {
  const byId = new Map((old?.items ?? []).map((m) => [m.id, m]))
  for (const m of items) if (!byId.has(m.id)) byId.set(m.id, m)
  return { items: [...byId.values()].sort((a, b) => a.seq - b.seq), hasMore }
}

/* ---------------- files waiting to be sent (kept across visits to the chat) ---------------- */
interface Pending {
  id: string
  /** absent for a text message */
  file?: File
  name: string
  size: number
  kind: "image" | "video" | "file" | "text"
  /** a text message shown at once and sent in the background (the id doubles as client_message_id, so 重试 is idempotent) */
  text?: string
  /** content_json of a text message: a sticker or big emoji (stickers/catalog.ts) */
  json?: Record<string, unknown>
  replyTo?: string | null
  thumb?: string
  status: "sending" | "failed"
  /** upload progress 0–1 while the file goes up */
  prog?: number
  at: number
  mediaId?: string
  messageId?: string
  version?: number
}
const pendings = new Map<string, Pending[]>()
let pendingVer = 0
const pendingSubs = new Set<() => void>()
function setPending(key: string, f: (l: Pending[]) => Pending[]) {
  pendings.set(key, f(pendings.get(key) ?? []))
  pendingVer++
  for (const s of pendingSubs) s()
}
function usePending(key: string): Pending[] {
  useSyncExternalStore(
    (f) => {
      pendingSubs.add(f)
      return () => {
        pendingSubs.delete(f)
      }
    },
    () => pendingVer,
  )
  return pendings.get(key) ?? []
}

/** upload → message → bind; each step is kept, so 重试 resumes where it failed */
async function sendFile(
  key: string,
  p: Pending,
  post: (content: string) => Promise<{ id: string; version: number }>,
  done: () => void,
) {
  let cur: Pending = { ...p, status: "sending" }
  const put = (x: Pending) =>
    setPending(key, (l) => l.map((y) => (y.id === x.id ? x : y)))
  put(cur)
  try {
    if (!cur.mediaId) {
      let shown = -1
      const mediaId = await uploadMedia(
        cur.file as File,
        "MESSAGE_ATTACHMENT",
        {
          onProgress: (f) => {
            if (f < 1 && f - shown < 0.03) return
            shown = f
            cur = { ...cur, prog: f }
            put(cur)
          },
        },
      )
      cur = { ...cur, mediaId, prog: undefined }
      put(cur)
    }
    if (!cur.messageId) {
      const m = await post(`附件：${cur.name}`)
      cur = { ...cur, messageId: m.id, version: m.version }
      put(cur)
    }
    await MediaService.bindMessageMedia({
      path: { message_id: String(cur.messageId) },
      headers: { "if-match": `"${cur.version ?? 1}"` },
      body: { media_ids: [String(cur.mediaId)] },
    })
    setPending(key, (l) => l.filter((y) => y.id !== cur.id))
    if (cur.thumb)
      window.setTimeout(() => URL.revokeObjectURL(String(cur.thumb)), 30_000)
    done()
  } catch (e) {
    put({ ...cur, status: "failed", prog: undefined })
    toast(msgErr(e))
  }
}
function newPending(file: File): Pending {
  const kind = file.type.startsWith("image/")
    ? "image"
    : file.type.startsWith("video/")
      ? "video"
      : "file"
  return {
    id: clientId(),
    file,
    name: file.name,
    size: file.size,
    kind,
    thumb: kind === "image" ? URL.createObjectURL(file) : undefined,
    status: "sending",
    at: Date.now(),
  }
}

/** text messages of one chat go out one after another, so they keep the order they were typed in */
const textChain = new Map<string, Promise<unknown>>()
/** a text message: shown at once as a pending bubble, sent in the background; failure leaves it with 重试 */
function sendText(
  key: string,
  p: Pending,
  post: (
    content: string,
    cid: string,
    replyTo?: string | null,
    json?: Record<string, unknown>,
  ) => Promise<unknown>,
) {
  const cur: Pending = { ...p, status: "sending" }
  if (pendings.get(key)?.some((x) => x.id === p.id))
    setPending(key, (l) => l.map((y) => (y.id === p.id ? cur : y)))
  else setPending(key, (l) => [...l, cur])
  const run = (textChain.get(key) ?? Promise.resolve()).then(async () => {
    try {
      await post(String(cur.text), cur.id, cur.replyTo, cur.json)
      setPending(key, (l) => l.filter((y) => y.id !== cur.id))
    } catch (e) {
      setPending(key, (l) =>
        l.map((y) => (y.id === cur.id ? { ...cur, status: "failed" } : y)),
      )
      toast(msgErr(e))
    }
  })
  textChain.set(key, run)
}
function newTextPending(
  text: string,
  replyTo?: string | null,
  json?: Record<string, unknown>,
): Pending {
  /* 1–3 emoji and nothing else are shown big */
  const j = json ?? (bigEmojiCount(text) ? { type: "big_emoji" } : undefined)
  return {
    id: clientId(),
    name: "",
    size: 0,
    kind: "text",
    text,
    json: j,
    replyTo: replyTo ?? null,
    status: "sending",
    at: Date.now(),
  }
}

/* ---------------- live room events: one stream while the chat is open, reconnecting when it ends ---------------- */
const lastEventOf = new Map<string, number>()
const wait = (t: number, signal: AbortSignal) =>
  new Promise<void>((res) => {
    const id = window.setTimeout(res, t)
    signal.addEventListener(
      "abort",
      () => {
        window.clearTimeout(id)
        res()
      },
      { once: true },
    )
  })
/** the server ends idle streams and caps how many one person may hold; on every end we catch up and come back
    from the last event (or from the newest loaded message, which never skips a later event) */
function useRoomStream(
  roomId: string | null,
  startAfter: () => number,
  onEvent: (e: SseEvent) => void,
) {
  const cb = useRef(onEvent)
  cb.current = onEvent
  const after = useRef(startAfter)
  after.current = startAfter
  useEffect(() => {
    if (!roomId) return
    const ctl = new AbortController()
    void (async () => {
      let delay = 1000
      while (!ctl.signal.aborted) {
        const t0 = Date.now()
        let got = false
        const from = Math.max(lastEventOf.get(roomId) ?? 0, after.current())
        await readEvents(
          `/rooms/${roomId}/events${from ? `?after_seq=${from}` : ""}`,
          (e) => {
            got = true
            if (e.id)
              lastEventOf.set(
                roomId,
                Math.max(e.id, lastEventOf.get(roomId) ?? 0),
              )
            cb.current(e)
          },
          ctl.signal,
          { attempts: 1 },
        )
        if (ctl.signal.aborted) break
        cb.current({ id: null, event: "reconnect", data: null })
        delay =
          got || Date.now() - t0 > 60_000 ? 1000 : Math.min(delay * 2, 30_000)
        await wait(delay, ctl.signal)
      }
    })()
    return () => ctl.abort()
  }, [roomId])
}

/* ---------------- scrolling: open at the latest, keep the reader's place, 新消息 pill ---------------- */
function useChatScroll(
  route: Route,
  count: number,
  lastMine: boolean,
  firstId: string | undefined,
) {
  const nav = useNav()
  const ref = useRef<HTMLDivElement>(null)
  const near = useRef(true)
  const prev = useRef({
    count: 0,
    first: undefined as string | undefined,
    height: 0,
  })
  const [jump, setJump] = useState(false)
  const key = routeKey(route)
  /* closed (not just covered by another page): next time it opens at the latest message again */
  useEffect(
    () => () => {
      if (!nav.stack.some((x) => routeKey(x) === key)) nav.forget(route)
    },
    [nav, key, route],
  )
  useLayoutEffect(() => {
    const sc = ref.current
    if (!sc) return
    const p = prev.current
    const added = count - p.count
    if (!p.count && count) {
      if (nav.pos[key] == null) sc.scrollTop = sc.scrollHeight
    } else if (p.first && firstId !== p.first && added > 0) {
      sc.scrollTop += sc.scrollHeight - p.height
    } else if (added > 0) {
      if (near.current || lastMine)
        sc.scrollTo({
          top: sc.scrollHeight,
          behavior: reduce() ? "auto" : "smooth",
        })
      else setJump(true)
    }
    prev.current = { count, first: firstId, height: sc.scrollHeight }
  })
  const onScroll = () => {
    const sc = ref.current
    if (!sc) return
    near.current = sc.scrollHeight - sc.scrollTop - sc.clientHeight < 120
    if (near.current) setJump(false)
  }
  const toBottom = () => {
    const sc = ref.current
    sc?.scrollTo({
      top: sc.scrollHeight,
      behavior: reduce() ? "auto" : "smooth",
    })
    setJump(false)
  }
  return {
    ref,
    onScroll,
    jump,
    toBottom,
    nearTop: () => (ref.current?.scrollTop ?? 1e9) < 240,
  }
}

/* ---------------- message pieces ---------------- */
const QUOTE = {
  display: "block",
  fontSize: "var(--t-cap)",
  lineHeight: "16px",
  opacity: 0.75,
  paddingLeft: 8,
  borderLeft: "2px solid currentColor",
  margin: "2px 0 6px",
  whiteSpace: "nowrap",
  overflow: "hidden",
  textOverflow: "ellipsis",
  maxWidth: 220,
} as const

const SHARE_KIND = { post: "帖子", group: "群聊", profile: "个人主页" } as const

function openShared(nav: Nav, s: ShareInfo) {
  const r = routeOfLink(s.link)
  if (r) void nav.push(r)
  else if (s.kind === "post") void nav.push({ n: "post", id: s.id })
  else if (s.kind === "profile") void nav.push({ n: "person", id: s.id })
  else toast("这个邀请已失效")
}

async function openVideo(a: MessageAttachmentPublic) {
  try {
    const res = await authFetch(`/media/${a.id}`)
    if (!res.ok) throw new Error("文件已失效或没有权限查看")
    openViewer(URL.createObjectURL(await res.blob()), "video", a.filename)
  } catch (e) {
    toast(msgErr(e))
  }
}

function AttBody({
  a,
  dir,
  hold,
}: {
  a: MessageAttachmentPublic
  dir: string
  hold: ReturnType<typeof holdProps>
}) {
  const image = a.mime_type.startsWith("image/")
  const url = useMediaUrl(image ? a.id : null, MEDIA_PX.chat)
  if (image)
    return (
      <div className="msg-wrap">
        <button
          type="button"
          className={`msg ${dir} media`}
          aria-label={`图片 ${a.filename}`}
          {...hold}
          onClick={() => {
            if (!justHeld() && url) openViewer(url, "image", a.filename, a.id)
          }}
        >
          {url ? (
            <img src={url} alt={a.filename} />
          ) : (
            <div className="ph">
              <Ico n="image" />
            </div>
          )}
        </button>
      </div>
    )
  if (a.mime_type.startsWith("video/"))
    return (
      <div className="msg-wrap">
        <button
          type="button"
          className={`msg ${dir} media`}
          {...hold}
          onClick={() => !justHeld() && void openVideo(a)}
        >
          <div className="ph vid">
            <Ico n="film" />
            <small>{a.filename}</small>
          </div>
        </button>
      </div>
    )
  return (
    <button
      type="button"
      className={`msg ${dir} file`}
      {...hold}
      onClick={() => {
        if (!justHeld())
          downloadMedia(a.id, a.filename).catch((e) => toast(msgErr(e)))
      }}
    >
      <span className="fileic">
        <Ico n="file" />
      </span>
      <span>
        <b>{a.filename}</b>
        <small>{fmtSize(a.size_bytes)}</small>
      </span>
    </button>
  )
}

function PendingBody({
  p,
  onRetry,
}: {
  p: Pending
  onRetry: (p: Pending) => void
}) {
  return (
    <>
      <div className="msg-wrap">
        {p.status === "failed" ? (
          <button
            type="button"
            className="failed"
            aria-label="重新发送"
            onClick={() => onRetry(p)}
          >
            !
          </button>
        ) : (
          <span className="dots">
            <i />
            <i />
            <i />
            <span className="sr">正在发送</span>
          </span>
        )}
        {p.kind === "text" && stickerOf(p.json) ? (
          <div className={`msg-stk ${p.status === "sending" ? "sending" : ""}`}>
            <StickerPic
              s={stickerOf(p.json) as StickerRef}
              label={String(p.text)}
            />
          </div>
        ) : p.kind === "text" && isBigEmoji(p.json) ? (
          <div className={`msg-stk ${p.status === "sending" ? "sending" : ""}`}>
            <BigEmoji text={String(p.text)} />
          </div>
        ) : p.kind === "text" ? (
          <div className={`msg out ${p.status === "sending" ? "sending" : ""}`}>
            {p.text}
          </div>
        ) : (
          <div
            className={`msg out ${p.kind === "file" ? "file" : "media"} ${p.status === "sending" ? "sending" : ""}`}
          >
            {p.status === "sending" && p.prog != null && p.prog < 1 ? (
              <span
                className="msg-prog"
                role="progressbar"
                aria-label="上传进度"
                aria-valuenow={Math.round(p.prog * 100)}
                style={{ "--p": Math.max(0.02, p.prog) } as CSSProperties}
              >
                <svg viewBox="0 0 36 36" aria-hidden="true">
                  <circle cx="18" cy="18" r="15.5" />
                  <circle cx="18" cy="18" r="15.5" pathLength="1" />
                </svg>
                <b>{Math.round(p.prog * 100)}%</b>
              </span>
            ) : null}
            {p.kind === "image" ? (
              p.thumb ? (
                <img src={p.thumb} alt={p.name} />
              ) : (
                <div className="ph">
                  <Ico n="image" />
                </div>
              )
            ) : p.kind === "video" ? (
              <div className="ph vid">
                <Ico n="film" />
                <small>{p.name}</small>
              </div>
            ) : (
              <>
                <span className="fileic">
                  <Ico n="file" />
                </span>
                <span>
                  <b>{p.name}</b>
                  <small>{fmtSize(p.size)}</small>
                </span>
              </>
            )}
          </div>
        )}
      </div>
      {p.status === "failed" ? (
        <div className="msg-state">未发送，点 ! 重试</div>
      ) : null}
    </>
  )
}

/** long-press 收藏: a user sticker as is, or a picture made into your own sticker */
function favoriteItems(m: Msg, saved: () => unknown): MenuItem[] {
  const stk = stickerOf(m.json)
  const mediaId =
    stk?.kind === "media"
      ? stk.mediaId
      : !stk && m.att?.length === 1 && m.att[0].mime_type.startsWith("image/")
        ? m.att[0].id
        : null
  if (!mediaId) return []
  return [
    {
      icon: "heart",
      label: stk ? "收藏" : "添加到表情",
      onClick: () =>
        void saveSticker(mediaId).then(
          () => {
            saved()
            toast("已添加到表情收藏")
          },
          (e: Error) => toast(e.message),
        ),
    },
  ]
}

interface LineProps {
  m: Msg
  first: boolean
  out: boolean
  group: boolean
  who: Who
  quote: ReactNode
  menu: () => MenuItem[]
  onRetry: (p: Pending) => void
  /** 已读 / 未读 / n 人已读 under your latest message */
  receipt?: ReactNode
}
function Line({
  m,
  first,
  out,
  group,
  who,
  quote,
  menu,
  onRetry,
  receipt,
}: LineProps) {
  const nav = useNav()
  const me = useMe()
  const dir = out ? "out" : "in"
  const tm = <span className="tm">{hm(m.at)}</span>
  const hold = holdProps(menu, { label: "消息" })
  const share = m.pending ? null : parseShare(m.text, m.json)
  const att = m.att ?? []
  const autoText = att.length === 1 && m.text === `附件：${att[0].filename}`
  let body: ReactNode
  let after: ReactNode = null
  const stk = m.pending || m.deleted || m.hidden ? null : stickerOf(m.json)
  if (m.pending) body = <PendingBody p={m.pending} onRetry={onRetry} />
  else if (stk || (isBigEmoji(m.json) && !m.deleted && !m.hidden)) {
    body = (
      <div className={`msg-stk ${dir}`} {...hold}>
        {quote}
        {stk ? (
          <StickerPic s={stk} label={m.text} />
        ) : (
          <BigEmoji text={m.text} />
        )}
        {tm}
      </div>
    )
  } else if (share) {
    body = (
      <button
        type="button"
        className={`msg ${dir} share-card`}
        {...hold}
        onClick={() => {
          if (!justHeld()) openShared(nav, share)
        }}
      >
        <span className="sc-k">{SHARE_KIND[share.kind]}</span>
        <b>{share.title}</b>
        {share.sub ? <small>{share.sub}</small> : null}
        {share.note ? null : tm}
      </button>
    )
    if (share.note)
      after = (
        <div className={`msg ${dir}`} style={{ marginTop: 4 }} {...hold}>
          {share.note}
          {tm}
        </div>
      )
  } else if (att.length) {
    body = att.map((a) => <AttBody key={a.id} a={a} dir={dir} hold={hold} />)
    if (m.text && !autoText)
      after = (
        <div className={`msg ${dir}`} style={{ marginTop: 4 }} {...hold}>
          <Linked text={m.text} nav={nav} />
          {tm}
        </div>
      )
  } else
    body = (
      <div className={`msg ${dir}`} {...hold}>
        {quote}
        <Linked text={m.text} nav={nav} />
        {tm}
      </div>
    )
  const person = () =>
    void nav.push(
      who.handle
        ? { n: "person", id: who.handle }
        : { n: "person", p: { userId: m.sender } },
    )
  const avatar = !first ? (
    <span className="m-av gap" aria-hidden="true" />
  ) : out ? (
    <button
      type="button"
      className="m-av"
      aria-label="我的资料"
      tabIndex={-1}
      onClick={() => void nav.push({ n: "me" })}
    >
      <Av name={me.name} self src={me.avatarUrl} cls="sm" />
    </button>
  ) : (
    <button
      type="button"
      className="m-av"
      aria-label={who.name}
      tabIndex={-1}
      onClick={person}
    >
      <MAv name={who.name} id={m.sender} media={who.media} cls="sm" />
    </button>
  )
  return (
    <div className={`mline ${dir} ${first ? "first" : ""}`}>
      {avatar}
      <div className="m-col">
        {group && !out && first ? (
          <div className="snd-above">{who.name}</div>
        ) : null}
        {body}
        {after}
        {receipt}
      </div>
    </div>
  )
}

/** @Tiro, or the old spelling @Tiros; CJK may follow directly (same pattern as the server) */
const MENTION = /@tiros?(?![a-z0-9_])/i
/** Tiro's reply to an @Tiro message is expected within this long; after it the waiting line goes */
const REPLY_WAIT_MS = 60_000
const TiroAv = () => (
  <span className="av sm tiros-av" role="img" aria-label="Tiro">
    <Ico n="star4" />
  </span>
)
function TiroLine({ children }: { children: ReactNode }) {
  return (
    <div className="mline in first">
      <span className="m-av">
        <TiroAv />
      </span>
      <div className="m-col">
        <div className="snd-above">
          Tiro<span className="ai-tag">AI 生成</span>
        </div>
        <div className="msg tiros">{children}</div>
      </div>
    </div>
  )
}
/** under a group message that asks @Tiro: the server says what it asks (mode). people → Tiro's find-people card
    (members with matching public tags); reply → 「Tiro 正在回复…」 until the TIROS_REPLY message arrives; summary → nothing */
function TirosCard({
  roomId,
  m,
  replied,
}: {
  roomId: string
  m: Msg
  replied: boolean
}) {
  const nav = useNav()
  const [, tick] = useState(0)
  const waiting = !replied && Date.now() - m.at < REPLY_WAIT_MS
  useEffect(() => {
    if (!waiting) return
    const t = window.setTimeout(
      () => tick((n) => n + 1),
      REPLY_WAIT_MS - (Date.now() - m.at) + 50,
    )
    return () => window.clearTimeout(t)
  }, [waiting, m.at])
  const q = useQuery({
    queryKey: K.tirosHit(m.id),
    staleTime: 5 * 60_000,
    retry: false,
    queryFn: async () =>
      (
        await MessagingService.getGroupTirosResult({
          path: { room_id: roomId, message_id: m.id },
        })
      ).data,
  })
  if (q.isError) return null
  const r = q.data
  const mode = r?.mode ?? "people"
  if (r && (mode === "summary" || (mode === "reply" && !waiting))) return null
  if (r && mode === "reply") return <TiroLine>Tiro 正在回复…</TiroLine>
  const asked = !!r && r.query.replace(MENTION, "").trim().length > 0
  const people = asked ? (r?.candidates ?? []) : []
  const tags = [...new Set(people.flatMap((c) => c.matched_tags))].slice(0, 6)
  return (
    <div className="mline in first">
      <span className="m-av">
        <span className="av sm tiros-av" role="img" aria-label="Tiro">
          <Ico n="star4" />
        </span>
      </span>
      <div className="m-col">
        <div className="snd-above">
          Tiro<span className="ai-tag">AI 生成</span>
        </div>
        <div className="msg tiros">
          {!r ? (
            <span className="dots">
              <span className="sr">Tiro 正在看</span>
              <i />
              <i />
              <i />
            </span>
          ) : (
            <>
              {!asked
                ? "说说想找会什么的人，比如「@Tiro 找会做海报的人」。"
                : people.length
                  ? `群里这几位公开了相关能力${r.total > people.length ? `（共 ${r.total} 位）` : ""}：`
                  : "群里暂时没有人公开这项能力。"}
              {people.length ? (
                <div className="mpills">
                  {people.map((c) => (
                    <button
                      type="button"
                      key={c.user_id}
                      className="mp press"
                      onClick={() =>
                        void nav.push({ n: "person", id: c.handle })
                      }
                    >
                      <Av name={c.display_name} id={c.user_id} cls="xs" />
                      {c.display_name}
                    </button>
                  ))}
                </div>
              ) : null}
              {tags.length ? (
                <div className="meta-tags" style={{ margin: "6px 0 2px" }}>
                  {tags.map((t) => (
                    <span className="mtag" key={t}>
                      {t}
                    </span>
                  ))}
                </div>
              ) : null}
              <span className="tm">{hm(m.at)}</span>
            </>
          )}
        </div>
      </div>
    </div>
  )
}

interface LinesProps {
  msgs: Msg[]
  meId: string
  group: boolean
  who: (uid: string) => Who
  menuFor: (m: Msg) => MenuItem[]
  after?: (m: Msg) => ReactNode
  /** drawn instead of the usual line (Tiros summaries) */
  special?: (m: Msg) => ReactNode
  onRetry: (p: Pending) => void
  join?: { text: string; at: number } | null
  /** the receipt for your latest message (nothing while it is still sending) */
  receipt?: (m: Msg) => ReactNode
}
function Lines({
  msgs,
  meId,
  group,
  who,
  menuFor,
  after,
  special,
  onRetry,
  join,
  receipt,
}: LinesProps) {
  const byId = new Map(msgs.map((m) => [m.id, m]))
  let lastMine: Msg | undefined
  for (const m of msgs)
    if (
      m.sender === meId &&
      !m.deleted &&
      !m.hidden &&
      (m.kind ?? "USER") === "USER"
    )
      lastMine = m
  const rcpt = lastMine && !lastMine.pending ? receipt?.(lastMine) : null
  const out: ReactNode[] = []
  let day = -1
  let prevKey = ""
  let joined = !join
  const joinLine = () => (
    <div className="sysmsg" key="join">
      <Ico n="users" />
      {join?.text}
    </div>
  )
  for (const m of msgs) {
    if (!joined && join && m.at > join.at) {
      out.push(joinLine())
      joined = true
      prevKey = "sys"
    }
    const d = startOfDay(m.at)
    if (d !== day) {
      out.push(
        <div className="day" key={`day${d}`}>
          {dayLabel(m.at)}
        </div>,
      )
      day = d
      prevKey = ""
    }
    if (m.deleted || m.hidden) {
      out.push(
        <div className="sysmsg" key={m.id}>
          {m.hidden
            ? "一条消息已被隐藏"
            : `${m.sender === meId ? "你" : group ? who(m.sender).name : "对方"}撤回了一条消息`}
        </div>,
      )
      prevKey = "sys"
      continue
    }
    const sp = special?.(m)
    if (sp) {
      out.push(<Fragment key={m.id}>{sp}</Fragment>)
      prevKey = "tiros"
      continue
    }
    const mine = m.sender === meId
    const key = mine ? "me" : m.sender
    let quote: ReactNode = null
    if (m.quote) {
      const q = m.quote
      quote = (
        <span style={QUOTE}>
          {`${q.sender === meId ? "你" : q.name}：${q.recalled ? "消息已撤回" : q.text.replace(/\s+/g, " ")}`}
        </span>
      )
    } else if (m.replyTo) {
      const q = byId.get(m.replyTo)
      quote = (
        <span style={QUOTE}>
          {q
            ? `${q.sender === meId ? "你" : who(q.sender).name}：${q.deleted ? "消息已撤回" : q.text.replace(/\s+/g, " ")}`
            : "回复一条消息"}
        </span>
      )
    }
    out.push(
      <Line
        key={m.id}
        m={m}
        first={key !== prevKey}
        out={mine}
        group={group}
        who={mine ? { name: "我" } : who(m.sender)}
        quote={quote}
        menu={() => menuFor(m)}
        onRetry={onRetry}
        receipt={m === lastMine ? rcpt : null}
      />,
    )
    prevKey = key
    const extra = after?.(m)
    if (extra) {
      out.push(<Fragment key={`after-${m.id}`}>{extra}</Fragment>)
      prevKey = "tiros"
    }
  }
  if (!joined) out.push(joinLine())
  return <>{out}</>
}

/* ---------------- the page frame shared by the three kinds ---------------- */
interface FrameProps {
  r: Route
  title: string
  sub?: string
  avatar: ReactNode
  infoLabel: string
  onInfo?: () => void
  bgKey: string
  body: ReactNode
  dock: ReactNode
  scroll: ReturnType<typeof useChatScroll>
  onNearTop?: () => void
}
function Frame({
  title,
  sub,
  avatar,
  infoLabel,
  onInfo,
  bgKey,
  body,
  dock,
  scroll,
  onNearTop,
}: FrameProps) {
  const nav = useNav()
  const local = useLocal()
  const L = local.get(bgKey)
  const bg = L.bg && L.bg !== "default" ? L.bg : undefined
  return (
    <>
      <Hdr
        l={<Circle icon="back" label="返回" onClick={() => void nav.pop()} />}
        c={
          // biome-ignore lint/a11y/useSemanticElements: V9 ToolbarTitle markup, styled by .title-pill
          <div
            className="title-pill toolbar-title"
            role="heading"
            aria-level={1}
          >
            <b>{title}</b>
            {sub ? <small>{sub}</small> : null}
          </div>
        }
        r={
          <button
            type="button"
            className="circle av-btn"
            aria-label={infoLabel}
            onClick={onInfo}
          >
            {avatar}
          </button>
        }
      />
      <div
        className="scroll chat-scroll"
        data-bg={bg}
        ref={scroll.ref}
        onScroll={() => {
          scroll.onScroll()
          if (onNearTop && scroll.nearTop()) onNearTop()
        }}
      >
        {bg === "img" && L.bgImg ? (
          <div
            className="chat-wall"
            style={{ backgroundImage: `url("${L.bgImg}")` }}
          />
        ) : null}
        {body}
      </div>
      <button
        type="button"
        className="jump glass"
        hidden={!scroll.jump}
        onClick={scroll.toBottom}
      >
        <Ico n="down" />
        新消息
      </button>
      {dock}
    </>
  )
}

function attachMenu(el: HTMLButtonElement, onFile: (f: File) => void) {
  const pick = (accept: string, capture?: string) => () =>
    void pickFile(accept, capture).then((f) => {
      if (f) onFile(f)
    })
  openMenu(
    el,
    [
      {
        icon: "image",
        label: "照片",
        onClick: pick("image/png,image/jpeg,image/webp"),
      },
      {
        icon: "camera",
        label: "拍摄",
        onClick: pick("image/*", "environment"),
      },
      { icon: "film", label: "视频", onClick: pick("video/mp4,video/webm") },
      {
        icon: "file",
        label: "文件",
        onClick: pick(
          "application/pdf,text/plain,image/png,image/jpeg,image/webp,video/mp4,video/webm",
        ),
      },
    ],
    { label: "发送" },
  )
}

const copyText = (t: string) =>
  void navigator.clipboard?.writeText(t).then(
    () => toast("已复制", "check"),
    () => toast("无法访问剪贴板，请手动复制"),
  )

/* ---------------- group chat ---------------- */
async function fetchRoomLatest(
  qc: QueryClient,
  roomId: string,
): Promise<Page<MessagePublic>> {
  const res = (
    await MessagingService.getMessages({
      path: { room_id: roomId },
      query: { limit: 50 },
    })
  ).data
  return mergeNewer(
    qc.getQueryData<Page<MessagePublic>>(K.roomMsgs(roomId)),
    res.items,
    res.has_more,
  )
}

function GroupChat({ r }: { r: Route }) {
  const roomId = String(r.id ?? "")
  const nav = useNav()
  const qc = useQueryClient()
  const me = useMe()
  const local = useLocal()
  const q = useQuery({
    queryKey: K.roomMsgs(roomId),
    queryFn: () => fetchRoomLatest(qc, roomId),
    staleTime: 5_000,
  })
  const groups = useGroups().data
  const items = q.data?.items ?? []
  const cid =
    (typeof r.p?.communityId === "string" ? r.p.communityId : undefined) ??
    items[0]?.community_id ??
    groups?.find(
      (g) => qc.getQueryData<RoomPublic | null>(K.room(g.id))?.id === roomId,
    )?.id
  const g = useGroup(cid).data
  const dir = useDirectory(cid).data
  const key = chatKey("group", cid ?? roomId)
  const L = local.get(key)
  const pend = usePending(`room:${roomId}`)
  const [reply, setReply] = useState<{
    id: string
    name: string
    text: string
  } | null>(null)
  const [older, setOlder] = useState(false)

  /* live events */
  const timer = useRef(0)
  const refresh = useCallback(() => {
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => {
      void qc.invalidateQueries({ queryKey: K.roomMsgs(roomId) })
      void qc.invalidateQueries({ queryKey: K.lastAll })
    }, 250)
  }, [qc, roomId])
  useEffect(() => () => window.clearTimeout(timer.current), [])
  const latestSeq = items.length ? items[items.length - 1].seq : 0
  const latestRef = useRef(latestSeq)
  latestRef.current = latestSeq
  useRoomStream(q.data ? roomId : null, () => latestRef.current, refresh)
  /* a file's message can arrive a moment before its attachment is bound: look again once */
  const rechecked = useRef(new Set<string>())
  useEffect(() => {
    const late = items.filter(
      (m) =>
        m.content.startsWith("附件：") &&
        !m.attachments?.length &&
        !m.deleted_at &&
        Date.now() - ms(m.created_at) < 120_000,
    )
    const fresh = late.filter((m) => !rechecked.current.has(m.id))
    if (!fresh.length) return
    for (const m of fresh) rechecked.current.add(m.id)
    const t = window.setTimeout(refresh, 1500)
    return () => window.clearTimeout(t)
  }, [items, refresh])

  /* read cursor; opening the chat also undoes 不显示 and 标为未读 */
  const posted = useRef(0)
  const visible = useOnScreen()
  useEffect(() => {
    if (!latestSeq || latestSeq <= posted.current || !visible) return
    posted.current = latestSeq
    MessagingService.postReadCursor({
      path: { room_id: roomId },
      body: { last_read_seq: latestSeq },
    })
      .then(() => {
        if (cid) patchGroupCache(qc, cid, { my_unread_count: 0 })
      })
      .catch(() => {
        posted.current = 0
      })
  }, [latestSeq, visible, roomId, cid, qc])
  const unhid = useRef(false)
  useEffect(() => {
    if (!cid || !g || unhid.current) return
    unhid.current = true
    if (L.unread) local.set(key, { unread: false })
    if (g.my_hidden)
      void patchMySetting(qc, cid, { hidden: false }).catch(() => undefined)
  }, [cid, g, L.unread, local, key, qc])

  const loadOlder = async () => {
    if (older || !q.data?.hasMore || !items.length) return
    setOlder(true)
    try {
      const res = (
        await MessagingService.getMessages({
          path: { room_id: roomId },
          query: { before: items[0].seq, limit: 50 },
        })
      ).data
      qc.setQueryData<Page<MessagePublic>>(K.roomMsgs(roomId), (old) =>
        mergeOlder(old, res.items, res.has_more),
      )
    } catch (e) {
      toast(msgErr(e))
    } finally {
      setOlder(false)
    }
  }

  const who = (uid: string): Who => {
    const d = dir?.find((x) => x.user_id === uid)
    return d
      ? { name: d.display_name, handle: d.handle, media: d.avatar_media_id }
      : { name: "群成员" }
  }
  const cleared = L.clearedSeq ?? 0
  const msgs: Msg[] = items
    .filter((m) => m.seq > cleared && !L.gone?.includes(m.id))
    .map((m) => ({
      id: m.id,
      seq: m.seq,
      sender: m.sender_id,
      text: m.content,
      json: m.content_json,
      at: ms(m.created_at),
      replyTo: m.reply_to_id,
      deleted: !!m.deleted_at,
      hidden: !m.deleted_at && m.moderation_status !== "VISIBLE",
      att: m.attachments,
      kind: m.kind,
    }))
  for (const p of pend)
    msgs.push({
      id: p.id,
      seq: Number.MAX_SAFE_INTEGER,
      sender: me.id,
      text: "",
      at: p.at,
      pending: p,
    })
  const lastMineId = [...items]
    .reverse()
    .find(
      (m) =>
        m.sender_id === me.id && !m.deleted_at && (m.kind ?? "USER") === "USER",
    )?.id
  const receipts = useRoomReceipts(roomId, lastMineId, visible)
  /** @Tiro messages that already have Tiro's reply */
  const replied = new Set(
    msgs
      .filter((m) => m.kind === "TIROS_REPLY" && m.replyTo)
      .map((m) => m.replyTo as string),
  )
  const atAll = useAtAllOption(cid)
  /** the composer's @ picker: Tiro (when the group allows it), 所有人 (org.tsx), then the other members */
  const mentionOpts = useMemo<MentionOption[]>(
    () => [
      ...(atAll ? [atAll] : []),
      ...(g?.allow_tiros
        ? [
            {
              key: "tiro",
              insert: "@Tiro",
              name: "Tiro",
              sub: "总结群聊 / 找人",
              av: <TiroAv />,
              match: ["tiro", "tiros"],
            },
          ]
        : []),
      ...(dir ?? [])
        .filter((d) => d.user_id !== me.id)
        .map((d) => ({
          key: d.user_id,
          /* "@群里显示的名字": the same text the chat list's 「有人@我」 looks for */
          insert: `@${d.display_name}`,
          name: d.display_name,
          sub: d.handle ? `@${d.handle}` : undefined,
          av: (
            <MAv
              name={d.display_name}
              id={d.user_id}
              media={d.avatar_media_id}
              cls="sm"
            />
          ),
          match: [d.display_name.toLowerCase(), (d.handle ?? "").toLowerCase()],
        })),
    ],
    [g?.allow_tiros, dir, me.id, atAll],
  )
  const last = msgs[msgs.length - 1]
  const scroll = useChatScroll(
    r,
    msgs.length,
    !!last && last.sender === me.id,
    msgs[0]?.id,
  )

  const post = async (
    content: string,
    o: {
      json?: Record<string, unknown>
      replyTo?: string | null
      cid?: string
    } = {},
  ) => {
    const res = await MessagingService.postMessage({
      path: { room_id: roomId },
      body: {
        client_message_id: o.cid ?? clientId(),
        content,
        content_json: o.json,
        reply_to_id: o.replyTo ?? null,
      },
    })
    const m = res.data
    summaryToast(res.headers, () => void nav.push({ n: "plan" }))
    qc.setQueryData<Page<MessagePublic>>(K.roomMsgs(roomId), (old) =>
      mergeNewer(old, [m], false),
    )
    void qc.invalidateQueries({ queryKey: K.lastAll })
    return m
  }
  const stageKey = `room:${roomId}`
  /* the bubble shows at once; the server copy replaces it when it arrives */
  const postText = (
    text: string,
    cid: string,
    replyTo?: string | null,
    json?: Record<string, unknown>,
  ) => post(text, { replyTo, cid, json })
  const send = (text: string) => {
    sendText(stageKey, newTextPending(text, reply?.id), postText)
    setReply(null)
  }
  const sendSticker = (s: StickerMessage) => {
    sendText(
      stageKey,
      newTextPending(s.content, reply?.id, s.content_json),
      postText,
    )
    setReply(null)
  }
  const retry = (p: Pending) =>
    p.kind === "text"
      ? sendText(stageKey, p, postText)
      : startFile(p.file as File, p)
  const startFile = (f: File, p = newPending(f)) => {
    if (!pendings.get(stageKey)?.some((x) => x.id === p.id))
      setPending(stageKey, (l) => [...l, p])
    void sendFile(stageKey, p, (c) => post(c), refresh)
  }
  const menuFor = (m: Msg): MenuItem[] => {
    if (m.pending || m.deleted || m.hidden) return []
    const mine = m.sender === me.id
    const share = parseShare(m.text, m.json)
    const items: MenuItem[] = [
      {
        icon: "reply",
        label: "回复",
        onClick: () =>
          setReply({
            id: m.id,
            name: mine ? "自己" : who(m.sender).name,
            text: share
              ? sharePreview(share)
              : m.att?.length
                ? "[附件]"
                : m.text,
          }),
      },
    ]
    if (share)
      items.push({
        icon: "link",
        label: "复制链接",
        onClick: () => copyText(share.link),
      })
    else if (m.text && !m.att?.length && !stickerOf(m.json))
      items.push({
        icon: "copy",
        label: "复制",
        onClick: () => copyText(m.text),
      })
    items.push(
      ...favoriteItems(m, () =>
        qc.invalidateQueries({ queryKey: STICKERS_KEY }),
      ),
    )
    if (mine)
      items.push({
        icon: "history",
        label: "撤回",
        onClick: () =>
          void MessagingService.removeMessage({
            path: { message_id: m.id },
          }).then(
            () => {
              toast("已撤回")
              refresh()
            },
            (e) => toast(msgErr(e)),
          ),
      })
    else
      items.push("sep", {
        icon: "flag",
        label: "举报",
        danger: true,
        onClick: () =>
          void nav.push({
            n: "report",
            p: { kind: "message", id: m.id, roomId },
          }),
      })
    return items
  }

  const title = g ? g.my_alias || g.name : "群聊"
  const join =
    typeof r.p?.joinMsg === "string"
      ? { text: r.p.joinMsg, at: Number(r.p.joinAt) || Date.now() }
      : null
  const gone = g?.status === "ARCHIVED"
  const err = q.error
  const body = err ? (
    <Blank
      title={httpStatus(err) === 404 ? "你已不在这个群聊中" : "没有加载出来"}
    >
      {httpStatus(err) === 404 ? "群聊可能已解散，或你已退出。" : msgErr(err)}
    </Blank>
  ) : q.isLoading ? (
    <Loading skel="chat" />
  ) : (
    <>
      <AnnounceBanner cid={cid} />
      {older ? <Loading skel={false} /> : null}
      <Lines
        msgs={msgs}
        meId={me.id}
        group
        who={who}
        menuFor={menuFor}
        receipt={(m) => <GroupReceipt roomId={roomId} c={receipts.get(m.id)} />}
        after={(m) =>
          g?.allow_tiros &&
          MENTION.test(m.text) &&
          !m.pending &&
          !m.kind?.startsWith("TIROS_") &&
          !isSummaryAsk(m.text) ? (
            <TirosCard roomId={roomId} m={m} replied={replied.has(m.id)} />
          ) : null
        }
        special={(m) =>
          m.kind === "TIROS_REPLY" ? (
            <TiroLine>
              {m.text}
              <span className="tm">{hm(m.at)}</span>
            </TiroLine>
          ) : m.kind === "GROUP_NOTICE" ? (
            <NoticeCard
              json={m.json}
              who={m.sender === me.id ? "你" : who(m.sender).name}
              time={hm(m.at)}
            />
          ) : m.kind === "TIROS_SUMMARY" ? (
            <SummaryCard
              cid={cid}
              id={m.id}
              json={m.json}
              canApply={isAdmin(g)}
              time={<span className="tm">{hm(m.at)}</span>}
            />
          ) : null
        }
        onRetry={retry}
        join={join}
      />
    </>
  )
  return (
    <Frame
      r={r}
      title={title}
      sub={g ? `群聊 · ${g.member_count} 位成员` : undefined}
      avatar={<Av name={title} id={cid ?? roomId} />}
      infoLabel="群聊信息"
      onInfo={() => cid && void nav.push({ n: "group", id: cid })}
      bgKey={key}
      scroll={scroll}
      onNearTop={() => void loadOlder()}
      body={body}
      dock={
        err || gone ? null : (
          <div className="dock chat">
            <Composer
              placeholder={g?.allow_tiros ? "消息，@Tiro 找人或总结" : "消息"}
              mentions={mentionOpts}
              label="消息"
              plusLabel="更多功能"
              onPlus={(el) => attachMenu(el, (f) => startFile(f))}
              onSend={send}
              panel={(c) => (
                <StickerPanel onSend={sendSticker} onEmoji={c.insert} />
              )}
              replyTo={
                reply
                  ? `回复 ${reply.name}：${reply.text.replace(/\s+/g, " ").slice(0, 40)}`
                  : undefined
              }
              onClearReply={() => setReply(null)}
              disabled={!q.data}
            />
          </div>
        )
      }
    />
  )
}

/* ---------------- direct chat (a contact's conversation) ---------------- */
/** your own direct message can be recalled for 2 minutes (the server answers 409 MESSAGE_RECALL_EXPIRED after) */
const RECALL_MS = 2 * 60_000

async function fetchDmLatest(
  qc: QueryClient,
  id: string,
): Promise<Page<DirectMessagePublic>> {
  const items = (
    await MessagingService.getDirectMessages({
      path: { conversation_id: id },
      query: { limit: 50 },
    })
  ).data
  return mergeNewer(
    qc.getQueryData<Page<DirectMessagePublic>>(K.dmMsgs(id)),
    items,
    items.length === 50,
  )
}

function DmChat({ r }: { r: Route }) {
  const id = String(r.id ?? "")
  const nav = useNav()
  const qc = useQueryClient()
  const me = useMe()
  const local = useLocal()
  const q = useQuery({
    queryKey: K.dmMsgs(id),
    queryFn: () => fetchDmLatest(qc, id),
    refetchInterval: 4_000,
    staleTime: 2_000,
  })
  const conv = useDms().data?.find((c) => c.id === id)
  const contact = useContacts().data?.find((c) => c.id === conv?.contact_id)
  const conn = useConnections().data?.find((c) => c.id === conv?.connection_id)
  const key = chatKey("dm", id)
  const L = local.get(key)
  const pend = usePending(`dm:${id}`)
  /* a conversation that grew out of a matching chat shows that chat's messages first */
  const connId = conv?.connection_id ?? ""
  const connQ = useQuery({
    ...connChatQuery(connId),
    enabled: !!connId,
    refetchInterval: 8_000,
  })
  const connItems = connQ.data?.messages ?? []
  const connLastId = connItems[connItems.length - 1]?.id
  const connUnread = connQ.data?.unread_count ?? 0
  const onScreen = useOnScreen()
  useEffect(() => {
    if (connId && connUnread > 0 && onScreen)
      void markConnRead(qc, connId, connLastId).catch(() => undefined)
  }, [connId, connUnread, connLastId, qc, onScreen])
  const peer =
    contact?.peer_id ?? connQ.data?.peer_user_id ?? peerOf(conn, me.id)
  const [older, setOlder] = useState(false)
  const [reply, setReply] = useState<{
    id: string
    name: string
    text: string
  } | null>(null)
  const items = q.data?.items ?? []
  const title = contact?.peer_name || connQ.data?.peer_display_name || "对方"
  const handle = contact?.peer_handle ?? connQ.data?.peer_handle ?? null
  const peerMedia =
    (contact as { avatar_media_id?: string | null } | undefined)
      ?.avatar_media_id ??
    (conv as { avatar_media_id?: string | null } | undefined)
      ?.avatar_media_id ??
    connQ.data?.peer_avatar_media_id ??
    null
  /* opening a hidden conversation shows it in the list again */
  const hiddenOnServer = !!conv?.my_hidden
  useEffect(() => {
    if (hiddenOnServer)
      void patchDmSetting(qc, id, { hidden: false }).catch(() => undefined)
  }, [hiddenOnServer, id, qc])

  const latestSeq = items.length ? items[items.length - 1].seq : 0
  const posted = useRef(0)
  /* only while the chat is in front and the app is in the foreground (also when it comes back to it) */
  useEffect(() => {
    if (!latestSeq || latestSeq <= posted.current || !onScreen) return
    posted.current = latestSeq
    MessagingService.postConversationReadCursor({
      path: { conversation_id: id },
      body: { last_read_seq: latestSeq },
    })
      .then(() => {
        qc.setQueryData<(typeof conv)[]>(K.dms, (l) =>
          l?.map((c) =>
            c && c.id === id
              ? { ...c, unread_count: 0, last_read_seq: latestSeq }
              : c,
          ),
        )
      })
      .catch(() => {
        posted.current = 0
      })
  }, [latestSeq, id, qc, onScreen])
  useEffect(() => {
    if (L.unread) local.set(key, { unread: false })
  }, [L.unread, local, key])

  const loadOlder = async () => {
    const dmMore = !!q.data?.hasMore && items.length > 0
    const connMore = !!connQ.data?.older_than
    if (older || (!dmMore && !connMore)) return
    setOlder(true)
    try {
      if (dmMore) {
        const res = (
          await MessagingService.getDirectMessages({
            path: { conversation_id: id },
            query: { before: items[0].seq, limit: 50 },
          })
        ).data
        qc.setQueryData<Page<DirectMessagePublic>>(K.dmMsgs(id), (old) =>
          mergeOlder(old, res, res.length === 50),
        )
      } else if (connQ.data?.older_than) {
        const res = (
          await MarketplaceService.listConnectionMessages({
            path: { connection_id: connId },
            query: { before: connQ.data.older_than, limit: 50 },
          })
        ).data
        qc.setQueryData<ConnectionChat>(K.connChat(connId), (old) => {
          if (!old) return res
          const seen = new Set(old.messages.map((m) => m.id))
          return {
            ...old,
            messages: [
              ...res.messages.filter((m) => !seen.has(m.id)),
              ...old.messages,
            ],
            older_than: res.older_than,
          }
        })
      }
    } catch (e) {
      toast(msgErr(e))
    } finally {
      setOlder(false)
    }
  }

  const cleared = L.clearedSeq ?? 0
  const clearedAt = L.clearedAt ?? 0
  const msgs: Msg[] = [
    ...connItems
      .filter((m) => ms(m.created_at) > clearedAt && !L.gone?.includes(m.id))
      .map((m) => ({
        id: m.id,
        seq: 0,
        sender: m.sender_id,
        text: m.body,
        at: ms(m.created_at),
      })),
    ...items
      .filter((m) => m.seq > cleared && !L.gone?.includes(m.id))
      .map((m) => ({
        id: m.id,
        seq: m.seq,
        sender: m.sender_id,
        text: m.content,
        json: m.content_json,
        at: ms(m.created_at),
        deleted: !!m.deleted_at,
        att: m.attachments,
        read: (m as { read_by_peer?: boolean | null }).read_by_peer,
        replyTo: m.reply_to_id,
        quote: m.reply_to
          ? {
              sender: m.reply_to.sender_id,
              name: m.reply_to.sender_name,
              text: m.reply_to.preview,
              recalled: m.reply_to.recalled,
            }
          : undefined,
      })),
  ].sort((a, b) => a.at - b.at)
  for (const p of pend)
    msgs.push({
      id: p.id,
      seq: Number.MAX_SAFE_INTEGER,
      sender: me.id,
      text: "",
      at: p.at,
      pending: p,
    })
  const last = msgs[msgs.length - 1]
  const scroll = useChatScroll(
    r,
    msgs.length,
    !!last && last.sender === me.id,
    msgs[0]?.id,
  )

  const post = async (
    content: string,
    replyTo?: string | null,
    cid?: string,
    json?: Record<string, unknown>,
  ) => {
    const m = (
      await MessagingService.postDirectMessage({
        path: { conversation_id: id },
        body: {
          client_message_id: cid ?? clientId(),
          content,
          content_json: json,
          reply_to_id: replyTo ?? null,
        },
      })
    ).data
    qc.setQueryData<Page<DirectMessagePublic>>(K.dmMsgs(id), (old) =>
      mergeNewer(old, [m], false),
    )
    return m
  }
  const stageKey = `dm:${id}`
  const postText = (
    text: string,
    cid: string,
    replyTo?: string | null,
    json?: Record<string, unknown>,
  ) => post(text, replyTo, cid, json)
  const send = (text: string) => {
    sendText(stageKey, newTextPending(text, reply?.id), postText)
    setReply(null)
  }
  const sendSticker = (s: StickerMessage) => {
    sendText(
      stageKey,
      newTextPending(s.content, reply?.id, s.content_json),
      postText,
    )
    setReply(null)
  }
  const retry = (p: Pending) =>
    p.kind === "text"
      ? sendText(stageKey, p, postText)
      : startFile(p.file as File, p)
  const startFile = (f: File, p = newPending(f)) => {
    if (!pendings.get(stageKey)?.some((x) => x.id === p.id))
      setPending(stageKey, (l) => [...l, p])
    void sendFile(
      stageKey,
      p,
      (c) => post(c),
      () => void qc.invalidateQueries({ queryKey: K.dmMsgs(id) }),
    )
  }
  const recall = async (m: Msg) => {
    try {
      const res = (
        await MessagingService.recallConversationMessage({
          path: { conversation_id: id, message_id: m.id },
        })
      ).data
      qc.setQueryData<Page<DirectMessagePublic>>(K.dmMsgs(id), (old) =>
        mergeNewer(old, [res], false),
      )
      if (reply?.id === m.id) setReply(null)
      toast("已撤回")
    } catch (e) {
      toast(msgErr(e))
    }
  }
  const menuFor = (m: Msg): MenuItem[] => {
    if (m.pending || m.deleted) return []
    const share = parseShare(m.text, m.json)
    const mine = m.sender === me.id
    const items: MenuItem[] = []
    /* 引用 and 撤回 need a message of the conversation itself, not of the matching chat before it */
    if (m.seq > 0)
      items.push({
        icon: "reply",
        label: "引用",
        onClick: () =>
          setReply({
            id: m.id,
            name: mine ? "自己" : title,
            text: share
              ? sharePreview(share)
              : m.att?.length
                ? "[附件]"
                : m.text,
          }),
      })
    if (share)
      items.push({
        icon: "link",
        label: "复制链接",
        onClick: () => copyText(share.link),
      })
    else if (m.text && !m.att?.length && !stickerOf(m.json))
      items.push({
        icon: "copy",
        label: "复制",
        onClick: () => copyText(m.text),
      })
    items.push(
      ...favoriteItems(m, () =>
        qc.invalidateQueries({ queryKey: STICKERS_KEY }),
      ),
    )
    if (mine && m.seq > 0 && Date.now() - m.at < RECALL_MS)
      items.push({
        icon: "history",
        label: "撤回",
        onClick: () => void recall(m),
      })
    items.push({
      icon: "trash",
      label: "删除",
      danger: true,
      onClick: () => {
        local.set(key, { gone: [...(L.gone ?? []), m.id] })
        toast("已删除")
      },
    })
    return items
  }
  const closed = conv && conv.status !== "ACTIVE"
  const iAsked = conn?.requester_id === me.id
  const origin =
    connQ.data && !connQ.data.older_than && !clearedAt ? (
      <div className="ocard">
        <div className="eyebrow">协作邀请 · 已接受</div>
        <h4>{conn?.request_title || connQ.data.title}</h4>
        <dl className="kv-list">
          <Ico n="person" />
          <dt>发起</dt>
          <dd>{iAsked ? "你" : title}</dd>
          <Ico n="calendar" />
          <dt>时间</dt>
          <dd>{fmtTime(conn?.created_at ?? connItems[0]?.created_at)}</dd>
        </dl>
      </div>
    ) : null
  return (
    <Frame
      r={r}
      title={title}
      sub={handle ? `@${handle}` : undefined}
      avatar={<MAv name={title} id={peer || id} media={peerMedia} />}
      infoLabel="聊天设置"
      onInfo={() => void nav.push({ n: "chatinfo", id, p: { kind: "dm" } })}
      bgKey={key}
      scroll={scroll}
      onNearTop={() => void loadOlder()}
      body={
        q.error ? (
          <Blank title="没有加载出来">{msgErr(q.error)}</Blank>
        ) : q.isLoading ? (
          <Loading skel="chat" />
        ) : (
          <>
            {older ? <Loading skel={false} /> : null}
            {origin}
            <Lines
              msgs={msgs}
              meId={me.id}
              group={false}
              who={() => ({ name: title, handle, media: peerMedia })}
              menuFor={menuFor}
              onRetry={retry}
              receipt={(m) => <DmReceipt read={m.read} />}
            />
          </>
        )
      }
      dock={
        <div className="dock chat">
          {closed ? (
            <div className="dm-bar glass" role="status">
              <Ico n="lock" />
              <span>这个对话已关闭，不能再发消息</span>
            </div>
          ) : (
            <Composer
              placeholder="消息"
              plusLabel="更多功能"
              onPlus={(el) => attachMenu(el, (f) => startFile(f))}
              onSend={send}
              panel={(c) => (
                <StickerPanel onSend={sendSticker} onEmoji={c.insert} />
              )}
              replyTo={
                reply
                  ? `引用 ${reply.name}：${reply.text.replace(/\s+/g, " ").slice(0, 40)}`
                  : undefined
              }
              onClearReply={() => setReply(null)}
              disabled={!q.data}
            />
          )}
        </div>
      }
    />
  )
}

/* ---------------- matching chat ---------------- */
function ConnChat({ r }: { r: Route }) {
  const id = String(r.id ?? "")
  const nav = useNav()
  const qc = useQueryClient()
  const me = useMe()
  const local = useLocal()
  const q = useQuery({ ...connChatQuery(id), refetchInterval: 4_000 })
  const listed = useConnections().data?.find((c) => c.id === id)
  const connQ = useQuery({
    queryKey: ["tiros", "msgs", "connection", id],
    enabled: !listed,
    staleTime: 60_000,
    queryFn: async () =>
      (await MarketplaceService.getConnection({ path: { connection_id: id } }))
        .data,
  })
  const conn: ConnectionPublic | undefined = listed ?? connQ.data
  const chat = q.data
  const peer = chat?.peer_user_id ?? peerOf(conn, me.id)
  const key = chatKey("conn", id)
  const L = local.get(key)
  const [older, setOlder] = useState(false)
  const [busy, setBusy] = useState(false)
  const pend = usePending(`conn:${id}`)
  const status = chat?.status ?? conn?.status ?? ""
  const iAsked = (chat?.requester_id ?? conn?.requester_id) === me.id
  const canSend = status === "ACCEPTED" || (status === "PENDING" && !iAsked)
  const title = chat?.peer_display_name || "协作对象"

  const items = chat?.messages ?? []
  const lastId = items[items.length - 1]?.id
  const unreadN = chat?.unread_count ?? 0
  const onScreen = useOnScreen()
  useEffect(() => {
    if (unreadN > 0 && onScreen)
      void markConnRead(qc, id, lastId).catch(() => undefined)
  }, [unreadN, lastId, id, qc, onScreen])
  useEffect(() => {
    if (L.unread || L.hiddenAt)
      local.set(key, { unread: false, hiddenAt: undefined })
  }, [L.unread, L.hiddenAt, local, key])

  const loadOlder = async () => {
    if (older || !chat?.older_than) return
    setOlder(true)
    try {
      const res = (
        await MarketplaceService.listConnectionMessages({
          path: { connection_id: id },
          query: { before: chat.older_than, limit: 50 },
        })
      ).data
      qc.setQueryData<ConnectionChat>(K.connChat(id), (old) => {
        if (!old) return res
        const seen = new Set(old.messages.map((m) => m.id))
        return {
          ...old,
          messages: [
            ...res.messages.filter((m) => !seen.has(m.id)),
            ...old.messages,
          ],
          older_than: res.older_than,
        }
      })
    } catch (e) {
      toast(msgErr(e))
    } finally {
      setOlder(false)
    }
  }

  const clearedAt = L.clearedAt ?? 0
  const msgs: Msg[] = items
    .filter((m) => ms(m.created_at) > clearedAt && !L.gone?.includes(m.id))
    .map((m) => ({
      id: m.id,
      seq: 0,
      sender: m.sender_id,
      text: m.body,
      at: ms(m.created_at),
    }))
  for (const p of pend)
    msgs.push({
      id: p.id,
      seq: 0,
      sender: me.id,
      text: "",
      at: p.at,
      pending: p,
    })
  const last = msgs[msgs.length - 1]
  const scroll = useChatScroll(
    r,
    msgs.length,
    !!last && last.sender === me.id,
    msgs[0]?.id,
  )

  const refreshAll = () => {
    for (const k of [
      K.connChat(id),
      K.connChats,
      K.connections,
      K.invites,
      K.dms,
    ])
      void qc.invalidateQueries({ queryKey: k })
  }
  const stageKey = `conn:${id}`
  const postText = async (text: string, cid: string) => {
    const m = (
      await MarketplaceService.postConnectionMessage({
        path: { connection_id: id },
        body: { client_message_id: cid, body: text },
      })
    ).data
    qc.setQueryData<ConnectionChat>(K.connChat(id), (old) =>
      old
        ? {
            ...old,
            messages: [...old.messages.filter((x) => x.id !== m.id), m],
          }
        : old,
    )
    if (status === "PENDING") refreshAll()
    else void qc.invalidateQueries({ queryKey: K.connChats })
  }
  const send = (text: string) => {
    sendText(stageKey, newTextPending(text), postText)
  }
  const decide = async (yes: boolean) => {
    if (busy) return
    setBusy(true)
    try {
      const opts = {
        path: { connection_id: id },
        headers: { "Idempotency-Key": clientId() },
      }
      if (yes) await MarketplaceService.acceptConnection(opts)
      else await MarketplaceService.declineConnection(opts)
      toast(
        yes ? "已接受，可以开始聊天了" : "已婉拒",
        yes ? "check" : undefined,
      )
      refreshAll()
    } catch (e) {
      toast(msgErr(e))
    } finally {
      setBusy(false)
    }
  }
  const menuFor = (m: Msg): MenuItem[] => {
    const share = parseShare(m.text, null)
    return [
      share
        ? {
            icon: "link",
            label: "复制链接",
            onClick: () => copyText(share.link),
          }
        : { icon: "copy", label: "复制", onClick: () => copyText(m.text) },
      {
        icon: "trash",
        label: "删除",
        danger: true,
        onClick: () => {
          local.set(key, { gone: [...(L.gone ?? []), m.id] })
          toast("已删除")
        },
      },
    ]
  }
  const bar =
    status === "PENDING" && iAsked
      ? "在对方回复之前，你只能向对方发送一条消息。"
      : status === "DECLINED"
        ? "对方婉拒了这次协作邀请"
        : "这个对话已关闭，不能再发消息"
  const origin = chat ? (
    <div className="ocard">
      <div className="eyebrow">协作邀请</div>
      <h4>{conn?.request_title || chat.title}</h4>
      <dl className="kv-list">
        <Ico n="person" />
        <dt>发起</dt>
        <dd>{iAsked ? "你" : `${title} 想邀请你一起协作`}</dd>
        <Ico n="calendar" />
        <dt>时间</dt>
        <dd>{fmtTime(conn?.created_at ?? items[0]?.created_at)}</dd>
      </dl>
      {status === "PENDING" && !iAsked ? (
        <div className="row2" style={{ marginTop: 14 }}>
          <button
            type="button"
            className="btn gray sm press"
            disabled={busy}
            onClick={() => void decide(false)}
          >
            婉拒
          </button>
          <button
            type="button"
            className="btn primary sm press"
            disabled={busy}
            onClick={() => void decide(true)}
          >
            接受
          </button>
        </div>
      ) : null}
    </div>
  ) : null
  return (
    <Frame
      r={r}
      title={title}
      sub={
        chat?.peer_handle
          ? `@${chat.peer_handle}`
          : status === "PENDING"
            ? "协作邀请"
            : undefined
      }
      avatar={
        <MAv name={title} id={peer || id} media={chat?.peer_avatar_media_id} />
      }
      infoLabel="聊天设置"
      onInfo={() => void nav.push({ n: "chatinfo", id, p: { kind: "conn" } })}
      bgKey={key}
      scroll={scroll}
      onNearTop={() => void loadOlder()}
      body={
        q.error ? (
          <Blank title="没有加载出来">{msgErr(q.error)}</Blank>
        ) : q.isLoading ? (
          <Loading skel="chat" />
        ) : (
          <>
            {older ? <Loading skel={false} /> : null}
            {chat?.older_than ? null : origin}
            <Lines
              msgs={msgs}
              meId={me.id}
              group={false}
              who={() => ({ name: title, media: chat?.peer_avatar_media_id })}
              menuFor={menuFor}
              onRetry={(p) => sendText(stageKey, p, postText)}
            />
          </>
        )
      }
      dock={
        q.data ? (
          <div className="dock chat">
            {canSend ? (
              <>
                {status === "PENDING" ? (
                  <p className="dm-hint">回复即表示接受协作邀请</p>
                ) : null}
                <Composer placeholder="消息" onSend={send} />
              </>
            ) : (
              <div className="dm-bar glass" role="status">
                <Ico n="lock" />
                <span>{bar}</span>
              </div>
            )}
          </div>
        ) : null
      }
    />
  )
}

/** a group chat opened by community only ({n:"chat", p:{kind:"group", communityId}}): find its room first */
function GroupByCommunity({ r, cid }: { r: Route; cid: string }) {
  const nav = useNav()
  const q = useQuery(roomQuery(cid))
  if (q.data) return <GroupChat r={{ ...r, id: q.data.id }} />
  return (
    <>
      <Hdr
        l={<Circle icon="back" label="返回" onClick={() => void nav.pop()} />}
      />
      <div className="scroll chat-scroll">
        {q.isLoading ? (
          <Loading skel="chat" />
        ) : (
          <Blank title="这个群聊暂时打不开">
            {q.error ? msgErr(q.error) : "群聊可能已解散，或你已退出。"}
          </Blank>
        )}
      </div>
    </>
  )
}

/** a matching chat that has been accepted continues in its direct conversation */
function ConnEntry({ r }: { r: Route }) {
  const conv = useDms().data?.find((c) => c.connection_id === r.id)
  return conv ? (
    <DmChat key="dm" r={{ ...r, id: conv.id, p: { kind: "dm" } }} />
  ) : (
    <ConnChat key="conn" r={r} />
  )
}

export function ChatScreen({ r }: { r: Route }) {
  const kind =
    typeof r.p?.kind === "string" ? r.p.kind : r.p?.communityId ? "group" : "dm"
  if (kind === "conn") return <ConnEntry r={r} />
  if (kind === "dm") return <DmChat r={r} />
  if (!r.id && typeof r.p?.communityId === "string")
    return <GroupByCommunity r={r} cid={r.p.communityId} />
  return <GroupChat r={r} />
}
