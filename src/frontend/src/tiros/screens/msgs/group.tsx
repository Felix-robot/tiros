/* 群聊信息 (V9 group), 成员 (members, A–Z), 管理 (manage), 群二维码 (invite: the 6-digit code, QR, revoke, history),
   聊天设置 (chatinfo for direct and matching chats). */
import {
  type QueryClient,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { type PointerEvent, type ReactNode, useRef, useState } from "react"
import {
  CommunitiesService,
  type CommunityPublic,
  type CommunityUpdate,
  MessagingService,
} from "@/client"
import { useGroupPlan } from "../../api/billing"
import { useMe } from "../../api/me"
import { Ico } from "../../core/icons"
import {
  Av,
  Blank,
  Circle,
  ErrorBlank,
  Loading,
  NavBar,
  NRow,
  SearchField,
  TRow,
} from "../../core/kit"
import {
  closeLayer,
  type MenuItem,
  openAlert,
  openLayer,
  openMenu,
  openPicker,
  openPrompt,
  openSheet,
  Sheet,
  toast,
} from "../../core/layers"
import { type Route, useNav } from "../../core/nav"
import { azGroups, initialOf, norm } from "../../core/util"
import { BriefRow } from "./brief"
import {
  chatKey,
  httpStatus,
  isAdmin,
  K,
  localOf,
  monthDay,
  ms,
  msgErr,
  patchDmSetting,
  patchGroupCache,
  patchMySetting,
  roleName,
  roomQuery,
  type ShareInfo,
  setLocal,
  shareJson,
  shareText,
  useDirectory,
  useGroup,
  useLocal,
  useMySetting,
} from "./data"
import { OrgAdminRows, TeamsRow } from "./org"
import { GroupSkillsRow } from "./skills"
import { pickFile, QrSvg, saveQr } from "./qr"
import { useChatList } from "./rows"
import { openShare, refreshLists, sendToChat, useFriendRows } from "./share"
import { MAv } from "./ui"

/* ---------------- chat background (this device) ---------------- */
const BG_OPTS = [
  { id: "default", label: "默认" },
  { id: "warm", label: "暖灰" },
  { id: "tint", label: "强调色浅底" },
  { id: "dusk", label: "深灰" },
  { id: "img", label: "相册中的照片", sub: "从系统相册选择一张" },
]
export const bgLabel = (k?: string) =>
  BG_OPTS.find((o) => o.id === (k || "default"))?.label ?? "默认"
async function shrinkImage(f: File, max: number): Promise<string> {
  const bmp = await createImageBitmap(f)
  const s = Math.min(1, max / Math.max(bmp.width, bmp.height))
  const c = document.createElement("canvas")
  c.width = Math.round(bmp.width * s)
  c.height = Math.round(bmp.height * s)
  c.getContext("2d")?.drawImage(bmp, 0, 0, c.width, c.height)
  bmp.close()
  return c.toDataURL("image/jpeg", 0.8)
}
export async function chooseBackground(uid: string, key: string) {
  const v = await openPicker(
    "聊天背景",
    BG_OPTS,
    localOf(uid, key).bg ?? "default",
  )
  if (!v) return
  if (v === "img") {
    const f = await pickFile("image/png,image/jpeg,image/webp")
    if (!f) return
    try {
      setLocal(uid, key, { bg: "img", bgImg: await shrinkImage(f, 1080) })
    } catch {
      toast("无法读取这张图片")
      return
    }
  } else setLocal(uid, key, { bg: v, bgImg: undefined })
  toast("已设置聊天背景", "check")
}

/** 清空聊天记录 for a group: everything up to the newest message stays hidden on this device */
async function clearGroupChat(qc: QueryClient, uid: string, cid: string) {
  const room = await qc.fetchQuery(roomQuery(cid))
  if (!room) return
  const items = (
    await MessagingService.getMessages({
      path: { room_id: room.id },
      query: { limit: 1 },
    })
  ).data.items
  setLocal(uid, chatKey("group", cid), {
    clearedSeq: items[items.length - 1]?.seq ?? 0,
  })
  toast("已清空")
}

/* ---------------- saving group information (name, intro, permissions) ---------------- */
function applyGroup(qc: QueryClient, g: CommunityPublic) {
  patchGroupCache(qc, g.id, {
    name: g.name,
    description: g.description,
    version: g.version,
    allow_tiros: g.allow_tiros,
    history_visible_to_new_members: g.history_visible_to_new_members,
    invite_policy: g.invite_policy,
    member_count: g.member_count,
    status: g.status,
    updated_at: g.updated_at,
  })
}
async function saveGroup(
  qc: QueryClient,
  g: CommunityPublic,
  patch: CommunityUpdate,
) {
  const send = async (v: number) =>
    (
      await CommunitiesService.patchCommunity({
        path: { community_id: g.id },
        headers: { "if-match": `"${v}"` },
        body: patch,
      })
    ).data
  let res: CommunityPublic
  try {
    res = await send(g.version)
  } catch (e) {
    if (httpStatus(e) !== 412) throw e
    const fresh = (
      await CommunitiesService.getCommunity({ path: { community_id: g.id } })
    ).data
    res = await send(fresh.version)
  }
  applyGroup(qc, res)
}
const save = (
  qc: QueryClient,
  g: CommunityPublic,
  patch: CommunityUpdate,
  ok = "已保存",
) =>
  saveGroup(qc, g, patch).then(
    () => toast(ok, "check"),
    (e) => toast(msgErr(e)),
  )

function gone(qc: QueryClient, cid: string) {
  qc.setQueryData<CommunityPublic[]>(K.groups, (l) =>
    l?.filter((x) => x.id !== cid),
  )
  qc.removeQueries({ queryKey: K.group(cid) })
  refreshLists(qc)
}

/* ---------------- 群聊信息 ---------------- */
const MUTE_OPTS = [
  {
    id: "IMPORTANT",
    label: "仅通知重要消息",
    sub: "@我、@所有人 的消息仍会提醒",
  },
  { id: "SILENT", label: "不通知任何消息", sub: "" },
] as const

export function GroupScreen({ r }: { r: Route }) {
  const cid = String(r.id ?? "")
  const nav = useNav()
  const qc = useQueryClient()
  const me = useMe()
  const gq = useGroup(cid)
  const st = useMySetting(cid).data
  const dir = useDirectory(cid).data
  const g = gq.data
  if (!g || g.status === "ARCHIVED")
    return (
      <>
        <div className="scroll info-scroll">
          {gq.isLoading ? (
            <Loading />
          ) : (
            <Blank title="群聊不存在">群聊可能已解散，或你已退出。</Blank>
          )}
        </div>
        <NavBar t="" />
      </>
    )
  const admin = isAdmin(g)
  const owner = g.my_role === "OWNER"
  const alias = st?.alias ?? g.my_alias ?? ""
  const title = alias || g.name
  const pinned = st?.pinned ?? !!g.my_pinned
  const mute = st?.mute_mode ?? g.my_mute_mode ?? "NONE"
  const nickname = st?.nickname ?? ""
  const others = (dir ?? []).filter((m) => m.user_id !== me.id).slice(0, 6)

  const setting = (patch: Parameters<typeof patchMySetting>[2], ok?: string) =>
    patchMySetting(qc, cid, patch).then(
      () => {
        if (ok) toast(ok, "check")
      },
      (e) => toast(msgErr(e)),
    )
  const editAlias = async () => {
    const v = await openPrompt({
      title: "群备注",
      value: alias,
      placeholder: g.name,
      max: 30,
      hint: "只有你能看到，会代替名称显示在你的消息列表里",
    })
    if (v != null) await setting({ alias: v.trim() }, "已保存")
  }
  const editNick = async () => {
    const v = await openPrompt({
      title: "我在本群的昵称",
      value: nickname,
      placeholder: me.name,
      max: 20,
      hint: "本群成员会看到这个昵称",
    })
    if (v == null) return
    await setting({ nickname: v.trim() }, "已保存")
    void qc.invalidateQueries({ queryKey: K.dir(cid) })
  }
  const rename = async () => {
    const v = await openPrompt({
      title: "修改群聊名称",
      value: g.name,
      max: 30,
      hint: "所有成员都会看到新名称",
      validate: (x) => (x.trim() ? null : "请填写名称"),
    })
    if (v != null && v.trim() !== g.name) await save(qc, g, { name: v.trim() })
  }
  const editIntro = async () => {
    const v = await openPrompt({
      title: "群简介",
      value: g.description ?? "",
      multiline: true,
      max: 200,
      placeholder: "介绍一下这个群聊",
    })
    if (v != null) await save(qc, g, { description: v.trim() || null })
  }
  const leave = () =>
    openAlert(`退出「${title}」？`, "退出后将不再收到消息。", [
      { label: "取消" },
      {
        label: "退出群聊",
        style: "danger",
        onClick: () =>
          void CommunitiesService.postLeaveCommunity({
            path: { community_id: cid },
          }).then(
            () => {
              gone(qc, cid)
              nav.switchTab("msgs")
              toast("已退出群聊")
            },
            (e) => toast(msgErr(e)),
          ),
      },
    ])
  const dissolve = () =>
    openAlert(
      `解散「${g.name}」？`,
      "所有成员会被移出，聊天记录将无法查看，无法恢复。",
      [
        { label: "取消" },
        {
          label: "解散群聊",
          style: "danger",
          onClick: () =>
            void CommunitiesService.postArchiveCommunity({
              path: { community_id: cid },
            }).then(
              () => {
                gone(qc, cid)
                nav.switchTab("msgs")
                toast("群聊已解散")
              },
              (e) => toast(msgErr(e)),
            ),
        },
      ],
    )
  const clear = () =>
    openAlert(
      "清空聊天记录？",
      "这个对话里的消息会从这台设备删除，无法恢复。",
      [
        { label: "取消" },
        {
          label: "清空",
          style: "danger",
          onClick: () =>
            void clearGroupChat(qc, me.id, cid).catch((e) => toast(msgErr(e))),
        },
      ],
    )

  return (
    <>
      <div className="scroll info-scroll">
        <div className="p-hero">
          <div className="av-edit">
            <Av name={title} id={g.id} cls="lg" />
            <button
              type="button"
              className="pencil glass"
              aria-label={admin ? "编辑名称和备注" : "修改群备注"}
              aria-haspopup="menu"
              onClick={(e) =>
                admin
                  ? openMenu(e.currentTarget, [
                      {
                        icon: "edit",
                        label: "修改名称",
                        onClick: () => void rename(),
                      },
                      {
                        icon: "idcard",
                        label: "修改群备注",
                        onClick: () => void editAlias(),
                      },
                    ])
                  : void editAlias()
              }
            >
              <Ico n="edit" />
            </button>
          </div>
          <h1>{title}</h1>
          {alias ? <p className="sub">群聊名称 · {g.name}</p> : null}
        </div>
        <div className="p-body">
          {admin ? (
            <button
              type="button"
              className="card press intro"
              style={{ width: "100%", textAlign: "left" }}
              onClick={() => void editIntro()}
            >
              <div className="sec-h">
                <h3>群简介</h3>
                <span className="ed">
                  <Ico n="edit" />
                </span>
              </div>
              {g.description ? (
                <p className="body-t">{g.description}</p>
              ) : (
                <p className="empty">添加群简介</p>
              )}
            </button>
          ) : (
            <div className="card">
              <div className="sec-h">
                <h3>群简介</h3>
              </div>
              {g.description ? (
                <p className="body-t">{g.description}</p>
              ) : (
                <p className="empty">暂无</p>
              )}
            </div>
          )}
          <BriefRow cid={cid} />
          <TeamsRow cid={cid} />
          <GroupSkillsRow cid={cid} />
          <button
            type="button"
            className="card press"
            style={{ width: "100%", textAlign: "left" }}
            onClick={() => void nav.push({ n: "members", id: cid })}
          >
            <div className="sec-h" style={{ marginBottom: 10 }}>
              <h3>成员 {g.member_count}</h3>
              <span style={{ color: "var(--muted)", display: "flex" }}>
                <Ico n="chev" />
              </span>
            </div>
            <div className="stack">
              <Av name={me.name} self src={me.avatarUrl} />
              {others.map((m) => (
                <MAv
                  key={m.user_id}
                  name={m.display_name}
                  id={m.user_id}
                  media={m.avatar_media_id}
                />
              ))}
            </div>
          </button>
          <div className="glist icons">
            <NRow
              icon="search"
              t="查找聊天内容"
              onClick={() =>
                void nav.push(
                  { n: "msearch", p: { target: cid, title } },
                  { fade: true },
                )
              }
            />
            <NRow
              icon="wallpaper"
              t="设置聊天背景"
              onClick={() =>
                void chooseBackground(me.id, chatKey("group", cid))
              }
            />
            <NRow
              icon="qr"
              t="二维码"
              onClick={() => void nav.push({ n: "invite", id: cid })}
            />
            {admin ? (
              <NRow
                icon="gear"
                t="管理"
                onClick={() => void nav.push({ n: "manage", id: cid })}
              />
            ) : null}
          </div>
          <div className="glist">
            <TRow
              t="置顶聊天"
              on={pinned}
              onChange={(v) =>
                void setting({ pinned: v }, v ? "已置顶" : "已取消置顶")
              }
            />
            <TRow
              t="消息免打扰"
              on={mute !== "NONE"}
              onChange={(v) =>
                void setting({ mute_mode: v ? "IMPORTANT" : "NONE" })
              }
            />
            {mute !== "NONE"
              ? MUTE_OPTS.map((o) => (
                  <button
                    type="button"
                    key={o.id}
                    className="row press opt"
                    aria-pressed={mute === o.id}
                    onClick={() =>
                      mute !== o.id && void setting({ mute_mode: o.id })
                    }
                  >
                    <span className="tx">
                      <b>{o.label}</b>
                      {o.sub ? <small>{o.sub}</small> : null}
                    </span>
                    <span className={`rad ${mute === o.id ? "on" : ""}`}>
                      {mute === o.id ? <Ico n="check" /> : null}
                    </span>
                  </button>
                ))
              : null}
          </div>
          <div className="glist">
            <NRow
              t="我在本群的昵称"
              val={nickname || me.name}
              onClick={() => void editNick()}
            />
            <NRow
              t="群备注"
              val={alias || "未设置"}
              sub="只有你能看到"
              onClick={() => void editAlias()}
            />
          </div>
          <div className="glist">
            <button
              type="button"
              className="row center press strong"
              onClick={clear}
            >
              <span className="tx" style={{ flex: "none" }}>
                <b>清空聊天记录</b>
              </span>
            </button>
          </div>
          <div className="glist">
            <button
              type="button"
              className="row center danger press strong"
              onClick={owner ? dissolve : leave}
            >
              <span className="tx" style={{ flex: "none" }}>
                <b>{owner ? "解散群聊" : "退出群聊"}</b>
              </span>
            </button>
          </div>
        </div>
      </div>
      <NavBar t="" />
    </>
  )
}

/* ---------------- 成员 ---------------- */
export function MembersScreen({ r }: { r: Route }) {
  const cid = String(r.id ?? "")
  const nav = useNav()
  const qc = useQueryClient()
  const me = useMe()
  const g = useGroup(cid).data
  const dq = useDirectory(cid)
  const [q, setQ] = useState("")
  const scroll = useRef<HTMLDivElement>(null)
  const lastL = useRef("")
  const manage = isAdmin(g)
  const owner = g?.my_role === "OWNER"
  const nq = norm(q)
  const all = dq.data ?? []
  const shown = nq
    ? all.filter(
        (m) =>
          norm(m.display_name + (m.handle ?? "")).includes(nq) ||
          initialOf(m.display_name).toLowerCase() === nq,
      )
    : all
  const groups = azGroups(shown, (m) => m.display_name)
  const sid = (L: string) => `mz-${L === "#" ? "hash" : L}`
  const jump = (L: string) => {
    const sec = document.getElementById(sid(L))
    if (scroll.current && sec) scroll.current.scrollTop = sec.offsetTop - 108
  }
  const slide = (e: PointerEvent<HTMLElement>) => {
    if (!(e.buttons & 1)) return
    const b = document.elementFromPoint(
      e.clientX,
      e.clientY,
    ) as HTMLElement | null
    const L = b?.dataset.l
    if (L && b?.parentElement === e.currentTarget && lastL.current !== L) {
      lastL.current = L
      jump(L)
    }
  }
  const setRole = (uid: string, role: "MODERATOR" | "MEMBER") =>
    void CommunitiesService.patchCommunityMember({
      path: { community_id: cid, user_id: uid },
      body: { role },
    }).then(
      () => {
        void qc.invalidateQueries({ queryKey: K.dir(cid) })
        toast(role === "MODERATOR" ? "已设为管理员" : "已取消管理员", "check")
      },
      (e) => toast(msgErr(e)),
    )
  const remove = (uid: string, name: string) =>
    openAlert(
      `将 ${name} 移出并禁止再加入？`,
      "对方会被移出群聊，并且不能再用邀请码加入。",
      [
        { label: "取消" },
        {
          label: "移出",
          style: "danger",
          onClick: () =>
            void CommunitiesService.postBanCommunityMember({
              path: { community_id: cid, user_id: uid },
            }).then(
              () => {
                void qc.invalidateQueries({ queryKey: K.dir(cid) })
                void qc.invalidateQueries({ queryKey: K.group(cid) })
                void qc.invalidateQueries({ queryKey: K.groups })
                toast("已移出")
              },
              (e) => toast(msgErr(e)),
            ),
        },
      ],
    )
  /* every member can see and forward the code (12-10 product decision; invite policy is off) */
  const canInvite = !!g
  return (
    <>
      <NavBar
        t="成员"
        s={g ? `${g.member_count} 人` : undefined}
        right={
          canInvite ? (
            <Circle
              icon="plus"
              label="邀请成员"
              onClick={() => g && openInviteSheet(g)}
            />
          ) : undefined
        }
      />
      <div className="scroll mem-scroll" ref={scroll}>
        <SearchField value={q} onChange={setQ} placeholder="搜索成员" />
        {dq.isLoading ? (
          <Loading />
        ) : dq.error ? (
          <ErrorBlank error={dq.error} retry={() => void dq.refetch()} />
        ) : !groups.length ? (
          <div className="blank">没有找到</div>
        ) : (
          groups.map(([L, ms]) => (
            <div className="az-sec" id={sid(L)} key={L}>
              <div className="az-h">{L}</div>
              <div className="list">
                {ms.map((m) => {
                  const mine = m.user_id === me.id
                  const rl = roleName(m.role)
                  const items: MenuItem[] = []
                  if (!mine && owner && m.role !== "OWNER")
                    items.push(
                      m.role === "MODERATOR"
                        ? {
                            icon: "person",
                            label: "取消管理员",
                            onClick: () => setRole(m.user_id, "MEMBER"),
                          }
                        : {
                            icon: "crown",
                            label: "设为管理员",
                            onClick: () => setRole(m.user_id, "MODERATOR"),
                          },
                    )
                  if (
                    !mine &&
                    ((owner && m.role !== "OWNER") ||
                      (g?.my_role === "MODERATOR" && m.role === "MEMBER"))
                  )
                    items.push({
                      icon: "removeuser",
                      label: "移出群聊",
                      danger: true,
                      onClick: () => remove(m.user_id, m.display_name),
                    })
                  return (
                    <div
                      className={`mrow ${manage ? "has-m" : ""}`}
                      key={m.user_id}
                    >
                      <button
                        type="button"
                        className="pcell press"
                        onClick={() =>
                          void nav.push(
                            mine
                              ? { n: "me" }
                              : m.handle
                                ? { n: "person", id: m.handle }
                                : { n: "person", p: { userId: m.user_id } },
                          )
                        }
                      >
                        {mine ? (
                          <Av name={me.name} self src={me.avatarUrl} />
                        ) : (
                          <MAv
                            name={m.display_name}
                            id={m.user_id}
                            media={m.avatar_media_id}
                          />
                        )}
                        <span className="nm">
                          <b>
                            <span className="n">{m.display_name}</span>
                            {mine ? <span className="kind">我</span> : null}
                            {rl ? <span className="role">{rl}</span> : null}
                          </b>
                          {m.institution || m.headline ? (
                            <small>
                              {[m.institution, m.headline]
                                .filter(Boolean)
                                .join(" · ")}
                            </small>
                          ) : m.handle ? (
                            <small>@{m.handle}</small>
                          ) : null}
                        </span>
                      </button>
                      <span className="mr-act" />
                      {manage ? (
                        <span className="mr-m">
                          {items.length ? (
                            <button
                              type="button"
                              className="icon-btn"
                              aria-label={`管理 ${m.display_name}`}
                              aria-haspopup="menu"
                              onClick={(e) =>
                                openMenu(e.currentTarget, items, {
                                  label: m.display_name,
                                })
                              }
                            >
                              <Ico n="more" />
                            </button>
                          ) : null}
                        </span>
                      ) : null}
                    </div>
                  )
                })}
              </div>
            </div>
          ))
        )}
      </div>
      {groups.length > 1 ? (
        <nav className="az" aria-label="按字母跳转" onPointerMove={slide}>
          {groups.map(([L]) => (
            <button
              type="button"
              key={L}
              data-l={L}
              aria-label={`跳到 ${L}`}
              onClick={() => jump(L)}
            >
              {L}
            </button>
          ))}
        </nav>
      ) : null}
    </>
  )
}

/* 邀请成员 (V9 openInvite): send the invitation to people I can message, or hand out the link, code and QR */
function InviteSheet({ g }: { g: CommunityPublic }) {
  const qc = useQueryClient()
  const list = useChatList()
  const dir = useDirectory(g.id).data
  const inv = useQuery({
    queryKey: K.invite(g.id),
    queryFn: async () =>
      (
        await CommunitiesService.getCurrentInviteCode({
          path: { community_id: g.id },
        })
      ).data,
  })
  const [q, setQ] = useState("")
  const [sel, setSel] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const members = new Set((dir ?? []).map((m) => m.user_id))
  const seen = new Set<string>()
  const people = list.rows.filter((r) => {
    if (
      r.kind === "group" ||
      !r.peerId ||
      !r.canSend ||
      members.has(r.peerId) ||
      seen.has(r.peerId)
    )
      return false
    seen.add(r.peerId)
    return true
  })
  /* 好友 (互相关注) I have not talked to yet: the invitation opens the conversation */
  const friends = useFriendRows(list.rows)
  for (const f of friends)
    if (!members.has(f.peerId ?? "") && !seen.has(f.peerId ?? "")) {
      seen.add(f.peerId ?? "")
      people.push(f)
    }
  const nq = norm(q)
  const shown = nq ? people.filter((r) => norm(r.title).includes(nq)) : people
  const link = inv.data?.join_url ?? ""
  const code = inv.data?.code ?? ""
  const copy = (t: string, ok: string) =>
    void navigator.clipboard?.writeText(t).then(
      () => toast(ok, "check"),
      () => toast("无法访问剪贴板，请手动复制"),
    )
  const send = async () => {
    if (busy || !sel.length || !link) return
    setBusy(true)
    /* an invitation is a group card, not a bare link */
    const info: ShareInfo = {
      kind: "group",
      id: g.id,
      title: g.name,
      sub: `群聊 · 邀请码 ${code}`,
      link,
      note: `邀请你加入群聊。也可以在「加入群聊 › 输入邀请码」里输入 ${code}`,
    }
    const text = shareText(info)
    const json = shareJson(info)
    const targets = people.filter((r) => sel.includes(r.key))
    const res = await Promise.allSettled(
      targets.map((r) => sendToChat(qc, r, text, json)),
    )
    refreshLists(qc)
    setBusy(false)
    const ok = res.filter((x) => x.status === "fulfilled").length
    const failed = res.find(
      (x): x is PromiseRejectedResult => x.status === "rejected",
    )
    if (!failed) {
      await closeLayer()
      toast(`已把邀请发给 ${ok} 位好友`, "check")
    } else
      toast(
        ok
          ? `已发给 ${ok} 位；其余没有发出：${msgErr(failed.reason)}`
          : msgErr(failed.reason),
      )
  }
  return (
    <SheetFrame
      title="邀请成员"
      right={{
        label: sel.length ? `邀请（${sel.length}）` : "邀请",
        disabled: !sel.length || busy || !link,
        onClick: () => void send(),
      }}
    >
      <SearchField value={q} onChange={setQ} placeholder="搜索好友" />
      <div className="glist checks">
        {shown.length ? (
          shown.map((r) => {
            const on = sel.includes(r.key)
            return (
              <label className="row check-row" key={r.key}>
                <input
                  className="sr"
                  type="checkbox"
                  checked={on}
                  onChange={() =>
                    setSel((s) =>
                      on ? s.filter((k) => k !== r.key) : [...s, r.key],
                    )
                  }
                />
                <span className="cbx" aria-hidden="true">
                  <Ico n="check" />
                </span>
                <Av name={r.title} id={r.avId} cls="sm" />
                <span className="tx">
                  <b>{r.title}</b>
                  {r.handle ? <small>@{r.handle}</small> : null}
                </span>
              </label>
            )
          })
        ) : (
          <div className="row">
            <span className="tx">
              <b className="dim">
                {q
                  ? "没有匹配的好友"
                  : people.length
                    ? ""
                    : "可以发消息的人都已在群里"}
              </b>
            </span>
          </div>
        )}
      </div>
      <div className="sec-title">
        <span>邀请链接</span>
      </div>
      <div className="glist icons">
        <div className="row">
          <span className="gi">
            <Ico n="link" />
          </span>
          <span className="tx">
            <b className="mono">{link.replace(/^https?:\/\//, "") || "…"}</b>
          </span>
          <button
            type="button"
            className="link"
            disabled={!link}
            onClick={() => copy(link, "链接已复制")}
          >
            复制
          </button>
        </div>
        <div className="row">
          <span className="gi">
            <Ico n="key" />
          </span>
          <span className="tx">
            <b>邀请码</b>
            <small>{code || "…"} · 在「加入群聊 › 输入邀请码」里输入</small>
          </span>
          <button
            type="button"
            className="link"
            disabled={!code}
            onClick={() => copy(code, "邀请码已复制")}
          >
            复制
          </button>
        </div>
      </div>
      <div className="sec-title">
        <span>二维码</span>
      </div>
      <div className="qr-inline card">
        {link ? <QrSvg text={link} size={168} /> : <span className="qr" />}
        <div>
          <b>{g.my_alias || g.name}</b>
          <small>扫码即可加入</small>
          <div className="row2">
            <button
              type="button"
              className="btn gray sm"
              disabled={!link}
              onClick={() => saveQr(link, `${g.name}-二维码.png`, g.name)}
            >
              <Ico n="download" />
              保存
            </button>
            <button
              type="button"
              className="btn tinted sm"
              disabled={!link}
              onClick={() =>
                void closeLayer().then(() =>
                  openShare({
                    kind: "group",
                    id: g.id,
                    title: g.my_alias || g.name,
                    sub: `群聊 · ${g.member_count} 位成员 · 邀请码 ${code}`,
                    link,
                  }),
                )
              }
            >
              <Ico n="share" />
              分享
            </button>
          </div>
        </div>
      </div>
      {inv.error ? <p className="foot">{msgErr(inv.error)}</p> : null}
    </SheetFrame>
  )
}
/** a sheet whose header button follows the content's state */
function SheetFrame({
  title,
  right,
  children,
}: {
  title: string
  right: { label: string; disabled?: boolean; onClick: () => void }
  children: ReactNode
}) {
  return (
    <Sheet title={title} right={right} snaps={[0.92]}>
      {children}
    </Sheet>
  )
}
export function openInviteSheet(g: CommunityPublic) {
  openLayer(<InviteSheet g={g} />, "sheet")
}

/* ---------------- 管理 ---------------- */
export function ManageScreen({ r }: { r: Route }) {
  const cid = String(r.id ?? "")
  const nav = useNav()
  const qc = useQueryClient()
  const g = useGroup(cid).data
  const plan = useGroupPlan(g && isAdmin(g) ? cid : undefined)
  if (!g || !isAdmin(g))
    return (
      <>
        <NavBar t="管理" />
        <div className="scroll">
          {g ? <div className="blank">只有管理员可以管理</div> : <Loading />}
        </div>
      </>
    )
  return (
    <>
      <NavBar t="管理" />
      <div className="scroll">
        <div className="cap">成员</div>
        <div className="glist">
          <NRow
            t="成员管理"
            val={`${g.member_count} 人`}
            onClick={() => void nav.push({ n: "members", id: cid })}
          />
        </div>
        <div className="cap">权限</div>
        <div className="glist">
          <TRow
            t="新成员可查看历史消息"
            on={g.history_visible_to_new_members}
            onChange={(v) =>
              void save(qc, g, { history_visible_to_new_members: v })
            }
          />
          <TRow
            t="允许 @Tiro 在群里找人"
            sub="Tiro 查看成员公开的主页标签与供需名片"
            on={g.allow_tiros}
            onChange={(v) => void save(qc, g, { allow_tiros: v })}
          />
          <NRow
            t="机器人技能 (Skills) 与飞书联动"
            sub="自定义 @Tiro 技能、飞书群推送、多维表格与外部 API"
            onClick={() => void nav.push({ n: "skills", id: cid })}
          />
        </div>
        <OrgAdminRows cid={cid} />
        <div className="cap">群套餐</div>
        <div className="glist">
          <NRow
            t="群套餐"
            sub={`成员 ${plan.data?.member_count ?? g.member_count} / ${plan.data?.max_members ?? "–"}`}
            val={
              plan.data
                ? plan.data.plans.map((e) => e.plan_name).join("、") || "免费群"
                : ""
            }
            onClick={() => void nav.push({ n: "plan", p: { cid } })}
            cls="mg-plan"
          />
        </div>
      </div>
    </>
  )
}

/* ---------------- 群二维码: code, QR, save, share; admins revoke and see earlier codes ---------------- */
const CODE_STATUS: Record<string, string> = {
  ACTIVE: "有效",
  REVOKED: "已撤销",
  EXPIRED: "已过期",
  EXHAUSTED: "已用完",
}
function History({ cid }: { cid: string }) {
  const q = useQuery({
    queryKey: K.inviteHistory(cid),
    staleTime: 0,
    queryFn: async () =>
      (
        await CommunitiesService.getInviteCodeHistory({
          path: { community_id: cid },
        })
      ).data,
  })
  if (q.isLoading) return <Loading />
  if (q.error)
    return <ErrorBlank error={q.error} retry={() => void q.refetch()} />
  if (!q.data?.length) return <div className="blank">还没有邀请码</div>
  return (
    <div className="glist">
      {q.data.map((c) => (
        <div className="row" key={c.code + c.created_at}>
          <span className="tx">
            <b className="mono-s">{c.code}</b>
            <small>
              {monthDay(ms(c.created_at))} 生成 · 累计扫码入群 {c.used_count} 人
            </small>
          </span>
          <span className="val">{CODE_STATUS[c.status] ?? "不可用"}</span>
        </div>
      ))}
    </div>
  )
}

export function InviteScreen({ r }: { r: Route }) {
  const cid = String(r.id ?? "")
  const qc = useQueryClient()
  const g = useGroup(cid).data
  const plan = useGroupPlan(cid).data
  const maxMembers = plan?.max_members ?? 200
  const q = useQuery({
    queryKey: K.invite(cid),
    staleTime: 0,
    refetchOnMount: "always",
    queryFn: async () =>
      (
        await CommunitiesService.getCurrentInviteCode({
          path: { community_id: cid },
        })
      ).data,
  })
  const inv = q.data
  const title = g ? g.my_alias || g.name : "群聊"
  const copy = (t: string, ok: string) =>
    void navigator.clipboard?.writeText(t).then(
      () => toast(ok, "check"),
      () => toast("无法访问剪贴板，请手动复制"),
    )
  const share = () =>
    inv &&
    openShare({
      kind: "group",
      id: cid,
      title,
      sub: `群聊 · ${g?.member_count ?? 0} 位成员 · 邀请码 ${inv.code}`,
      link: inv.join_url,
    })
  const revoke = () =>
    openAlert(
      "撤销邀请？",
      "撤销后，该邀请码和二维码将立即失效，并自动生成新的邀请码。",
      [
        { label: "取消" },
        {
          label: "撤销",
          style: "danger",
          onClick: () =>
            void CommunitiesService.postRevokeInviteCode({
              path: { community_id: cid },
            }).then(
              (res) => {
                qc.setQueryData(K.invite(cid), res.data)
                void qc.invalidateQueries({ queryKey: K.inviteHistory(cid) })
                toast("已撤销，新的邀请码已生成", "check")
              },
              (e) => toast(msgErr(e)),
            ),
        },
      ],
    )
  const more = (el: HTMLButtonElement) => {
    if (!inv) return
    const items: MenuItem[] = [
      { icon: "share", label: "分享", onClick: share },
      {
        icon: "link",
        label: "复制邀请链接",
        onClick: () => copy(inv.join_url, "链接已复制"),
      },
    ]
    if (isAdmin(g))
      items.push({
        icon: "history",
        label: "历史邀请码",
        onClick: () =>
          openSheet({
            title: "历史邀请码",
            left: null,
            right: { label: "完成", onClick: () => void closeLayer() },
            children: <History cid={cid} />,
          }),
      })
    if (inv.can_revoke)
      items.push("sep", {
        icon: "refresh",
        label: "撤销并重新生成",
        danger: true,
        onClick: revoke,
      })
    openMenu(el, items, { label: "二维码" })
  }
  return (
    <>
      <NavBar
        t="群二维码"
        right={<Circle icon="more" label="更多" menu onClick={more} />}
      />
      <div className="scroll qr-scroll">
        {q.isLoading ? (
          <Loading />
        ) : q.error || !inv ? (
          <ErrorBlank error={q.error} retry={() => void q.refetch()} />
        ) : (
          <>
            <div className="qr-page">
              <div className="qr-who">
                <Av name={title} id={cid} cls="lg" />
                <span>
                  <b>{title}</b>
                  <small>
                    群聊 · {g?.member_count ?? 0} / {maxMembers} 位成员
                  </small>
                </span>
              </div>
              <div className="qr-box">
                <QrSvg text={inv.join_url} size={248} />
              </div>
              <p className="qr-hint">用 Tiros 扫一扫加入</p>
              <div
                style={{
                  alignSelf: "stretch",
                  display: "flex",
                  alignItems: "center",
                  gap: 12,
                }}
              >
                <span
                  style={{
                    flex: 1,
                    minWidth: 0,
                    display: "flex",
                    flexDirection: "column",
                  }}
                >
                  <small
                    style={{ fontSize: "var(--t-cap)", color: "var(--sub)" }}
                  >
                    邀请码
                  </small>
                  <b
                    className="mono-s"
                    style={{
                      fontSize: 24,
                      letterSpacing: ".18em",
                      fontWeight: 700,
                    }}
                  >
                    {inv.code}
                  </b>
                  <small
                    style={{ fontSize: "var(--t-cap)", color: "var(--sub)" }}
                  >
                    长期有效 · 已入群 {inv.used_count} 人（群满 {maxMembers} 人自动截止）
                  </small>
                </span>
                <button
                  type="button"
                  className="copy-btn"
                  onClick={() => copy(inv.code, "邀请码已复制")}
                >
                  复制
                </button>
              </div>
            </div>
            <div className="qr-acts">
              <button
                type="button"
                className="btn gray"
                onClick={() =>
                  saveQr(inv.join_url, `${g?.name ?? "群聊"}-二维码.png`, title)
                }
              >
                <Ico n="download" />
                保存图片
              </button>
              <button type="button" className="btn primary" onClick={share}>
                <Ico n="share" />
                分享
              </button>
            </div>
            {inv.can_revoke ? (
              <div
                className="glist"
                style={{ width: "100%", maxWidth: 340, marginTop: "var(--s4)" }}
              >
                <button
                  type="button"
                  className="row center danger press strong"
                  onClick={revoke}
                >
                  <span className="tx" style={{ flex: "none" }}>
                    <b>撤销邀请</b>
                  </span>
                </button>
              </div>
            ) : null}
          </>
        )}
      </div>
    </>
  )
}

/* ---------------- 聊天设置 (direct and matching chats) ---------------- */
export function ChatInfoScreen({ r }: { r: Route }) {
  const id = String(r.id ?? "")
  const kind = r.p?.kind === "conn" ? "conn" : "dm"
  const nav = useNav()
  const me = useMe()
  const local = useLocal()
  const key = chatKey(kind, id)
  const row = useChatList().rows.find((x) => x.key === key)
  const qc = useQueryClient()
  const L = local.get(key)
  const name = row?.title || "对方"
  /* direct chats keep pin and mute on the server; matching chats on this device */
  const dmSet = async (
    patch: { pinned?: boolean; mute_mode?: "NONE" | "SILENT" },
    done?: string,
  ) => {
    try {
      await patchDmSetting(qc, id, patch)
      if (done) toast(done)
    } catch (e) {
      toast(msgErr(e))
    }
  }
  const pinned = kind === "dm" ? !!row?.pinned : !!L.pinned
  const muted = kind === "dm" ? !!row?.muted : !!L.muted
  const clear = () =>
    openAlert(
      "清空聊天记录？",
      "这个对话里的消息会从这台设备删除，无法恢复。",
      [
        { label: "取消" },
        {
          label: "清空",
          style: "danger",
          onClick: () => {
            if (kind === "conn") local.set(key, { clearedAt: Date.now() })
            else
              local.set(key, {
                clearedSeq: row?.lastSeq ?? 0,
                clearedAt: Date.now(),
              })
            toast("已清空")
          },
        },
      ],
    )
  return (
    <>
      <NavBar t="聊天设置" />
      <div className="scroll set-scroll">
        <button
          type="button"
          className="ci-who press"
          onClick={() =>
            row?.handle
              ? void nav.push({ n: "person", id: row.handle })
              : row?.peerId
                ? void nav.push({ n: "person", p: { userId: row.peerId } })
                : undefined
          }
        >
          <Av name={name} id={row?.avId ?? id} cls="lg" />
          <span>
            <b>{name}</b>
            <small>{row?.handle ? `@${row.handle}` : "查看主页"}</small>
          </span>
          <Ico n="chev" c="chev" />
        </button>
        <div className="glist set">
          {kind === "dm" ? (
            <NRow
              icon="search"
              t="查找聊天内容"
              onClick={() =>
                void nav.push(
                  { n: "msearch", p: { target: id, title: name } },
                  { fade: true },
                )
              }
            />
          ) : null}
          <NRow
            icon="wallpaper"
            t="设置聊天背景"
            val={bgLabel(L.bg)}
            onClick={() => void chooseBackground(me.id, key)}
          />
        </div>
        <div className="glist set">
          <TRow
            t="置顶聊天"
            on={pinned}
            onChange={(v) => {
              const t = v ? "已置顶" : "已取消置顶"
              if (kind === "dm") void dmSet({ pinned: v }, t)
              else {
                local.set(key, { pinned: v })
                toast(t)
              }
            }}
          />
          <TRow
            t="消息免打扰"
            sub="收到消息时不提醒，在列表里显示铃铛"
            on={muted}
            onChange={(v) =>
              kind === "dm"
                ? void dmSet({ mute_mode: v ? "SILENT" : "NONE" })
                : local.set(key, { muted: v })
            }
          />
        </div>
        <div className="glist set">
          <button
            type="button"
            className="row center press danger"
            onClick={clear}
          >
            <span className="tx" style={{ flex: "none" }}>
              <b>清空聊天记录</b>
            </span>
          </button>
        </div>
      </div>
    </>
  )
}
