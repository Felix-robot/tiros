/* 项目说明 (route "brief", id = community id): what the group is doing, who it needs, requirements, progress
   and links. Members read it; the owner and moderators edit it (If-Match version), can ask Tiros for a draft
   (nothing is saved until 保存) and can append a Tiros summary to 进度 (see summary.tsx). */
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { type ReactNode, useState } from "react"
import {
  type BriefLink,
  CommunitiesService,
  type CommunityBriefPublic,
  type CommunityBriefUpdate,
} from "@/client"
import { ifMatch } from "../../api/base"
import { Ico } from "../../core/icons"
import { Blank, ErrorBlank, Loading, NavBar, PillBtn } from "../../core/kit"
import { closeLayer, confirmDialog, openSheet, toast } from "../../core/layers"
import type { Route } from "../../core/nav"
import { useNav } from "../../core/nav"
import { fmtAgo } from "../../core/util"
import { httpStatus, msgErr } from "./data"
import "./brief.css"

export const briefKey = (cid: string) =>
  ["tiros", "msgs", "brief", cid] as const

export function useBrief(cid: string | undefined) {
  return useQuery({
    queryKey: briefKey(cid ?? ""),
    enabled: !!cid,
    queryFn: async () =>
      (
        await CommunitiesService.getCommunityBrief({
          path: { community_id: String(cid) },
        })
      ).data,
  })
}

const TEXT_MAX = 2000
const PROGRESS_MAX = 4000
const LINKS_MAX = 10
const URL_RE = /^https?:\/\/[^\s]+\.[^\s]+$/i

type TextKey = "goal" | "roles_needed" | "requirements" | "progress"
const SECTIONS: { k: TextKey; t: string; ph: string; max: number }[] = [
  {
    k: "goal",
    t: "做什么",
    ph: "比如：参加 2027 美赛，做一个城市交通的建模题",
    max: TEXT_MAX,
  },
  {
    k: "roles_needed",
    t: "要什么人",
    ph: "比如：还缺 1 位会写论文的、1 位会 Python 的",
    max: TEXT_MAX,
  },
  {
    k: "requirements",
    t: "要求",
    ph: "比如：每周能投入 10 小时，1 月底前有空",
    max: TEXT_MAX,
  },
  {
    k: "progress",
    t: "进度",
    ph: "比如：选题已定，正在找数据",
    max: PROGRESS_MAX,
  },
]

interface Form {
  goal: string
  roles_needed: string
  requirements: string
  progress: string
  links: { title: string; url: string; key: string }[]
  /** came from a Tiro draft: saved with the 「AI 辅助生成」 label */
  ai: boolean
}
/** ai_assisted is newer than the generated client types */
type AiFlag = { ai_assisted?: boolean }
let linkSeq = 0
const toForm = (b: Partial<CommunityBriefUpdate>): Form => ({
  goal: b.goal ?? "",
  roles_needed: b.roles_needed ?? "",
  requirements: b.requirements ?? "",
  progress: b.progress ?? "",
  links: (b.links ?? []).map((l) => ({ ...l, key: `l${++linkSeq}` })),
  ai: !!(b as AiFlag).ai_assisted,
})
const sameForm = (a: Form, b: Form) =>
  JSON.stringify({ ...a, links: a.links.map((l) => [l.title, l.url]) }) ===
  JSON.stringify({ ...b, links: b.links.map((l) => [l.title, l.url]) })
const hostOf = (u: string) => {
  try {
    return new URL(u).hostname
  } catch {
    return u
  }
}
const isEmpty = (b: CommunityBriefPublic | undefined) =>
  !b ||
  (!b.goal?.trim() &&
    !b.roles_needed?.trim() &&
    !b.requirements?.trim() &&
    !b.progress?.trim() &&
    !b.links?.length)

/** the first line of the goal, for the group info page */
export function briefLine(b: CommunityBriefPublic | undefined) {
  const line = b?.goal?.trim().split("\n")[0]?.trim()
  return line || ""
}

/* ---------------- the 让 Tiro 起草 sheet ---------------- */
function DraftSheet({
  cid,
  onDraft,
}: {
  cid: string
  onDraft: (f: Form, n: number) => void
}) {
  const [notes, setNotes] = useState("")
  const [busy, setBusy] = useState(false)
  const go = async () => {
    if (busy) return
    setBusy(true)
    try {
      const d = (
        await CommunitiesService.postCommunityBriefDraft({
          path: { community_id: cid },
          body: { notes: notes.trim() || null },
        })
      ).data
      await closeLayer()
      onDraft({ ...toForm(d), ai: true }, d.message_count)
    } catch (e) {
      toast(msgErr(e))
      setBusy(false)
    }
  }
  return (
    <div className="brief-draft">
      <label className="field">
        <span>想让 Tiro 知道的（可不填）</span>
        <textarea
          value={notes}
          maxLength={4000}
          placeholder="比如：我们要做一个校园二手交易小程序，还缺设计和后端"
          onChange={(e) => setNotes(e.target.value)}
        />
      </label>
      <button
        type="button"
        className="btn primary block"
        disabled={busy}
        onClick={() => void go()}
      >
        {busy ? "Tiro 正在起草…" : "起草"}
      </button>
    </div>
  )
}

function openDraft(cid: string, onDraft: (f: Form, n: number) => void) {
  openSheet({
    title: "让 Tiro 起草",
    left: { label: "取消" },
    right: null,
    lead: "Tiro 会读群里最近的消息和你写的要点，起草一份项目说明。草稿不会自动保存，你可以先改再保存。",
    children: <DraftSheet cid={cid} onDraft={onDraft} />,
  })
}

/* ---------------- the screen ---------------- */
export function BriefScreen({ r }: { r: Route }) {
  const cid = String(r.id ?? "")
  const nav = useNav()
  const qc = useQueryClient()
  const q = useBrief(cid)
  const b = q.data
  const [form, setForm] = useState<Form | null>(null)
  const [base, setBase] = useState<Form | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  const edit = (f?: Form) => {
    const start = toForm(b ?? {})
    setBase(start)
    setForm(f ?? start)
    setErr(null)
  }
  const draft = () =>
    openDraft(cid, (f, n) => {
      if (!form) setBase(toForm(b ?? {}))
      setForm(f)
      setErr(null)
      toast(
        n
          ? `Tiro 读了 ${n} 条消息，起草好了，改完记得保存`
          : "起草好了，改完记得保存",
      )
    })
  const leave = async () => {
    if (form && base && !sameForm(form, base)) {
      const ok = await confirmDialog({
        title: "放弃这次修改？",
        msg: "还没有保存的内容会丢失。",
        ok: "放弃",
        danger: true,
      })
      if (!ok) return
    }
    setForm(null)
  }
  const set = (patch: Partial<Form>) => form && setForm({ ...form, ...patch })

  const save = async () => {
    if (!form || !b || busy) return
    const links: BriefLink[] = []
    for (const l of form.links) {
      const url = l.url.trim()
      const title = l.title.trim()
      if (!url && !title) continue
      if (!URL_RE.test(url)) {
        setErr(`链接「${title || url}」的地址要以 http:// 或 https:// 开头`)
        return
      }
      links.push({ title: (title || hostOf(url)).slice(0, 100), url })
    }
    setErr(null)
    setBusy(true)
    try {
      const saved = (
        await CommunitiesService.putCommunityBrief({
          path: { community_id: cid },
          headers: ifMatch(b.version),
          body: {
            goal: form.goal.trim(),
            roles_needed: form.roles_needed.trim(),
            requirements: form.requirements.trim(),
            progress: form.progress.trim(),
            links,
            ai_assisted: form.ai,
          } as CommunityBriefUpdate,
        })
      ).data
      qc.setQueryData(briefKey(cid), saved)
      setForm(null)
      toast("已保存", "check")
    } catch (e) {
      if (httpStatus(e) === 412) {
        toast("项目说明刚被别人改过，已重新加载，请再改一次")
        const fresh = await q.refetch()
        if (fresh.data) {
          setBase(toForm(fresh.data))
          setForm(toForm(fresh.data))
        }
      } else toast(msgErr(e))
    } finally {
      setBusy(false)
    }
  }

  const editing = !!form && !!b?.can_edit
  let body: ReactNode
  if (q.isLoading) body = <Loading />
  else if (q.isError || !b)
    body = <ErrorBlank error={q.error} retry={() => void q.refetch()} />
  else if (editing && form) {
    body = (
      <div className="brief-form">
        {SECTIONS.map((s) => (
          <label className="field" key={s.k}>
            <span>{s.t}</span>
            <textarea
              name={s.k}
              value={form[s.k]}
              maxLength={s.max}
              placeholder={s.ph}
              onChange={(e) => set({ [s.k]: e.target.value })}
            />
            <span className="hintline brief-count">
              {form[s.k].length}/{s.max}
            </span>
          </label>
        ))}
        <div className="field">
          <span>链接</span>
          {form.links.map((l, i) => (
            <div className="brief-link-ed" key={l.key}>
              <input
                aria-label={`链接 ${i + 1} 名称`}
                placeholder="名称，比如：共享文档"
                maxLength={100}
                value={l.title}
                onChange={(e) =>
                  set({
                    links: form.links.map((x) =>
                      x.key === l.key ? { ...x, title: e.target.value } : x,
                    ),
                  })
                }
              />
              <input
                aria-label={`链接 ${i + 1} 地址`}
                placeholder="https://"
                inputMode="url"
                maxLength={2000}
                value={l.url}
                onChange={(e) =>
                  set({
                    links: form.links.map((x) =>
                      x.key === l.key ? { ...x, url: e.target.value } : x,
                    ),
                  })
                }
              />
              <button
                type="button"
                className="btn gray sm"
                onClick={() =>
                  set({ links: form.links.filter((x) => x.key !== l.key) })
                }
              >
                删除
              </button>
            </div>
          ))}
          {form.links.length < LINKS_MAX ? (
            <button
              type="button"
              className="btn line sm"
              onClick={() =>
                set({
                  links: [
                    ...form.links,
                    { title: "", url: "", key: `l${++linkSeq}` },
                  ],
                })
              }
            >
              添加链接
            </button>
          ) : (
            <span className="hintline">最多 {LINKS_MAX} 个链接</span>
          )}
        </div>
        {err ? <p className="hintline err brief-err">{err}</p> : null}
        <button
          type="button"
          className="btn tinted block"
          disabled={busy}
          onClick={draft}
        >
          让 Tiro 起草
        </button>
        <p className="foot center">
          群成员都能看到项目说明；「做什么」和「要什么人」也会显示在邀请页上。请不要填写手机号、证件号等个人信息。
        </p>
      </div>
    )
  } else if (isEmpty(b)) {
    body = (
      <Blank title="还没有项目说明">
        写下这个群在做什么、需要什么人、有什么要求和进展，新成员一进群就能看明白。
        {b.can_edit ? (
          <div className="brief-empty-acts">
            <button type="button" className="btn primary" onClick={draft}>
              让 Tiro 起草
            </button>
            <button type="button" className="btn gray" onClick={() => edit()}>
              自己写
            </button>
          </div>
        ) : (
          <p className="brief-note">群主和管理员可以填写。</p>
        )}
      </Blank>
    )
  } else {
    body = (
      <div className="p-body brief-view">
        {SECTIONS.map((s) =>
          b[s.k]?.trim() ? (
            <div className="card" key={s.k}>
              <div className="sec-h">
                <h3>{s.t}</h3>
              </div>
              <p className="body-t brief-text">{b[s.k]}</p>
            </div>
          ) : null,
        )}
        {b.links?.length ? (
          <div className="card">
            <div className="sec-h">
              <h3>链接</h3>
            </div>
            <div className="glist brief-links">
              {b.links.map((l) => (
                <a
                  key={`${l.title}${l.url}`}
                  className="row press"
                  href={l.url}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <span className="tx">
                    <b>{l.title}</b>
                    <small>{hostOf(l.url)}</small>
                  </span>
                </a>
              ))}
            </div>
          </div>
        ) : null}
        {(b as AiFlag).ai_assisted ? (
          <p className="ai-mark">AI 辅助生成</p>
        ) : null}
        {b.updated_at ? (
          <p className="foot center">更新于 {fmtAgo(b.updated_at)}</p>
        ) : null}
      </div>
    )
  }

  const right = editing ? (
    <PillBtn
      label={busy ? "保存中" : "保存"}
      disabled={busy}
      onClick={() => void save()}
    />
  ) : b?.can_edit && !isEmpty(b) ? (
    <PillBtn label="编辑" onClick={() => edit()} />
  ) : undefined
  return (
    <>
      <div className="scroll info-scroll brief-scroll">{body}</div>
      <NavBar
        t={editing ? "编辑项目说明" : "项目说明"}
        right={right}
        onBack={editing ? () => void leave() : () => void nav.pop()}
      />
    </>
  )
}

/* ---------------- the row on the group info page ---------------- */
export function BriefRow({ cid }: { cid: string }) {
  const nav = useNav()
  const b = useBrief(cid).data
  const line = briefLine(b)
  return (
    <button
      type="button"
      className="card press brief-row"
      onClick={() => void nav.push({ n: "brief", id: cid })}
    >
      <div className="sec-h">
        <h3>项目说明</h3>
        <span className="ed">
          <Ico n="chev" />
        </span>
      </div>
      {line ? (
        <p className="body-t brief-line">{line}</p>
      ) : (
        <p className="empty">还没有写</p>
      )}
    </button>
  )
}

/* ---------------- on the invite preview ---------------- */
export function BriefPreview({
  goal,
  roles,
}: {
  goal?: string | null
  roles?: string | null
}) {
  if (!goal?.trim() && !roles?.trim()) return null
  return (
    <div className="card">
      <div className="sec-h">
        <h3>项目说明</h3>
      </div>
      {goal?.trim() ? (
        <>
          <h4 className="brief-sub">做什么</h4>
          <p className="body-t brief-text">{goal}</p>
        </>
      ) : null}
      {roles?.trim() ? (
        <>
          <h4 className="brief-sub">要什么人</h4>
          <p className="body-t brief-text">{roles}</p>
        </>
      ) : null}
    </div>
  )
}
