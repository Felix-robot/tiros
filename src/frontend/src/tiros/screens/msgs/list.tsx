/* 消息 (V9 SCREENS.msgs): 协作邀请, then groups, direct and matching chats in one list sorted by activity.
   Rows swipe left for 标为已读/未读 · 不显示 · 删除 (also a context menu: right-click or press and hold).
   The + menu: 发起群聊, 找人 (csearch), 加入群聊 (扫一扫 / 输入邀请码). 12-12 (CTO): no 新的联系人 / 群聊 rows on top
   any more (联系人 = 互相关注; groups are in the list). JoinedScreen (我的群聊) stays for old links. */

import { type QueryClient, useQueryClient } from "@tanstack/react-query"
import {
  type FormEvent,
  type PointerEvent,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react"
import {
  CommunitiesService,
  type CommunityPublic,
  type DirectConversationPublic,
  MarketplaceService,
  MessagingService,
} from "@/client"
import { useMe } from "../../api/me"
import { useNotifUnread } from "../../api/notifs"
import { Ico } from "../../core/icons"
import {
  Av,
  Blank,
  Circle,
  ErrorBlank,
  Field,
  Loading,
  NavBar,
  RootHdr,
} from "../../core/kit"
import {
  closeLayer,
  type MenuItem,
  openAlert,
  openMenu,
  openSheet,
  suppressNextClick,
  toast,
} from "../../core/layers"
import { reduce, SPRING, scaleF, spring } from "../../core/motion"
import { type Nav, useNav } from "../../core/nav"
import { clientId, fmtTime, zhCompare } from "../../core/util"
import {
  K,
  liveGroups,
  markConnRead,
  msgErr,
  openGroupChat,
  patchDmSetting,
  patchGroupCache,
  patchMySetting,
  roleName,
  roomQuery,
  setLocal,
  useGroups,
} from "./data"
import { openCodePrompt, openScanner } from "./join"
import { type ChatRow, type Invitation, useChatList } from "./rows"
import { holdProps, MAv } from "./ui"

/* ---------------- row actions ---------------- */
async function markRead(qc: QueryClient, uid: string, row: ChatRow) {
  if (row.kind === "group") {
    const roomId = row.roomId ?? (await qc.fetchQuery(roomQuery(row.id)))?.id
    if (roomId) {
      let seq = row.lastSeq
      if (!seq) {
        const items = (
          await MessagingService.getMessages({
            path: { room_id: roomId },
            query: { limit: 1 },
          })
        ).data.items
        seq = items[items.length - 1]?.seq ?? 0
      }
      if (seq)
        await MessagingService.postReadCursor({
          path: { room_id: roomId },
          body: { last_read_seq: seq },
        })
    }
    patchGroupCache(qc, row.id, { my_unread_count: 0 })
  } else if (row.kind === "dm") {
    if (row.lastSeq)
      await MessagingService.postConversationReadCursor({
        path: { conversation_id: row.id },
        body: { last_read_seq: row.lastSeq },
      })
    qc.setQueryData<DirectConversationPublic[]>(K.dms, (l) =>
      l?.map((c) =>
        c.id === row.id
          ? { ...c, unread_count: 0, last_read_seq: row.lastSeq }
          : c,
      ),
    )
    if (row.connId) await markConnRead(qc, row.connId)
  } else await markConnRead(qc, row.id)
  setLocal(uid, row.key, { unread: false })
}

async function toggleRead(qc: QueryClient, uid: string, row: ChatRow) {
  try {
    if (row.unread) await markRead(qc, uid, row)
    else setLocal(uid, row.key, { unread: true })
  } catch (e) {
    toast(msgErr(e))
  }
}

async function hideRow(qc: QueryClient, uid: string, row: ChatRow) {
  if (row.kind === "group") await patchMySetting(qc, row.id, { hidden: true })
  else if (row.kind === "dm") await patchDmSetting(qc, row.id, { hidden: true })
  else setLocal(uid, row.key, { hiddenAt: row.at })
}

function askDelete(
  qc: QueryClient,
  uid: string,
  row: ChatRow,
  collapse: () => Promise<void>,
) {
  const g = row.kind === "group"
  openAlert(
    g ? `删除「${row.title}」的聊天记录？` : `删除与 ${row.title} 的聊天？`,
    g
      ? "聊天记录会从这台设备删除，你仍在群聊中。"
      : "聊天记录会从这台设备删除，无法恢复。",
    [
      { label: "取消" },
      {
        label: "删除",
        style: "danger",
        onClick: () =>
          void (async () => {
            try {
              if (row.unread)
                await markRead(qc, uid, row).catch(() => undefined)
              await collapse()
              if (row.kind === "conn")
                setLocal(uid, row.key, {
                  clearedAt: row.at,
                  hiddenAt: row.at,
                  unread: false,
                })
              else
                setLocal(uid, row.key, {
                  clearedSeq: row.lastSeq,
                  clearedAt: row.kind === "dm" ? row.at : undefined,
                  hiddenAt: row.at,
                  unread: false,
                })
              if (g) await patchMySetting(qc, row.id, { hidden: true })
              else if (row.kind === "dm")
                await patchDmSetting(qc, row.id, { hidden: true })
              toast("已删除")
            } catch (e) {
              toast(msgErr(e))
            }
          })(),
      },
    ],
  )
}

/* ---------------- a swipeable chat row ---------------- */
const SW_W = 240
let openRow: { el: HTMLElement; close: () => void } | null = null
const rubber = (past: number, room: number) =>
  (1 - 1 / ((past * 0.55) / room + 1)) * room
interface Drag {
  id: number
  x: number
  y: number
  base: number
  drag: boolean
  samples: [number, number][]
}

function SwipeRow({ row, onOpen }: { row: ChatRow; onOpen: () => void }) {
  const qc = useQueryClient()
  const me = useMe()
  const wrap = useRef<HTMLDivElement>(null)
  const crow = useRef<HTMLButtonElement>(null)
  const acts = useRef<HTMLDivElement>(null)
  const st = useRef({
    x: 0,
    open: false,
    paint: (_x: number) => {},
    sp: null as ReturnType<typeof spring> | null,
  })
  const drag = useRef<Drag | null>(null)
  const [isOpen, setIsOpen] = useState(false)

  useLayoutEffect(() => {
    const s = st.current
    s.paint = (x: number) => {
      s.x = x
      if (crow.current)
        crow.current.style.transform = x ? `translateX(${x}px)` : ""
      if (acts.current)
        acts.current.style.clipPath = `inset(0 0 0 ${Math.max(0, SW_W + x)}px)`
    }
    s.sp = spring(0, SPRING.swipe, s.paint)
    s.paint(0)
    return () => {
      s.sp?.stop()
      if (openRow?.el === wrap.current) openRow = null
    }
  }, [])

  const setOpen = (open: boolean, v = 0) => {
    const s = st.current
    const [k, d] = v ? SPRING.thrown : SPRING.swipe
    s.sp?.tune(k, d)
    s.sp?.set(open ? -SW_W : 0, false, v)
    s.open = open
    setIsOpen(open)
    const el = wrap.current
    if (!el) return
    if (open) {
      if (openRow && openRow.el !== el) openRow.close()
      openRow = { el, close: () => setOpen(false) }
    } else if (openRow?.el === el) openRow = null
  }

  const collapse = async () => {
    const el = wrap.current
    openRow = null
    if (!el || reduce()) return
    el.style.overflow = "hidden"
    await el
      .animate(
        [
          { height: `${el.offsetHeight}px`, opacity: 1 },
          { height: "0px", opacity: 0 },
        ],
        {
          duration: 220,
          easing: "cubic-bezier(.23,1,.32,1)",
          fill: "forwards",
        },
      )
      .finished.catch(() => undefined)
  }

  const act = (what: "read" | "hide" | "del") => {
    setOpen(false)
    if (what === "read") void toggleRead(qc, me.id, row)
    else if (what === "hide")
      void (async () => {
        try {
          await collapse()
          await hideRow(qc, me.id, row)
          toast("已隐藏")
        } catch (e) {
          if (wrap.current)
            for (const a of wrap.current.getAnimations()) a.cancel()
          toast(msgErr(e))
        }
      })()
    else askDelete(qc, me.id, row, collapse)
  }

  const down = (e: PointerEvent<HTMLButtonElement>) => {
    if (!e.isPrimary || drag.current) return
    st.current.sp?.stop()
    drag.current = {
      id: e.pointerId,
      x: e.clientX,
      y: e.clientY,
      base: st.current.x,
      drag: false,
      samples: [[performance.now(), e.clientX]],
    }
  }
  const move = (e: PointerEvent<HTMLButtonElement>) => {
    const g = drag.current
    if (!g || e.pointerId !== g.id) return
    const s = scaleF()
    const dx = (e.clientX - g.x) / s
    const dy = (e.clientY - g.y) / s
    if (!g.drag) {
      if (Math.abs(dx) > 8 && Math.abs(dx) > Math.abs(dy) * 1.3) {
        g.drag = true
        wrap.current?.classList.add("dragging")
        try {
          e.currentTarget.setPointerCapture(e.pointerId)
        } catch {
          /* capture is best effort */
        }
      } else {
        if (Math.abs(dy) > 10) {
          if (st.current.x) setOpen(st.current.x < -SW_W / 2)
          drag.current = null
        }
        return
      }
    }
    let x = g.base + dx
    if (x > 0) x = rubber(x, 24)
    else if (x < -SW_W) x = -SW_W - rubber(-SW_W - x, 40)
    st.current.paint(x)
    st.current.sp?.set(x, true)
    g.samples.push([performance.now(), e.clientX])
    if (g.samples.length > 6) g.samples.shift()
  }
  const up = (e: PointerEvent<HTMLButtonElement>) => {
    const g = drag.current
    if (!g || e.pointerId !== g.id) return
    drag.current = null
    wrap.current?.classList.remove("dragging")
    if (!g.drag) return
    suppressNextClick()
    if (e.type === "pointercancel") {
      setOpen(false)
      return
    }
    const s = scaleF()
    const [t0, x0] = g.samples[0]
    const [t1, x1] = g.samples[g.samples.length - 1]
    const v = ((x1 - x0) / s / Math.max(1, t1 - t0)) * 1000
    setOpen(Math.abs(v) > 400 ? v < 0 : st.current.x < -SW_W / 2, v)
  }

  const menu = (): MenuItem[] => [
    {
      icon: row.unread ? "read" : "unread",
      label: row.unread ? "标为已读" : "标为未读",
      onClick: () => act("read"),
    },
    { icon: "eyeoff", label: "不显示", onClick: () => act("hide") },
    "sep",
    { icon: "trash", label: "删除", danger: true, onClick: () => act("del") },
  ]
  const n = row.unread > 99 ? "99+" : String(row.unread)
  return (
    <div
      className={`swipe${isOpen ? " open" : ""}`}
      data-cid={row.key}
      ref={wrap}
      {...holdProps(menu, { label: row.title, mark: ".swipe" })}
    >
      <div className="sw-acts" ref={acts} inert={!isOpen}>
        <button
          type="button"
          className="sa read"
          tabIndex={isOpen ? 0 : -1}
          onClick={() => act("read")}
        >
          {row.unread ? "标为已读" : "标为未读"}
        </button>
        <button
          type="button"
          className="sa hide"
          tabIndex={isOpen ? 0 : -1}
          onClick={() => act("hide")}
        >
          不显示
        </button>
        <button
          type="button"
          className="sa del"
          tabIndex={isOpen ? 0 : -1}
          onClick={() => act("del")}
        >
          删除
        </button>
      </div>
      <button
        type="button"
        ref={crow}
        className={`crow${row.pinned ? " is-pinned" : ""}`}
        onPointerDown={down}
        onPointerMove={move}
        onPointerUp={up}
        onPointerCancel={up}
        onClick={() => {
          if (st.current.open) {
            setOpen(false)
            return
          }
          onOpen()
        }}
      >
        <MAv name={row.title} id={row.avId} media={row.media} />
        <div className="mid">
          <div className="nm">
            <b>{row.title}</b>
            {row.muted ? (
              <span className="mute-ic" role="img" aria-label="消息免打扰">
                <Ico n="belloff" />
              </span>
            ) : null}
          </div>
          <div className="pv">
            {row.atMe ? (
              <em className="at-me">[有人@我]</em>
            ) : row.atAll ? (
              <em className="at-me">[@所有人]</em>
            ) : null}
            <span className="pv-t">{row.preview}</span>
          </div>
        </div>
        <div className="meta">
          <span className="time">{fmtTime(row.at)}</span>
          <span className="badges">
            {row.pinned ? (
              <span className="pinned" role="img" aria-label="已置顶">
                <Ico n="pin" />
              </span>
            ) : null}
            {row.unread ? (
              <span className={`unread ${row.muted ? "mute" : ""}`}>
                <i aria-hidden="true">{n}</i>
                <span className="sr">{row.unread} 条未读</span>
              </span>
            ) : null}
          </span>
        </div>
      </button>
    </div>
  )
}

/* ---------------- 协作邀请 (pending matching invitations to me) ---------------- */
function InviteItem({ inv }: { inv: Invitation }) {
  const nav = useNav()
  const qc = useQueryClient()
  const [busy, setBusy] = useState(false)
  const decide = async (yes: boolean) => {
    if (busy) return
    setBusy(true)
    try {
      const opts = {
        path: { connection_id: inv.conn.id },
        headers: { "Idempotency-Key": clientId() },
      }
      if (yes) await MarketplaceService.acceptConnection(opts)
      else await MarketplaceService.declineConnection(opts)
      for (const k of [K.invites, K.connections, K.connChats, K.dms])
        void qc.invalidateQueries({ queryKey: k })
      if (yes) {
        await closeLayer()
        toast("已接受，可以开始聊天了", "check")
        void nav.push({ n: "chat", id: inv.conn.id, p: { kind: "conn" } })
      } else toast("已婉拒")
    } catch (e) {
      toast(msgErr(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="inv">
      <button
        type="button"
        className="pcell press"
        onClick={() =>
          void nav.push({ n: "person", p: { userId: inv.conn.requester_id } })
        }
      >
        <MAv
          name={inv.name}
          id={inv.conn.requester_id}
          media={inv.media}
          cls="sm"
        />
        <span className="nm">
          <b>{inv.name}</b>
          {inv.handle ? <small>@{inv.handle}</small> : null}
        </span>
      </button>
      <h4>想邀请你一起协作</h4>
      <p className="note">{inv.conn.initial_message}</p>
      <dl className="kv-list">
        {inv.conn.request_title ? (
          <>
            <Ico n="spark" />
            <dt>需求</dt>
            <dd>{inv.conn.request_title}</dd>
          </>
        ) : null}
        <Ico n="clock" />
        <dt>时间</dt>
        <dd>{fmtTime(inv.conn.created_at)}</dd>
      </dl>
      <div className="row2">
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
    </div>
  )
}

function Invitations() {
  const qc = useQueryClient()
  const list = useChatList().invitations
  /* looking at an invitation marks it read (the opening message's id is the connection id) */
  const unseen = list
    .filter((v) => v.unread)
    .map((v) => v.conn.id)
    .join(",")
  useEffect(() => {
    for (const id of unseen ? unseen.split(",") : [])
      void markConnRead(qc, id, id).catch(() => undefined)
  }, [unseen, qc])
  if (!list.length) return <Blank>没有待处理的协作邀请</Blank>
  return (
    <>
      {list.map((inv, i) => (
        <div key={inv.conn.id}>
          {i ? <div style={{ height: 12 }} /> : null}
          <InviteItem inv={inv} />
        </div>
      ))}
    </>
  )
}

function openInvitations() {
  openSheet({
    title: "协作邀请",
    left: null,
    right: { label: "完成", onClick: () => void closeLayer() },
    children: <Invitations />,
  })
}

/* ---------------- 创建群聊 ---------------- */
function NewGroupForm() {
  const nav = useNav()
  const qc = useQueryClient()
  const [name, setName] = useState("")
  const [intro, setIntro] = useState("")
  const busy = useRef(false)
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    const n = name.trim()
    if (!n) {
      toast("请填写名称")
      return
    }
    if (busy.current) return
    busy.current = true
    try {
      const g = (
        await CommunitiesService.postCommunity({
          body: {
            name: n,
            description: intro.trim() || null,
            kind: "GROUP",
            join_policy: "INVITE_ONLY",
            allow_tiros: true,
            history_visible_to_new_members: true,
          },
        })
      ).data
      qc.setQueryData<CommunityPublic[]>(K.groups, (l) => [
        g,
        ...(l ?? []).filter((x) => x.id !== g.id),
      ])
      void qc.invalidateQueries({ queryKey: K.groups })
      await closeLayer()
      toast("群聊已创建", "check")
      void nav.push({ n: "invite", id: g.id })
    } catch (err) {
      toast(msgErr(err))
    } finally {
      busy.current = false
    }
  }
  return (
    <form id="f-ng" onSubmit={(e) => void submit(e)}>
      <Field
        label="名称"
        value={name}
        onChange={setName}
        placeholder="如 交互设计课 · 第 3 组"
        max={30}
        autoFocus
      />
      <Field
        label="简介（选填）"
        value={intro}
        onChange={setIntro}
        area
        max={120}
      />
      <p className="foot">
        创建后会生成 6 位邀请码和二维码，群成员都可以转发。
      </p>
    </form>
  )
}

function openNewGroup() {
  openSheet({
    title: "发起群聊",
    right: { label: "创建", form: "f-ng" },
    snaps: [0.92],
    children: <NewGroupForm />,
  })
}

export function openNewMenu(el: HTMLElement, nav: Nav) {
  openMenu(
    el,
    [
      { icon: "users", label: "发起群聊", onClick: openNewGroup },
      {
        icon: "search",
        label: "找人",
        onClick: () => void nav.push({ n: "csearch" }, { fade: true }),
      },
      {
        icon: "qr",
        label: "加入群聊",
        onClick: () =>
          openMenu(
            el,
            [
              { icon: "scan", label: "扫一扫", onClick: openScanner },
              {
                icon: "key",
                label: "输入邀请码",
                onClick: () => openCodePrompt(nav),
              },
            ],
            { label: "加入群聊" },
          ),
      },
    ],
    { label: "新建" },
  )
}

/* ---------------- 消息 ---------------- */
export function MsgsScreen() {
  const nav = useNav()
  const qc = useQueryClient()
  const list = useChatList()
  const rows = list.rows.filter((r) => !r.hidden)
  useEffect(() => {
    /* a press anywhere outside the open row closes it */
    const down = (e: globalThis.PointerEvent) => {
      if (openRow && !openRow.el.contains(e.target as Node)) openRow.close()
    }
    document.addEventListener("pointerdown", down, true)
    return () => document.removeEventListener("pointerdown", down, true)
  }, [])
  const open = (r: ChatRow) => {
    if (r.kind === "group") void openGroupChat(nav, qc, r.id)
    else
      void nav.push({
        n: "chat",
        id: r.id,
        p: r.kind === "dm" ? { kind: "dm" } : { kind: "conn" },
      })
  }
  const inv = list.invitations
  const notif = useNotifUnread().data
  return (
    <>
      <RootHdr
        center={
          <button
            type="button"
            className="search-cap glass"
            onClick={() =>
              void nav.push(
                { n: "search", p: { scope: "msgs" } },
                { fade: true },
              )
            }
          >
            <Ico n="search" />
            <span>搜索聊天记录</span>
          </button>
        }
        right={
          <Circle
            icon="plus"
            label="新建"
            menu
            onClick={(el) => openNewMenu(el, nav)}
          />
        }
      />
      <div className="scroll tg" id="pg-chats">
        {notif?.has_social ? (
          <button
            type="button"
            className="crow inv-row"
            onClick={() => void nav.push({ n: "notifs", id: "social" })}
          >
            <div className="av inv-av">
              <Ico n="person" />
            </div>
            <div className="mid">
              <div className="nm">
                <b>新关注</b>
              </div>
              <div className="pv">关注你的人、进群申请和协作邀请</div>
            </div>
            <div className="meta">
              {notif.social ? (
                <span className="badges">
                  <span className="unread">
                    <i>{notif.social}</i>
                  </span>
                </span>
              ) : null}
            </div>
          </button>
        ) : null}
        {inv.length ? (
          <button
            type="button"
            className="crow inv-row"
            onClick={openInvitations}
          >
            <div className="av inv-av">
              <Ico n="spark" />
            </div>
            <div className="mid">
              <div className="nm">
                <b>协作邀请</b>
              </div>
              <div className="pv">
                {inv[0].name}：{inv[0].conn.initial_message}
              </div>
            </div>
            <div className="meta">
              <span className="time">{fmtTime(inv[0].conn.created_at)}</span>
              {inv.some((v) => v.unread) ? (
                <span className="badges">
                  <span className="unread">
                    <i>{inv.filter((v) => v.unread).length}</i>
                  </span>
                </span>
              ) : null}
            </div>
          </button>
        ) : null}
        <div id="chatlist">
          {list.loading && !rows.length ? (
            <Loading />
          ) : list.error && !rows.length ? (
            <ErrorBlank error={list.error} retry={list.refetch} />
          ) : rows.length ? (
            rows.map((r) => (
              <SwipeRow key={r.key} row={r} onOpen={() => open(r)} />
            ))
          ) : (
            <div className="blank">还没有消息</div>
          )}
        </div>
      </div>
    </>
  )
}

/* ---------------- 我的群聊 ---------------- */
export function JoinedScreen() {
  const nav = useNav()
  const qc = useQueryClient()
  const q = useGroups()
  const gs = liveGroups(q.data).sort((a, b) =>
    zhCompare(a.my_alias || a.name, b.my_alias || b.name),
  )
  return (
    <>
      <NavBar t="群聊" s={q.data ? `${gs.length} 个` : undefined} />
      <div className="scroll">
        {q.isLoading ? (
          <Loading />
        ) : q.error ? (
          <ErrorBlank error={q.error} retry={() => void q.refetch()} />
        ) : gs.length ? (
          <div className="list">
            {gs.map((g) => {
              const role = roleName(g.my_role)
              return (
                <button
                  type="button"
                  key={g.id}
                  className="crow compact press"
                  onClick={() => void openGroupChat(nav, qc, g.id)}
                >
                  <Av name={g.my_alias || g.name} id={g.id} />
                  <div className="mid">
                    <div className="nm">
                      <b>{g.my_alias || g.name}</b>
                      {g.my_mute_mode && g.my_mute_mode !== "NONE" ? (
                        <Ico n="belloff" />
                      ) : null}
                    </div>
                    <div className="pv">
                      {g.member_count} 位成员{role ? ` · ${role}` : ""}
                    </div>
                  </div>
                </button>
              )
            })}
          </div>
        ) : (
          <Blank title="还没有加入群聊">可以用邀请码或扫一扫加入</Blank>
        )}
      </div>
    </>
  )
}
