/* 社团版 / 赛事版群工具（api/org.ts）：
   - 聊天顶部的群公告条（AnnounceBanner）和群里的公告 / 主办方通知卡片（NoticeCard），chat.tsx 引用；
   - 管理页里的入口行（OrgAdminRows），免费群只显示一行开通说明；
   - 页面：announce 群公告、broadcast 主办方群发、teams 组队、teamcard 我的组队卡片、teamstats 组队统计（id 都是群 id）。 */
import { useQueryClient } from "@tanstack/react-query"
import { type ReactNode, useMemo, useState } from "react"
import {
  applyCard,
  cardAction,
  deleteCard,
  exportTeamStats,
  ok,
  putAnnouncement,
  saveCard,
  sendBroadcast,
  type TeamCard,
  type TeamCardIn,
  useOrg,
  useTeamCards,
  useTeamStats,
} from "../../api/org"
import {
  Blank,
  ErrorBlank,
  errorText,
  Field,
  Loading,
  type MentionOption,
  NavBar,
  NRow,
  TRow,
} from "../../core/kit"
import { confirmDialog, openPrompt, toast } from "../../core/layers"
import type { Route } from "../../core/nav"
import { useNav } from "../../core/nav"
import { createOrgChannel } from "../feed/api"
import { useLocal } from "./data"
import { MAv } from "./ui"
import "./org.css"

export const F = {
  announce: "announcements",
  teams: "team_matching",
  broadcast: "organizer_broadcast",
  stats: "teamup_stats",
  channel: "community_channel",
} as const

/** 管理页「开通社群频道」：起个名字就开，开好直接进频道页 */
async function openOrgChannel(
  qc: ReturnType<typeof useQueryClient>,
  nav: ReturnType<typeof useNav>,
  cid: string,
) {
  const name = await openPrompt({
    title: "开通社群频道",
    placeholder: "频道名称，比如：机器人社",
    max: 20,
    ok: "开通",
    hint: "所有人都能在「频道」里找到并加入；你和管理员可以置顶、删除帖子。一个群只能开一个。",
    validate: (v) => (v.trim() ? null : "请填写频道名称"),
  })
  if (!name) return
  try {
    const ch = await createOrgChannel(qc, cid, name.trim())
    await qc.invalidateQueries({ queryKey: ok.state(cid) })
    toast("社群频道已开通")
    void nav.push({ n: "channel", id: ch.id })
  } catch (e) {
    toast(errorText(e))
  }
}

/* ---------------- 聊天顶部的公告条 ---------------- */
export function AnnounceBanner({ cid }: { cid: string | undefined }) {
  const st = useOrg(cid).data
  const local = useLocal()
  const key = `announce:${cid}`
  const [open, setOpen] = useState(false)
  const a = st?.announcement
  if (!a || !cid) return null
  if (local.get(key).hiddenAnn === a.version) return null
  const long = a.text.length > 40 || a.text.includes("\n")
  return (
    <div className={`ann-bar glass${open ? " open" : ""}`} id="ann-bar">
      <span className="ann-tag">公告</span>
      <p className="ann-tx">{a.text}</p>
      <div className="ann-acts">
        {long ? (
          <button
            type="button"
            className="ann-more"
            onClick={() => setOpen((v) => !v)}
          >
            {open ? "收起" : "查看全部"}
          </button>
        ) : null}
        <button
          type="button"
          className="ann-x"
          aria-label="不再显示这条公告"
          onClick={() => local.set(key, { hiddenAnn: a.version })}
        >
          ×
        </button>
      </div>
    </div>
  )
}

/** @ 选人列表里的「所有人」：能用时才有（社团版群主和管理员；免费群群主每天 1 次） */
export function useAtAllOption(cid: string | undefined): MentionOption | null {
  const st = useOrg(cid).data
  const can = !!st?.can_at_all
  const left = st?.at_all_left
  return useMemo(() => {
    if (!can) return null
    return {
      key: "all",
      insert: "@所有人",
      name: "所有人",
      sub: left == null ? "提醒群里每个人" : `今天还能用 ${left} 次`,
      av: <span className="at-all-av">全</span>,
      match: ["所有人", "all", "suoyouren"],
    }
  }, [can, left])
}

/* ---------------- 群里的公告 / 主办方通知卡片 (kind GROUP_NOTICE) ---------------- */
export function NoticeCard({
  json,
  who,
  time,
}: {
  json: Record<string, unknown> | null | undefined
  who: string
  time: ReactNode
}) {
  const j = json ?? {}
  const broadcast = j.notice === "broadcast"
  const title = String(j.title ?? "")
  return (
    <div className={`notice-card${broadcast ? " bc" : ""}`}>
      <div className="nc-h">
        <b>{broadcast ? "主办方通知" : "群公告"}</b>
        <small>
          {who} · {time}
        </small>
      </div>
      {broadcast && title ? <h4>{title}</h4> : null}
      <p>{String(j.text ?? "")}</p>
    </div>
  )
}

/* ---------------- 管理页里的入口 ---------------- */
export function OrgAdminRows({ cid }: { cid: string }) {
  const nav = useNav()
  const qc = useQueryClient()
  const st = useOrg(cid).data
  if (!st) return null
  const has = (f: string) => st.features.includes(f)
  return (
    <>
      <div className="cap">群工具</div>
      {has(F.announce) ? (
        <div className="glist">
          <NRow
            t="群公告"
            val={st.announcement ? "已设置" : "未设置"}
            onClick={() => void nav.push({ n: "announce", id: cid })}
          />
          {has(F.broadcast) ? (
            <NRow
              t="主办方群发"
              val={
                st.broadcasts_left != null
                  ? `今天还能发 ${st.broadcasts_left} 次`
                  : ""
              }
              onClick={() => void nav.push({ n: "broadcast", id: cid })}
            />
          ) : null}
          {has(F.stats) ? (
            <NRow
              t="组队统计"
              onClick={() => void nav.push({ n: "teamstats", id: cid })}
            />
          ) : null}
          {has(F.channel) && st.is_admin ? (
            st.channel ? (
              <NRow
                t="社群频道"
                val={st.channel.name}
                onClick={() =>
                  void nav.push({ n: "channel", id: st.channel?.id })
                }
              />
            ) : (
              <NRow
                t="开通社群频道"
                sub="在发现里有自己的频道，可以置顶、删帖"
                onClick={() => void openOrgChannel(qc, nav, cid)}
              />
            )
          ) : null}
        </div>
      ) : (
        <p className="foot org-up">
          群公告、@所有人不限次数、成员导出、社群频道在社团版里；组队、主办方群发、组队统计在赛事版里。
          <button
            type="button"
            className="lnk"
            onClick={() => void nav.push({ n: "plan", p: { cid } })}
          >
            看看群套餐
          </button>
        </p>
      )}
    </>
  )
}

/** 群资料页里的「组队」入口（赛事版） */
export function TeamsRow({ cid }: { cid: string }) {
  const nav = useNav()
  const st = useOrg(cid).data
  if (!st?.features.includes(F.teams)) return null
  return (
    <div className="glist">
      <NRow
        t="组队"
        sub="发一张卡片说明你会什么、想找谁"
        onClick={() => void nav.push({ n: "teams", id: cid })}
        cls="org-teams"
      />
    </div>
  )
}

/* ---------------- 群公告 ---------------- */
const ANN_MAX = 500
export function AnnounceScreen({ r }: { r: Route }) {
  const cid = String(r.id ?? "")
  const nav = useNav()
  const qc = useQueryClient()
  const q = useOrg(cid)
  const [text, setText] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  if (q.isError)
    return (
      <>
        <NavBar t="群公告" />
        <ErrorBlank error={q.error} retry={() => void q.refetch()} />
      </>
    )
  if (!q.data)
    return (
      <>
        <NavBar t="群公告" />
        <Loading />
      </>
    )
  const cur = q.data.announcement?.text ?? ""
  const v = text ?? cur
  const save = async (value: string) => {
    if (busy) return
    setBusy(true)
    try {
      await putAnnouncement(cid, value)
      await qc.invalidateQueries({ queryKey: ok.state(cid) })
      toast(value.trim() ? "公告已发到群里" : "公告已清除")
      void nav.pop()
    } catch (e) {
      toast(errorText(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <NavBar t="群公告" />
      <div className="scroll set-scroll org-form" id="pg-announce">
        <Field
          label="公告内容"
          area
          max={ANN_MAX}
          value={v}
          onChange={setText}
          placeholder="比如：周六上午 9 点在体育馆集合，带好学生证"
          hint={`${v.length} / ${ANN_MAX} · 保存后显示在群聊顶部，成员会收到一条未读消息`}
        />
        <button
          type="button"
          className="btn primary block"
          disabled={!v.trim() || v.trim() === cur}
          onClick={() => void save(v)}
        >
          {cur ? "更新公告" : "发布公告"}
        </button>
        {cur ? (
          <button
            type="button"
            className="btn gray block"
            onClick={async () => {
              if (
                await confirmDialog({
                  title: "清除群公告？",
                  msg: "群聊顶部不再显示公告。",
                  ok: "清除",
                  danger: true,
                })
              )
                void save("")
            }}
          >
            清除公告
          </button>
        ) : null}
      </div>
    </>
  )
}

/* ---------------- 主办方群发 ---------------- */
export function BroadcastScreen({ r }: { r: Route }) {
  const cid = String(r.id ?? "")
  const nav = useNav()
  const qc = useQueryClient()
  const st = useOrg(cid).data
  const [title, setTitle] = useState("")
  const [text, setText] = useState("")
  const [remind, setRemind] = useState(true)
  const [busy, setBusy] = useState(false)
  const left = st?.broadcasts_left ?? null
  return (
    <>
      <NavBar t="主办方群发" />
      <div className="scroll set-scroll org-form" id="pg-broadcast">
        <Field
          label="标题"
          max={40}
          value={title}
          onChange={setTitle}
          placeholder="比如：报名截止提醒"
        />
        <Field
          label="内容"
          area
          max={1000}
          value={text}
          onChange={setText}
          placeholder="比如：周五 18 点前在组队里把队伍标成已满，没组好的可以找工作人员"
        />
        <div className="glist">
          <TRow
            t="提醒每位成员"
            sub="设了「仅 @我 时提醒」的人也会收到；设了「不提醒」的人不会"
            on={remind}
            onChange={setRemind}
          />
        </div>
        <button
          type="button"
          className="btn primary block"
          disabled={!text.trim() || busy || left === 0}
          onClick={async () => {
            setBusy(true)
            try {
              const res = await sendBroadcast(cid, { title, text, remind })
              await qc.invalidateQueries({ queryKey: ok.state(cid) })
              toast(`已发到群里，今天还能发 ${res.left} 次`)
              void nav.pop()
            } catch (e) {
              toast(errorText(e))
            } finally {
              setBusy(false)
            }
          }}
        >
          发到群里
        </button>
        <p className="foot">
          {left == null ? "" : `每天最多 3 次，今天还能发 ${left} 次。`}
          通知会以卡片显示在群聊里。
        </p>
      </div>
    </>
  )
}

/* ---------------- 组队 ---------------- */
function CardView({ c, cid }: { c: TeamCard; cid: string }) {
  const nav = useNav()
  const qc = useQueryClient()
  const [busy, setBusy] = useState(false)
  const run = async (f: () => Promise<unknown>, done?: string) => {
    if (busy) return
    setBusy(true)
    try {
      await f()
      await qc.invalidateQueries({ queryKey: ok.cards(cid) })
      if (done) toast(done)
    } catch (e) {
      toast(errorText(e))
    } finally {
      setBusy(false)
    }
  }
  const lack = Math.max(0, c.team_size - c.have_count)
  return (
    <div className={`team-card${c.status === "FULL" ? " full" : ""}`}>
      <div className="tc-h">
        <MAv name={c.name} id={c.user_id} media={c.avatar_media_id} cls="sm" />
        <b>{c.name}</b>
        <span className={`tc-st${c.status === "FULL" ? " full" : ""}`}>
          {c.status === "FULL"
            ? "已满"
            : `${c.have_count}/${c.team_size} 人 · 缺 ${lack}`}
        </span>
      </div>
      {c.skills ? (
        <p>
          <em>我会</em>
          {c.skills}
        </p>
      ) : null}
      {c.looking_for ? (
        <p>
          <em>想找</em>
          {c.looking_for}
        </p>
      ) : null}
      {c.roles.length ? (
        <div className="tc-roles">
          {c.roles.map((x) => (
            <span key={x}>{x}</span>
          ))}
        </div>
      ) : null}
      {c.note ? <p className="tc-note">{c.note}</p> : null}
      {c.mine ? (
        <>
          {c.applicants.length ? (
            <div className="tc-apps">
              <small>想加入的人</small>
              {c.applicants.map((a) => (
                <button
                  type="button"
                  key={a.user_id}
                  className="tc-app"
                  onClick={() =>
                    void nav.push({ n: "person", p: { userId: a.user_id } })
                  }
                >
                  <MAv
                    name={a.name}
                    id={a.user_id}
                    media={a.avatar_media_id}
                    cls="sm"
                  />
                  {a.name}
                </button>
              ))}
            </div>
          ) : null}
          <div className="tc-acts">
            <button
              type="button"
              className="btn gray sm"
              onClick={() => void nav.push({ n: "teamcard", id: cid })}
            >
              修改
            </button>
            <button
              type="button"
              className="btn tinted sm"
              onClick={() =>
                void run(
                  () =>
                    cardAction(c.id, c.status === "FULL" ? "reopen" : "full"),
                  c.status === "FULL" ? "已重新开始找人" : "已标为已满",
                )
              }
            >
              {c.status === "FULL" ? "继续找人" : "标为已满"}
            </button>
            <button
              type="button"
              className="btn line sm"
              onClick={async () => {
                if (
                  await confirmDialog({
                    title: "删除这张组队卡片？",
                    ok: "删除",
                    danger: true,
                  })
                )
                  void run(() => deleteCard(c.id), "已删除")
              }}
            >
              删除
            </button>
          </div>
        </>
      ) : c.status === "OPEN" ? (
        <div className="tc-acts">
          <button
            type="button"
            className={`btn ${c.applied ? "gray" : "primary"} sm`}
            onClick={async () => {
              const note = await openPrompt({
                title: c.applied ? "再说一句" : "申请加入",
                placeholder: "比如：我会剪视频，周末都有空",
                multiline: true,
                max: 200,
                ok: "发送",
                hint: "对方会收到你的申请和这句话",
              })
              if (note == null) return
              void run(async () => {
                const res = await applyCard(c.id, note)
                toast(
                  res.via === "dm"
                    ? "已私聊告诉对方"
                    : res.via === "follow"
                      ? "已关注对方"
                      : "已告诉对方，对方会在卡片上看到你",
                )
              })
            }}
          >
            {c.applied ? "已申请" : "申请加入"}
          </button>
        </div>
      ) : null}
    </div>
  )
}

export function TeamsScreen({ r }: { r: Route }) {
  const cid = String(r.id ?? "")
  const nav = useNav()
  const q = useTeamCards(cid)
  const [role, setRole] = useState("")
  const t = "组队"
  if (q.isError)
    return (
      <>
        <NavBar t={t} />
        <ErrorBlank error={q.error} retry={() => void q.refetch()} />
      </>
    )
  if (!q.data)
    return (
      <>
        <NavBar t={t} />
        <Loading />
      </>
    )
  const cards = q.data
  const mine = cards.find((c) => c.mine)
  const roles = [
    ...new Set(
      cards.filter((c) => c.status === "OPEN").flatMap((c) => c.roles),
    ),
  ]
  const shown = role
    ? cards.filter((c) => c.status === "OPEN" && c.roles.includes(role))
    : cards
  return (
    <>
      <NavBar
        t={t}
        s={`${cards.filter((c) => c.status === "OPEN").length} 张在找人`}
      />
      <div className="scroll set-scroll" id="pg-teams">
        <button
          type="button"
          className="btn primary block team-new"
          onClick={() => void nav.push({ n: "teamcard", id: cid })}
        >
          {mine ? "修改我的组队卡片" : "发组队卡片"}
        </button>
        {roles.length ? (
          <div
            className="team-filter"
            role="toolbar"
            aria-label="按缺的角色筛选"
          >
            <button
              type="button"
              className={role ? "" : "on"}
              onClick={() => setRole("")}
            >
              全部
            </button>
            {roles.map((x) => (
              <button
                type="button"
                key={x}
                className={role === x ? "on" : ""}
                onClick={() => setRole(role === x ? "" : x)}
              >
                缺{x}
              </button>
            ))}
          </div>
        ) : null}
        {shown.length ? (
          shown.map((c) => <CardView key={c.id} c={c} cid={cid} />)
        ) : (
          <Blank title={role ? `没有缺${role}的队` : "还没有人发组队卡片"}>
            写下你会什么、想找什么样的队友，别人可以直接申请加入。
          </Blank>
        )}
      </div>
    </>
  )
}

export function TeamCardScreen({ r }: { r: Route }) {
  const cid = String(r.id ?? "")
  const nav = useNav()
  const qc = useQueryClient()
  const q = useTeamCards(cid)
  const mine = q.data?.find((c) => c.mine)
  const [f, setF] = useState<(TeamCardIn & { rolesText: string }) | null>(null)
  const [busy, setBusy] = useState(false)
  if (!q.data)
    return (
      <>
        <NavBar t="组队卡片" />
        {q.isError ? (
          <ErrorBlank error={q.error} retry={() => void q.refetch()} />
        ) : (
          <Loading />
        )}
      </>
    )
  const v = f ?? {
    skills: mine?.skills ?? "",
    looking_for: mine?.looking_for ?? "",
    roles: mine?.roles ?? [],
    rolesText: (mine?.roles ?? []).join(" "),
    team_size: mine?.team_size ?? 4,
    have_count: mine?.have_count ?? 1,
    note: mine?.note ?? "",
  }
  const set = (p: Partial<typeof v>) => setF({ ...v, ...p })
  const num = (n: number, lo: number, hi: number) =>
    Math.min(hi, Math.max(lo, Number.isFinite(n) ? n : lo))
  const step = (
    label: string,
    k: "team_size" | "have_count",
    lo: number,
    hi: number,
  ) => (
    <div className="row tc-step">
      <div className="tx">
        <b>{label}</b>
      </div>
      <button
        type="button"
        className="circle sm"
        aria-label={`${label}减一`}
        onClick={() => set({ [k]: num(v[k] - 1, lo, hi) })}
      >
        −
      </button>
      <span className="tc-n">{v[k]}</span>
      <button
        type="button"
        className="circle sm"
        aria-label={`${label}加一`}
        onClick={() => set({ [k]: num(v[k] + 1, lo, hi) })}
      >
        +
      </button>
    </div>
  )
  return (
    <>
      <NavBar t={mine ? "修改组队卡片" : "发组队卡片"} />
      <div className="scroll set-scroll org-form" id="pg-teamcard">
        <Field
          label="我会"
          max={120}
          value={v.skills}
          onChange={(x) => set({ skills: x })}
          placeholder="比如：Python、建模、写论文"
        />
        <Field
          label="我想找"
          max={120}
          value={v.looking_for}
          onChange={(x) => set({ looking_for: x })}
          placeholder="比如：会做海报和答辩 PPT 的"
        />
        <Field
          label="缺的角色"
          max={80}
          value={v.rolesText}
          onChange={(x) => set({ rolesText: x })}
          placeholder="用空格隔开，比如：设计 后端"
          hint="别人可以按角色筛选，最多 6 个"
        />
        <div className="glist">
          {step("队伍人数", "team_size", 2, 50)}
          {step("已有几人（含你）", "have_count", 1, v.team_size)}
        </div>
        <Field
          label="补充"
          area
          max={300}
          value={v.note}
          onChange={(x) => set({ note: x })}
          placeholder="比如：想冲国奖，每周能碰两次"
        />
        <button
          type="button"
          className="btn primary block"
          disabled={busy || (!v.skills.trim() && !v.looking_for.trim())}
          onClick={async () => {
            setBusy(true)
            try {
              await saveCard(cid, {
                skills: v.skills,
                looking_for: v.looking_for,
                roles: v.rolesText.split(/[\s,，、]+/).filter(Boolean),
                team_size: v.team_size,
                have_count: Math.min(v.have_count, v.team_size),
                note: v.note,
              })
              await qc.invalidateQueries({ queryKey: ok.cards(cid) })
              toast(mine ? "已更新" : "已发布")
              void nav.pop()
            } catch (e) {
              toast(errorText(e))
            } finally {
              setBusy(false)
            }
          }}
        >
          {mine ? "保存" : "发布"}
        </button>
      </div>
    </>
  )
}

/* ---------------- 组队统计 ---------------- */
export function TeamStatsScreen({ r }: { r: Route }) {
  const cid = String(r.id ?? "")
  const q = useTeamStats(cid)
  const [busy, setBusy] = useState(false)
  if (!q.data)
    return (
      <>
        <NavBar t="组队统计" />
        {q.isError ? (
          <ErrorBlank error={q.error} retry={() => void q.refetch()} />
        ) : (
          <Loading />
        )}
      </>
    )
  const d = q.data
  const tiles: [string, number][] = [
    ["成员", d.total],
    ["已组队", d.teamed],
    ["找队中", d.seeking],
    ["未表态", d.silent],
  ]
  return (
    <>
      <NavBar t="组队统计" />
      <div className="scroll set-scroll" id="pg-teamstats">
        <div className="ts-tiles">
          {tiles.map(([k, n]) => (
            <div key={k} className="ts-tile">
              <b>{n}</b>
              <small>{k}</small>
            </div>
          ))}
        </div>
        <p className="foot">
          组队卡片 {d.card_count} 张，其中 {d.open_cards}{" "}
          张在找人。卡片标为已满的人算已组队；发了卡片还在找人、或申请过别人的算找队中。
        </p>
        <div className="glist set icons">
          <NRow
            icon="download"
            t="导出名单"
            sub="每位成员的组队情况，可用 Excel 或 WPS 打开"
            onClick={async () => {
              if (busy) return
              setBusy(true)
              try {
                await exportTeamStats(cid)
              } catch (e) {
                toast(errorText(e))
              } finally {
                setBusy(false)
              }
            }}
          />
        </div>
        <div className="cap">成员</div>
        <div className="glist ts-list">
          {d.rows.map((x) => (
            <div className="row" key={x.user_id}>
              <div className="tx">
                <b>{x.name}</b>
              </div>
              <span className={`ts-st s-${x.state}`}>{x.state}</span>
            </div>
          ))}
        </div>
      </div>
    </>
  )
}
