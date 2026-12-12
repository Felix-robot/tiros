/* 记录 (V9 records): the agent's conversations and its find-people requests, one page, two views.
   A conversation opens back in Tiros; rename and delete (archive) need the record's version (If-Match). */
import { useQueryClient } from "@tanstack/react-query"
import { type ReactNode, useState } from "react"
import {
  AgentService,
  type AgentSessionPublic,
  MarketplaceService,
  type RequestPublic,
} from "@/client"
import { ifMatch } from "../../api/base"
import { Ico } from "../../core/icons"
import {
  Circle,
  ErrorBlank,
  Loading,
  NavBar,
  SearchField,
  Seg,
} from "../../core/kit"
import {
  openAlert,
  openContext,
  openPrompt,
  openSheet,
  phonePoint,
  toast,
} from "../../core/layers"
import { useNav } from "../../core/nav"
import {
  clientId,
  DAY,
  fmtDate,
  fmtTime,
  norm,
  startOfDay,
  toMs,
} from "../../core/util"
import {
  agentErrorText,
  ak,
  chooseSession,
  REQ_STATUS,
  useCurrentSession,
  useRequest,
  useRequests,
} from "./data"
import { useAgentIdentity } from "./look"
import { MatchRunCard } from "./match"

type RecTab = "chats" | "reqs"
const REC_TABS: [RecTab, string][] = [
  ["chats", "对话"],
  ["reqs", "我的需求"],
]
let lastTab: RecTab = "chats"

/** the matching part of a title, marked (V9 hlt) */
function hl(text: string, q: string): ReactNode {
  const n = q.trim()
  if (!n) return text
  const i = text.toLowerCase().indexOf(n.toLowerCase())
  if (i < 0) return text
  return (
    <>
      {text.slice(0, i)}
      <mark>{text.slice(i, i + n.length)}</mark>
      {text.slice(i + n.length)}
    </>
  )
}

/** the last line of the server's running summary ("role: text" per line) */
function snippet(s: AgentSessionPublic) {
  const last = (s.summary ?? "").trim().split("\n").pop() ?? ""
  return (
    last.replace(/^(user|assistant|system|tool)\s*:\s*/i, "").trim() ||
    "还没有内容"
  )
}

function groupOf(at: string) {
  const d = Math.round((startOfDay(Date.now()) - startOfDay(toMs(at))) / DAY)
  return d <= 0 ? "今天" : d === 1 ? "昨天" : d < 7 ? "最近 7 天" : "更早"
}

function ReqDetail({ id }: { id: string }) {
  const qc = useQueryClient()
  const req = useRequest(id)
  const [run, setRun] = useState<{ id: string; at: string } | null>(null)
  const [busy, setBusy] = useState(false)
  if (req.isPending) return <Loading />
  if (req.isError)
    return <ErrorBlank error={req.error} retry={() => void req.refetch()} />
  const r: RequestPublic = req.data
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ak.request(r.id) })
    void qc.invalidateQueries({ queryKey: ak.requests })
  }
  const again = async () => {
    if (busy) return
    setBusy(true)
    try {
      const m = (
        await MarketplaceService.postMatchRun({
          path: { request_id: r.id },
          headers: { "Idempotency-Key": clientId() },
          throwOnError: true,
        })
      ).data
      setRun({ id: m.id, at: m.created_at })
    } catch (e) {
      toast(agentErrorText(e))
    } finally {
      setBusy(false)
    }
  }
  const status = async (to: "pause" | "activate") => {
    try {
      if (to === "pause")
        await MarketplaceService.pauseRequest({
          path: { request_id: r.id },
          throwOnError: true,
        })
      else
        await MarketplaceService.activateRequest({
          path: { request_id: r.id },
          throwOnError: true,
        })
      toast(to === "pause" ? "已暂停" : "继续找")
    } catch (e) {
      toast(agentErrorText(e))
    } finally {
      refresh()
    }
  }
  return (
    <div className="pa-req-detail">
      <div className="card">
        <p className="body-t">{r.goal || r.raw_text}</p>
        <div className="meta-tags" style={{ marginTop: 12 }}>
          <span className="mtag">{fmtDate(r.created_at)}</span>
          <span className="mtag">
            {r.remote_allowed ? "不限" : r.location || "同城"}
          </span>
          <span className="mtag">{REQ_STATUS[r.status] ?? "进行中"}</span>
        </div>
      </div>
      {run ? (
        <div className="pa-req-run">
          <MatchRunCard runId={run.id} requestId={null} idem="" at={run.at} />
        </div>
      ) : null}
      {r.status === "OPEN" || r.status === "PAUSED" ? (
        <div className="row2" style={{ marginTop: 16 }}>
          <button
            type="button"
            className="btn gray sm press"
            onClick={() =>
              void status(r.status === "PAUSED" ? "activate" : "pause")
            }
          >
            {r.status === "PAUSED" ? "继续找" : "暂停"}
          </button>
          {r.status === "OPEN" ? (
            <button
              type="button"
              className="btn primary sm press"
              disabled={busy}
              onClick={() => void again()}
            >
              再找一次
            </button>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}

export function RecordsScreen() {
  const nav = useNav()
  const qc = useQueryClient()
  const agent = useAgentIdentity()
  const [tab, setTab] = useState<RecTab>(lastTab)
  const [q, setQ] = useState("")
  const { sid, q: sessions } = useCurrentSession()
  const reqs = useRequests()

  const open = (id: string | null) => {
    chooseSession(id)
    /* Tiros reopens at the end of the chosen conversation, not where the last one was left */
    nav.forget({ n: "tiros" })
    void nav.pop()
  }
  const menu = (el: HTMLElement, s: AgentSessionPublic) => {
    const title = s.title || "新对话"
    const rect = (el.closest(".srow") ?? el).getBoundingClientRect()
    const p = phonePoint({ clientX: rect.right - 12, clientY: rect.bottom })
    openContext(
      p.x,
      p.y,
      [
        {
          icon: "edit",
          label: "重命名",
          onClick: async () => {
            const v = await openPrompt({
              title: "重命名对话",
              value: title,
              max: 24,
              validate: (x) => (x ? null : "名称不能为空"),
            })
            if (!v || v === s.title) return
            try {
              await AgentService.renameAgentSession({
                path: { session_id: s.id },
                body: { title: v },
                headers: ifMatch(s.version),
                throwOnError: true,
              })
              toast("已重命名")
            } catch (e) {
              toast(agentErrorText(e))
            } finally {
              void qc.invalidateQueries({ queryKey: ak.sessions })
            }
          },
        },
        {
          icon: "trash",
          label: "删除对话",
          danger: true,
          onClick: () =>
            openAlert(
              "删除这个对话？",
              "只删除这段对话。记忆和我的需求都会保留。",
              [
                { label: "取消" },
                {
                  label: "删除",
                  style: "danger",
                  onClick: async () => {
                    try {
                      await AgentService.archiveAgentSession({
                        path: { session_id: s.id },
                        headers: ifMatch(s.version),
                        throwOnError: true,
                      })
                      toast("已删除对话")
                    } catch (e) {
                      toast(agentErrorText(e))
                    } finally {
                      void qc.invalidateQueries({ queryKey: ak.sessions })
                    }
                  },
                },
              ],
            ),
        },
      ],
      { label: `${title} 的操作` },
    )
  }

  let list: ReactNode
  if (tab === "chats") {
    if (sessions.isPending) list = <Loading />
    else if (sessions.isError)
      list = (
        <ErrorBlank
          error={sessions.error}
          retry={() => void sessions.refetch()}
        />
      )
    else {
      const n = norm(q)
      const rows = (sessions.data ?? []).filter(
        (s) => !n || norm(`${s.title ?? ""}\n${s.summary ?? ""}`).includes(n),
      )
      if (!rows.length)
        list = (
          <div className="blank">{n ? "没有匹配的对话" : "还没有对话"}</div>
        )
      else {
        const groups: [string, AgentSessionPublic[]][] = []
        for (const s of rows) {
          const k = groupOf(s.last_active_at)
          const g = groups.find((x) => x[0] === k)
          if (g) g[1].push(s)
          else groups.push([k, [s]])
        }
        list = groups.map(([k, items]) => (
          <div key={k}>
            <div className="sec-title">
              <span>{k}</span>
            </div>
            <div className="srows">
              {items.map((s) => {
                const on = s.id === sid
                const title = s.title || "新对话"
                return (
                  <div className={`srow ${on ? "on" : ""}`} key={s.id}>
                    <button
                      type="button"
                      className="srow-main"
                      aria-current={on || undefined}
                      onClick={() => open(s.id)}
                    >
                      <b>{hl(title, q)}</b>
                      <small>{snippet(s)}</small>
                    </button>
                    <time>{fmtTime(s.last_active_at)}</time>
                    <button
                      type="button"
                      className="icon-btn"
                      aria-label={`${title} 的更多操作`}
                      onClick={(e) => menu(e.currentTarget, s)}
                    >
                      <Ico n="more" />
                    </button>
                  </div>
                )
              })}
            </div>
          </div>
        ))
      }
    }
  } else if (reqs.isPending) list = <Loading />
  else if (reqs.isError)
    list = <ErrorBlank error={reqs.error} retry={() => void reqs.refetch()} />
  else {
    const n = norm(q)
    const rows = (reqs.data ?? []).filter(
      (r) => !n || norm(`${r.goal}\n${r.raw_text}`).includes(n),
    )
    if (!rows.length)
      list = n ? (
        <div className="blank">没有匹配的记录</div>
      ) : (
        <div className="blank">
          <b>还没有需求</b>
          想让 {agent.name}{" "}
          长期帮你留意合适的人？在对话里说「把需求发出去」，会出现在这里。
        </div>
      )
    else
      list = (
        <div className="srows">
          {rows.map((r) => (
            <div className="srow" key={r.id}>
              <button
                type="button"
                className="srow-main"
                onClick={() =>
                  openSheet({
                    title: "我的需求",
                    left: null,
                    right: { label: "完成" },
                    children: <ReqDetail id={r.id} />,
                  })
                }
              >
                <b>{hl(r.goal || r.raw_text, q)}</b>
                <small>{REQ_STATUS[r.status] ?? "进行中"}</small>
              </button>
              <time>{fmtTime(r.created_at)}</time>
            </div>
          ))}
        </div>
      )
  }

  return (
    <>
      <NavBar
        t="记录"
        right={
          <Circle icon="compose" label="新对话" onClick={() => open(null)} />
        }
      />
      <div className="scroll rec-scroll">
        <Seg
          items={REC_TABS}
          active={tab}
          onChange={(t: RecTab) => {
            lastTab = t
            setTab(t)
          }}
          id="rec-seg"
        />
        <SearchField
          value={q}
          onChange={setQ}
          placeholder={tab === "chats" ? "搜索对话" : "搜索需求"}
        />
        <div id="hres">{list}</div>
      </div>
    </>
  )
}
