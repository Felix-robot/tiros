/* 主页 (V9 profileScreen): one content page for me and for others — cover, avatar, name, @handle, bio,
   school (self-declared), featured tags, follow counts, then 「Tiros 眼中的你 / ta」 (AI-generated) and the three
   boards, then the 帖子 / 回复 tabs. Routes: {n:"me"}, {n:"person", id: handle} or {n:"person", p:{userId}}. */
import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { type ReactNode, type UIEvent, useState } from "react"
import {
  ContentService,
  type FollowSummary,
  MarketplaceService,
  PersonaService,
  type ProfileCards,
  PublicProfilesService,
} from "@/client"
import { MEDIA_PX, useMediaUrl } from "../../api/base"
import { qk, useFollowSummary, useMe, useMyProfile } from "../../api/me"
import { Ico } from "../../core/icons"
import { Av, Blank, Circle, ErrorBlank, Hdr, Loading } from "../../core/kit"
import {
  closeLayer,
  openAlert,
  openMenu,
  openSheet,
  toast,
} from "../../core/layers"
import { type Route, useNav } from "../../core/nav"
import { colorFor } from "../../core/util"
import { openShare } from "../msgs/share"
import { FollowBtn } from "./Follows"
import "./people.css"
import { PostRow, ReplyItem, useChannels } from "./PostRow"
import {
  BOARDS,
  type BoardId,
  boardSummary,
  cardsEmpty,
  errText,
  fmtN,
  INSIGHT_GROUPS,
  OFFER_LISTS,
  openMutualDm,
  pk,
  profileLink,
  putPublicProfile,
  refreshRelations,
  rememberHandle,
  statusOf,
  useBlocks,
  useContactPeople,
  useHandleFor,
  useMyCards,
  useMyInsights,
  useMyTags,
} from "./people"

type Tab = "posts" | "replies"

/* once the cover has scrolled away the bar turns solid and shows the name (V9) */
function onProfScroll(e: UIEvent<HTMLDivElement>) {
  const sc = e.currentTarget
  sc.closest(".prof")?.classList.toggle("scrolled", sc.scrollTop > 96)
}

function Shell({
  name,
  onMore,
  children,
}: {
  name: string
  onMore?: (el: HTMLButtonElement) => void
  children: ReactNode
}) {
  const nav = useNav()
  return (
    <>
      <div className="scroll prof-scroll" onScroll={onProfScroll}>
        {children}
      </div>
      <Hdr
        cls="clear prof-hd"
        l={
          <Circle
            icon="back"
            label="返回"
            cls="float"
            onClick={() => void nav.pop()}
          />
        }
        c={
          <div className="title-pill prof-title" aria-hidden="true">
            <b>{name}</b>
          </div>
        }
        r={
          onMore ? (
            <Circle
              icon="more"
              label="更多"
              cls="float"
              menu
              onClick={onMore}
            />
          ) : undefined
        }
      />
    </>
  )
}

function Head({
  self,
  colorId,
  cover,
  avatar,
  name,
  handle,
  headline,
  bio,
  org,
  tags,
  acts,
  children,
}: {
  self?: boolean
  colorId: string
  cover: string | null
  avatar: string | null
  name: string
  handle: string | null
  headline?: string | null
  bio?: string | null
  org?: string | null
  tags: string[]
  acts: ReactNode
  children?: ReactNode
}) {
  return (
    <>
      <div
        className={`cover ${cover ? "has-img" : ""} ${self ? "c-self" : `c-${colorFor(colorId)}`}`}
      >
        {cover ? <img src={cover} alt="" /> : null}
      </div>
      <div className="ph-body">
        <div className="ph-row">
          <div className="ph-av">
            <Av name={name} id={colorId} src={avatar} cls="xl" self={self} />
          </div>
          <div className="ph-acts">{acts}</div>
        </div>
        <h1 className="ph-name">{name}</h1>
        {handle ? <p className="ph-handle">@{handle}</p> : null}
        {headline ? <p className="ph-headline">{headline}</p> : null}
        {bio ? <p className="ph-bio">{bio}</p> : null}
        {org ? (
          <p className="ph-org">
            <Ico n="org" />
            <span>{org}</span>
            <span className="pp-unv">自填 · 未认证</span>
          </p>
        ) : null}
        {tags.length ? (
          <div className="ph-tags">
            {tags.map((t) => (
              <span key={t} className="ptag">
                {t}
              </span>
            ))}
          </div>
        ) : null}
        {children}
      </div>
    </>
  )
}

function FolCounts({
  userId,
  s,
  name,
  handle,
}: {
  userId: string
  s?: FollowSummary
  name: string
  handle: string | null
}) {
  const nav = useNav()
  const go = (which: "following" | "followers") =>
    void nav.push({ n: "follows", id: userId, p: { which, name, handle } })
  return (
    <div className="fol">
      <button type="button" className="press" onClick={() => go("following")}>
        <b>{fmtN(s?.following_count ?? 0)}</b>
        <span>关注</span>
      </button>
      <button type="button" className="press" onClick={() => go("followers")}>
        <b>{fmtN(s?.followers_count ?? 0)}</b>
        <span>粉丝</span>
      </button>
    </div>
  )
}

/* 「Tiros 眼中的你 / ta」: AI-generated lines, two groups; pending ones only on my own page, dimmed */
interface InsightLine {
  id: string
  category: string
  text: string
  pending?: boolean
}
function InsightsCard({
  own,
  items,
  pending,
  hint,
  onOpen,
}: {
  own: boolean
  items: InsightLine[]
  pending?: number
  hint?: string | null
  onOpen?: () => void
}) {
  const inner = (
    <>
      <span className="sec-h">
        <span className="pp-h">
          {own ? "Tiro 眼中的你" : "Tiro 眼中的 ta"}
          <span className="cap-note">AI 生成</span>
        </span>
        {own && pending ? (
          <span className="pp-pend">
            <i />有 {pending} 条待确认
          </span>
        ) : own ? (
          <span className="ed">
            <Ico n="chev" />
          </span>
        ) : null}
      </span>
      {INSIGHT_GROUPS.map(([cat, title]) => {
        const xs = items.filter((i) => i.category === cat)
        return xs.length ? (
          <span className="pp-ins" key={cat}>
            <small>{title}</small>
            <span className="ph-tags">
              {xs.map((i) => (
                <span
                  key={i.id}
                  className={`ptag ${i.pending ? "pp-pending" : ""}`}
                >
                  {i.text}
                </span>
              ))}
            </span>
          </span>
        ) : null
      })}
      {!items.length && hint ? <span className="pp-hint">{hint}</span> : null}
    </>
  )
  return own ? (
    <button type="button" className="card press pp-card" onClick={onOpen}>
      {inner}
    </button>
  ) : (
    <div className="card pp-card">{inner}</div>
  )
}

function Boards({
  cards,
  own,
  onOpen,
}: {
  cards: ProfileCards | null | undefined
  own: boolean
  onOpen: (b: BoardId) => void
}) {
  const empty = cardsEmpty(cards)
  if (empty && !own) return <p className="pp-empty">ta 还没有留下什么</p>
  return (
    <div className="card pp-boards">
      {BOARDS.map(([b, t]) => {
        const s = boardSummary(cards, b)
        return (
          <button
            key={b}
            type="button"
            className="press pp-board"
            onClick={() => onOpen(b)}
          >
            <span className="pp-board-main">
              <b>{t}</b>
              <small className={s ? "" : "dim"}>
                {s || (own ? (empty ? "还没有填写" : "去填写") : "未填写")}
              </small>
            </span>
            <Ico n="chev" c="pp-chev" />
          </button>
        )
      })}
    </div>
  )
}

const safeUrl = (u?: string | null) => (u && /^https?:\/\//i.test(u) ? u : null)

function BoardDetail({
  cards,
  board,
}: {
  cards: ProfileCards | null | undefined
  board: BoardId
}) {
  if (board === "doing") {
    const d = cards?.doing
    const rows: [string, string][] = (
      [
        ["创业状态", d?.status],
        ["当前项目", d?.project],
        ["项目进度", d?.progress],
        ["我的角色", d?.role],
      ] as [string, string | null | undefined][]
    ).filter((r): r is [string, string] => !!r[1])
    if (!d?.summary && !rows.length)
      return <p className="foot pp-sheet">未填写</p>
    return (
      <div className="pp-sheet">
        {d?.summary ? <p className="pp-note pp-note-lead">{d.summary}</p> : null}
        {rows.length ? (
          <div className="glist pp-gap">
            {rows.map(([k, v]) => (
              <div className="row" key={k}>
                <span className="tx">
                  <b>{k}</b>
                </span>
                <span className="val">{v}</span>
              </div>
            ))}
          </div>
        ) : null}
      </div>
    )
  }
  if (board === "help") {
    const h = cards?.help_wanted
    if (!h?.note && !h?.options?.length)
      return <p className="foot pp-sheet">未填写</p>
    return (
      <div className="pp-sheet">
        {h?.note ? <p className="pp-note pp-note-lead">{h.note}</p> : null}
        {h?.options?.length ? (
          <div className="ph-tags pp-gap-sm">
            {h.options.map((o) => (
              <span key={o} className="ptag">
                {o}
              </span>
            ))}
          </div>
        ) : null}
      </div>
    )
  }
  const summary = cards?.can_offer?.summary
  const lists = OFFER_LISTS.filter(([k]) => cards?.can_offer?.[k]?.length)
  if (!summary && !lists.length) return <p className="foot pp-sheet">未填写</p>
  return (
    <div className="pp-sheet">
      {summary ? <p className="pp-note pp-note-lead">{summary}</p> : null}
      {lists.map(([k, , label]) => (
        <div key={k}>
          <div className="cap">{label}</div>
          <div className="glist">
            {(cards?.can_offer?.[k] ?? []).map((it, i) => {
              const url = safeUrl(it.url)
              return (
                <div className="row" key={`${k}${i}`}>
                  <span className="tx">
                    <b className="pp-wrap">{it.text}</b>
                    {url ? (
                      <small>
                        <a
                          className="link"
                          href={url}
                          target="_blank"
                          rel="noopener noreferrer"
                        >
                          {url.replace(/^https?:\/\//i, "")}
                        </a>
                      </small>
                    ) : null}
                  </span>
                </div>
              )
            })}
          </div>
        </div>
      ))}
    </div>
  )
}

function openBoard(cards: ProfileCards | null | undefined, board: BoardId) {
  const title = BOARDS.find(([b]) => b === board)?.[1] ?? ""
  openSheet({
    title,
    left: null,
    right: { label: "完成", onClick: () => void closeLayer() },
    children: <BoardDetail cards={cards} board={board} />,
  })
}

function Tabs({
  tab,
  setTab,
  replies,
  lock,
}: {
  tab: Tab
  setTab: (t: Tab) => void
  replies: boolean
  lock?: { open: boolean; onClick: () => void }
}) {
  if (!replies) return <div className="ptabs-rule" />
  return (
    <div className="ptabs" role="tablist">
      <button
        type="button"
        role="tab"
        className={tab === "posts" ? "on" : ""}
        aria-selected={tab === "posts"}
        onClick={() => setTab("posts")}
      >
        帖子
      </button>
      <span className="ptab-wrap">
        <button
          type="button"
          role="tab"
          className={tab === "replies" ? "on" : ""}
          aria-selected={tab === "replies"}
          onClick={() => setTab("replies")}
        >
          回复
        </button>
        {lock ? (
          <button
            type="button"
            className={`lockbtn ${lock.open ? "open" : ""}`}
            aria-label={
              lock.open
                ? "回复记录已公开，点按设为仅自己可见"
                : "回复记录仅自己可见，点按公开"
            }
            onClick={lock.onClick}
          >
            <Ico n="lockk" />
          </button>
        ) : null}
      </span>
    </div>
  )
}

function PostsList({
  handle,
  own,
  avatarUrl,
}: {
  handle: string | null
  own: boolean
  avatarUrl: string | null
}) {
  const nav = useNav()
  const channels = useChannels()
  const q = useInfiniteQuery({
    queryKey: pk.posts(handle ?? ""),
    enabled: !!handle,
    retry: false,
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam }) =>
      (
        await ContentService.profilePosts({
          path: { handle: String(handle) },
          query: { limit: 20, cursor: pageParam },
          throwOnError: true,
        })
      ).data,
    getNextPageParam: (last) =>
      last.length >= 20
        ? (last[last.length - 1].cursor ?? last[last.length - 1].id)
        : undefined,
  })
  if (!handle)
    return (
      <Blank>
        {own ? "设置 Tiros 号后，你发的帖子会显示在这里" : "还没有帖子"}
      </Blank>
    )
  if (q.isPending) return <Loading />
  if (q.isError) {
    if (own && statusOf(q.error) === 404)
      return (
        <Blank title="主页现在仅自己可见">
          这一版里，主页设为仅自己可见时这里不显示帖子。
          <button
            type="button"
            className="link"
            onClick={() => void nav.push({ n: "privacy" })}
          >
            隐私设置
          </button>
        </Blank>
      )
    return <ErrorBlank error={q.error} retry={() => void q.refetch()} />
  }
  const posts = q.data.pages.flat()
  if (!posts.length)
    return own ? (
      <Blank title="还没有发过帖子">
        <button
          type="button"
          className="link"
          onClick={() => void nav.push({ n: "compose" }, { up: true })}
        >
          发第一条
        </button>
      </Blank>
    ) : (
      <Blank>还没有帖子</Blank>
    )
  return (
    <>
      {posts.map((p) => (
        <PostRow
          key={p.id}
          p={p}
          avatarUrl={avatarUrl}
          channels={channels.data}
          self={own}
        />
      ))}
      {q.hasNextPage ? (
        <button
          type="button"
          className="more-row"
          disabled={q.isFetchingNextPage}
          onClick={() => void q.fetchNextPage()}
        >
          {q.isFetchingNextPage ? "正在加载…" : "加载更多"}
        </button>
      ) : null}
    </>
  )
}

function RepliesList({
  handle,
  own,
  selfId,
}: {
  handle: string
  own: boolean
  selfId?: string
}) {
  const q = useQuery({
    queryKey: pk.replies(handle),
    retry: false,
    queryFn: async () =>
      (
        await ContentService.profileReplies({
          path: { handle },
          query: { limit: 50 },
          throwOnError: true,
        })
      ).data,
  })
  if (q.isPending) return <Loading />
  if (q.isError) {
    if (statusOf(q.error) === 404)
      return (
        <Blank title="回复记录未公开">
          {own
            ? "公开后，能访问你主页的人可以在这里看到你在帖子下的回复。"
            : "对方没有公开回复记录。"}
        </Blank>
      )
    return <ErrorBlank error={q.error} retry={() => void q.refetch()} />
  }
  if (!q.data.length) return <Blank>还没有回复</Blank>
  return (
    <div className="ri-list">
      {q.data.map((c) => (
        <ReplyItem key={c.id} c={c} selfId={selfId} />
      ))}
    </div>
  )
}

/* ---------------- my page ---------------- */
function MyProfile() {
  const me = useMe()
  const nav = useNav()
  const qc = useQueryClient()
  const prof = useMyProfile()
  const tags = useMyTags()
  const cards = useMyCards()
  const ins = useMyInsights()
  const sum = useFollowSummary(me.id)
  const cover = useMediaUrl(prof.data?.cover_media_id, MEDIA_PX.cover)
  const [tab, setTab] = useState<Tab>("posts")
  const p = prof.data
  const handle = p?.handle ?? null
  const featured = tags.data
    ? tags.data.featured.length
      ? tags.data.featured
      : tags.data.tags.slice(0, 3)
    : []
  const items: InsightLine[] = (ins.data?.items ?? []).map((i) => ({
    id: i.id,
    category: i.category,
    text: i.text,
    pending: i.status === "PENDING",
  }))

  const share = () => {
    if (!handle) return toast("先在编辑资料里设置 Tiros 号")
    openShare({
      kind: "profile",
      id: handle,
      title: me.name,
      sub: `@${handle}`,
      link: profileLink(handle),
    })
  }
  const setReplies = async (on: boolean) => {
    if (!p) return
    try {
      const next = await putPublicProfile(p, { reply_history_visible: on })
      qc.setQueryData(qk.myProfile, next)
      void qc.invalidateQueries({ queryKey: pk.replies(p.handle) })
      if (on && !next.reply_history_visible)
        toast("主页仅自己可见时，回复记录不会公开")
      else toast(on ? "回复记录已公开" : "回复记录仅自己可见")
    } catch (e) {
      void qc.invalidateQueries({ queryKey: qk.myProfile })
      toast(errText(e))
    }
  }
  const lock = p
    ? {
        open: p.reply_history_visible,
        onClick: () => {
          if (p.reply_history_visible) return void setReplies(false)
          openAlert(
            "公开回复记录？",
            "能访问你主页的人，可以在「回复」里看到你在帖子下的回复。帖子下原本的评论不受影响。",
            [
              { label: "取消" },
              {
                label: "公开",
                style: "primary",
                onClick: () => void setReplies(true),
              },
            ],
          )
        },
      }
    : undefined

  if (prof.isPending || !me.ready)
    return (
      <Shell name="">
        <Loading />
      </Shell>
    )
  return (
    <Shell
      name={me.name}
      onMore={(el) =>
        openMenu(el, [
          {
            icon: "qr",
            label: "我的二维码",
            onClick: () => void nav.push({ n: "qr" }),
          },
          { icon: "share", label: "分享", onClick: share },
        ])
      }
    >
      <Head
        self
        colorId={me.id}
        cover={cover}
        avatar={me.avatarUrl}
        name={me.name}
        handle={handle}
        headline={p?.headline}
        bio={p?.bio}
        org={p?.institution}
        tags={featured}
        acts={
          <button
            type="button"
            className="btn line sm"
            onClick={() => void nav.push({ n: "editme" })}
          >
            编辑资料
          </button>
        }
      >
        {p ? null : (
          <p className="ph-bio">
            还没有设置主页，别人暂时找不到你。{" "}
            <button
              type="button"
              className="link"
              onClick={() => void nav.push({ n: "editme" })}
            >
              去设置
            </button>
          </p>
        )}
        <FolCounts userId={me.id} s={sum.data} name={me.name} handle={handle} />
        <InsightsCard
          own
          items={items}
          pending={ins.data?.pending_count}
          hint={ins.data?.hint}
          onOpen={() => void nav.push({ n: "insights" })}
        />
        <Boards
          cards={cards.data}
          own
          onOpen={(b) => void nav.push({ n: "cards", p: { board: b } })}
        />
      </Head>
      <Tabs tab={tab} setTab={setTab} replies={!!handle} lock={lock} />
      <div id="profbody">
        {tab === "replies" && handle ? (
          <RepliesList handle={handle} own selfId={me.id} />
        ) : (
          <PostsList handle={handle} own avatarUrl={me.avatarUrl} />
        )}
      </div>
    </Shell>
  )
}

/* ---------------- someone else's page ---------------- */
function OtherProfile({
  handle: h0,
  userId: u0,
}: {
  handle: string | null
  userId: string | null
}) {
  const me = useMe()
  const nav = useNav()
  const qc = useQueryClient()
  const resolved = useHandleFor(h0 ? null : u0)
  const handle = h0 ?? resolved.data ?? null
  const prof = useQuery({
    queryKey: pk.profile(handle ?? ""),
    enabled: !!handle,
    retry: false,
    queryFn: async () => {
      const v = (
        await PublicProfilesService.profilesGetPublicProfile({
          path: { handle: String(handle) },
          throwOnError: true,
        })
      ).data
      rememberHandle(v.user_id, v.handle)
      return v
    },
  })
  const blocks = useBlocks()
  const blockedBy = blocks.data?.find(
    (b) =>
      (u0 && b.user_id === u0) ||
      (handle && b.handle === handle) ||
      b.user_id === prof.data?.user_id,
  )
  const userId = prof.data?.user_id ?? u0 ?? blockedBy?.user_id ?? null
  const blocked = !!blockedBy
  const page = useQuery({
    queryKey: pk.page(userId ?? ""),
    enabled: !!userId && !blocked,
    retry: false,
    queryFn: async () =>
      (
        await PersonaService.getPersonPage({
          path: { user_id: String(userId) },
          throwOnError: true,
        })
      ).data,
  })
  const sum = useFollowSummary(blocked ? null : userId, 0)
  /* 12-12: 私信 shows once either of us follows the other; a conversation from before stays in 消息. */
  const contacts = useContactPeople(me.id)
  const contact = contacts.data?.find((c) => c.id === userId)
  const dmId = contact?.conversationId ?? null
  const dmContactId = contact?.contactId ?? null
  const [asking, setAsking] = useState(false)
  const avatar = useMediaUrl(prof.data?.avatar_media_id, MEDIA_PX.avatar)
  const cover = useMediaUrl(prof.data?.cover_media_id, MEDIA_PX.cover)
  const [tab, setTab] = useState<Tab>("posts")

  const name =
    prof.data?.display_name ||
    page.data?.display_name ||
    page.data?.full_name ||
    blockedBy?.display_name ||
    (handle ? `@${handle}` : "")
  const repliesOpen = !!prof.data?.reply_history_visible && !blocked
  const s = sum.data

  const block = () => {
    if (!userId) return
    openAlert(
      `屏蔽 ${name}？`,
      "屏蔽后，对方无法查看你的主页和帖子，不能给你发消息、评论或关注你，你们之间的关注会解除。对方也不会出现在你的推荐、搜索和消息列表里。可以随时在 设置 › 隐私 › 屏蔽名单 中解除。",
      [
        { label: "取消" },
        {
          label: "屏蔽",
          style: "danger",
          onClick: async () => {
            try {
              await MarketplaceService.blockUser({
                body: { user_id: userId },
                throwOnError: true,
              })
              await qc.invalidateQueries({ queryKey: pk.blocks })
              // their summary is not readable any more; it is fetched again after 解除屏蔽
              qc.removeQueries({ queryKey: qk.followSummary(userId) })
              refreshRelations(qc, me.id)
              toast("已屏蔽")
            } catch (e) {
              toast(errText(e))
            }
          },
        },
      ],
    )
  }
  const unblock = async () => {
    if (!userId) return
    try {
      await MarketplaceService.unblockUser({
        path: { user_id: userId },
        throwOnError: true,
      })
      await qc.invalidateQueries({ queryKey: pk.blocks })
      refreshRelations(qc, me.id, userId)
      void qc.invalidateQueries({ queryKey: pk.profile(handle ?? "") })
      toast("已解除屏蔽")
    } catch (e) {
      toast(errText(e))
    }
  }
  const share = () =>
    handle &&
    openShare({
      kind: "profile",
      id: handle,
      title: name,
      sub: `@${handle}`,
      link: profileLink(handle),
    })
  const onMore = (el: HTMLButtonElement) =>
    openMenu(
      el,
      blocked
        ? [{ icon: "block", label: "解除屏蔽", onClick: () => void unblock() }]
        : [
            ...(handle
              ? [{ icon: "share" as const, label: "分享", onClick: share }]
              : []),
            ...(handle ? (["sep"] as const) : []),
            { icon: "block", label: "屏蔽", onClick: block, danger: true },
          ],
    )

  const waiting =
    (!!handle && prof.isPending) ||
    (!h0 && resolved.isPending) ||
    blocks.isPending
  if (waiting)
    return (
      <Shell name="">
        <Loading />
      </Shell>
    )
  const gone =
    !blocked &&
    ((handle && prof.isError) || (!handle && (page.isError || !userId)))
  if (gone)
    return (
      <Shell name="">
        <div className="ph-body pp-gone">
          <Blank title="主页不存在">
            可能是对方没有公开主页、已注销，或你们之间有屏蔽。
          </Blank>
        </div>
      </Shell>
    )
  if (!userId)
    return (
      <Shell name="">
        <Loading />
      </Shell>
    )

  const tags = page.data?.featured_tags?.length
    ? page.data.featured_tags
    : (prof.data?.tags ?? []).map((t) => t.text).slice(0, 3)
  /* 12-12: 关注了就能私信（单向也行）: the server makes us contacts and opens the conversation */
  const mutual = !blocked && !!(s?.mutual || s?.i_follow || s?.follows_me)
  const openDm = async () => {
    if (!userId || asking) return
    setAsking(true)
    try {
      const c = await openMutualDm(qc, userId)
      if (!c.conversation_id) throw new Error("私信没打开，请稍后再试")
      void nav.push({
        n: "chat",
        id: String(c.conversation_id),
        p: { kind: "dm", contactId: c.id },
      })
    } catch (e) {
      toast(errText(e))
    } finally {
      setAsking(false)
    }
  }
  const acts = blocked ? (
    <button
      type="button"
      className="btn line sm"
      onClick={() => void unblock()}
    >
      解除屏蔽
    </button>
  ) : (
    <>
      {mutual && dmId ? (
        <button
          type="button"
          className="btn line sm"
          onClick={() =>
            void nav.push({
              n: "chat",
              id: String(dmId),
              p: dmContactId
                ? { kind: "dm", contactId: dmContactId }
                : { kind: "dm" },
            })
          }
        >
          私信
        </button>
      ) : mutual ? (
        <button
          type="button"
          className="btn line sm"
          onClick={() => void openDm()}
        >
          私信
        </button>
      ) : null}
      <FollowBtn
        userId={userId}
        name={name}
        iFollow={!!s?.i_follow}
        followsMe={!!s?.follows_me}
      />
    </>
  )

  return (
    <Shell name={name} onMore={onMore}>
      <Head
        colorId={userId}
        cover={blocked ? null : cover}
        avatar={blocked ? null : avatar}
        name={name}
        handle={handle ?? blockedBy?.handle ?? null}
        headline={blocked ? null : prof.data?.headline}
        bio={blocked ? null : prof.data?.bio}
        org={blocked ? null : prof.data?.institution}
        tags={blocked ? [] : tags}
        acts={acts}
      >
        {blocked ? null : (
          <FolCounts userId={userId} s={s} name={name} handle={handle} />
        )}
        {!blocked && s?.follows_me ? (
          <p className="ph-fm">{s.i_follow ? "你们互相关注" : "关注了你"}</p>
        ) : null}
        {!blocked && page.data?.insights?.length ? (
          <InsightsCard own={false} items={page.data.insights} />
        ) : null}
        {!blocked && page.data && !page.data.cards_hidden ? (
          <Boards
            cards={page.data.cards}
            own={false}
            onOpen={(b) => openBoard(page.data?.cards, b)}
          />
        ) : null}
      </Head>
      <Tabs tab={tab} setTab={setTab} replies={repliesOpen} />
      <div id="profbody">
        {blocked ? (
          <Blank>你已屏蔽对方</Blank>
        ) : tab === "replies" && repliesOpen && handle ? (
          <RepliesList handle={handle} own={false} />
        ) : (
          <PostsList
            handle={prof.data ? handle : null}
            own={false}
            avatarUrl={avatar}
          />
        )}
      </div>
    </Shell>
  )
}

export function PersonScreen({ r }: { r: Route }) {
  const me = useMe()
  const handle = r.id ?? null
  const userId = typeof r.p?.userId === "string" ? r.p.userId : null
  if (
    me.ready &&
    ((handle && handle === me.handle) || (userId && userId === me.id))
  )
    return <MyProfile />
  return (
    <OtherProfile key={`${handle}|${userId}`} handle={handle} userId={userId} />
  )
}

export function MeScreen() {
  return <MyProfile />
}
