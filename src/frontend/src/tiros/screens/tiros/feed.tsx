/* Pieces of the agent conversation besides plain text: memory proposals (V9 memNote), the insight reminder,
   a run that is still working, waiting for approval, or ended without a reply. */
import { useQueryClient } from "@tanstack/react-query"
import { useEffect, useState } from "react"
import {
  AgentService,
  type AgentSessionPublic,
  type MemoryProposalPublic,
} from "@/client"
import { qk } from "../../api/me"
import { Orb } from "../../core/bot"
import { Ico } from "../../core/icons"
import { TagChip } from "../../core/kit"
import { toast } from "../../core/layers"
import { SCREENS, useNav } from "../../core/nav"
import { toMs } from "../../core/util"
import { agentErrorText, ak, memLines, memTags, useRequest } from "./data"
import { Searching } from "./match"
import { ResearchProgress } from "./research"
import {
  check,
  decide,
  type RunState,
  retry,
  SETTLED,
  send,
  stop,
  useRuns,
} from "./runs"

/* ---------------- what the agent proposes to remember ---------------- */
const decided = new Map<string, "APPROVED" | "REJECTED">()

export function ProposalNote({ p }: { p: MemoryProposalPublic }) {
  const qc = useQueryClient()
  const nav = useNav()
  const [state, setState] = useState(decided.get(p.id) ?? p.status)
  const [busy, setBusy] = useState(false)
  const lines = memLines(p.content)
  const tags = memTags(p.content)
  const isCard = p.proposal_type === "PROFILE_PATCH"
  /* optimistic: the card turns into 已记住 / 没有记住这条 at once; a failure puts the buttons back */
  const act = async (ok: boolean) => {
    if (busy) return
    setBusy(true)
    const s = ok ? "APPROVED" : "REJECTED"
    const was = state
    decided.set(p.id, s)
    setState(s)
    try {
      if (ok)
        await AgentService.approveMemoryProposal({
          path: { proposal_id: p.id },
          throwOnError: true,
        })
      else
        await AgentService.rejectMemoryProposal({
          path: { proposal_id: p.id },
          throwOnError: true,
        })
      toast(
        ok ? (isCard ? "AI 供需名片已生效" : "已记住") : "已忽略",
        ok ? "check" : undefined,
      )
      for (const queryKey of [
        ak.proposals,
        ak.memories,
        qk.myProfile,
        ["tiros", "people"],
        ["person"],
      ])
        void qc.invalidateQueries({ queryKey })
    } catch (e) {
      decided.delete(p.id)
      setState(was)
      toast(agentErrorText(e))
      void qc.invalidateQueries({ queryKey: ak.proposals })
    } finally {
      setBusy(false)
    }
  }
  const text = lines.join("；") || tags.join("、")
  if (state === "REJECTED")
    return (
      <div className="mem-note">
        <p>
          <Ico n="brain" />
          <span className="dim">没有记住这条</span>
        </p>
      </div>
    )
  if (state !== "PENDING")
    return (
      <div className="mem-note">
        <p>
          <Ico n={isCard ? "spark" : "brain"} />
          <span>{isCard ? `已更新供需名片：${text}` : `已记住：${text}`}</span>
          <button
            type="button"
            className="link"
            onClick={() => void nav.push({ n: isCard ? "me" : "memory" })}
          >
            查看
          </button>
        </p>
      </div>
    )
  return (
    <div className="mem-note">
      <p>
        <Ico n={isCard ? "spark" : "brain"} />
        <span>
          {isCard ? `AI 为你总结的供需名片：${text}` : `想记住：${text}`}
        </span>
        <button
          type="button"
          className="link"
          onClick={() => void nav.push({ n: isCard ? "editme" : "memory" })}
        >
          {isCard ? "手动微调" : "查看"}
        </button>
      </p>
      <div className="tag-prop">
        {tags.length ? (
          <>
            <span>
              {isCard
                ? "确认后将同步到你的公开名片与搜索标签："
                : "要显示在你的主页标签里吗？"}
            </span>
            <div className="tags">
              {tags.map((t) => (
                <TagChip key={t} label={t} icon="plus" cls="line" />
              ))}
            </div>
          </>
        ) : (
          <span>确认后才会记住，并写进你的资料。</span>
        )}
        <div className="row2">
          <button
            type="button"
            className="btn gray sm press"
            disabled={busy}
            onClick={() => void act(false)}
          >
            不用
          </button>
          <button
            type="button"
            className="btn primary sm press"
            disabled={busy}
            onClick={() => void act(true)}
          >
            {isCard ? "生成并公开名片" : tags.length ? "记住并显示" : "记住"}
          </button>
        </div>
      </div>
    </div>
  )
}

/* ---------------- 有 N 条待确认: profile insights the agent drafted ---------------- */
export function InsightNote({
  r,
}: {
  r: { text?: unknown; badge?: unknown; action?: unknown }
}) {
  const nav = useNav()
  const label = (r.action as { label?: unknown } | undefined)?.label
  return (
    <div className="mem-note">
      <p>
        <Ico n="spark" />
        <span>
          {String(r.text ?? "")}
          {r.badge ? (
            <span className="mtag pa-badge">{String(r.badge)}</span>
          ) : null}
        </span>
        <button
          type="button"
          className="link"
          onClick={() =>
            void nav.push(SCREENS.insights ? { n: "insights" } : { n: "me" })
          }
        >
          {typeof label === "string" && label ? label : "去看看"}
        </button>
      </p>
    </div>
  )
}

/* ---------------- a run in the conversation ---------------- */
export function Thinking() {
  const [show, setShow] = useState(false)
  useEffect(() => {
    const t = window.setTimeout(() => setShow(true), 300)
    return () => window.clearTimeout(t)
  }, [])
  if (!show) return null
  return (
    <div className="t-think" role="status">
      <Orb state="composing" size={20} />
      <span className="sr">正在回复</span>
    </div>
  )
}

function ApprovalCard({ run }: { run: RunState }) {
  const qc = useQueryClient()
  const ap = run.approval
  const s = ap?.summary ?? {}
  const preview = (
    s.preview && typeof s.preview === "object" ? s.preview : {}
  ) as Record<string, unknown>
  const publish = ap?.action === "PUBLISH_REQUEST"
  const req = useRequest(publish ? String(preview.request_id ?? "") : null)
  if (!ap) return null
  const effects = Array.isArray(s.effects) ? s.effects.map(String) : []
  const expired = ap.expiresAt ? toMs(ap.expiresAt) < Date.now() : false
  const r = req.data
  return (
    <div className="req pa-ok">
      <div className="req-top">
        <b>
          <Ico n="spark" />
          {String(s.summary ?? "确认这一步")}
        </b>
      </div>
      {publish && r ? (
        <>
          <p className="req-q">{r.goal || r.raw_text}</p>
          <div className="tags">
            <TagChip label={r.remote_allowed ? "不限" : r.location || "同城"} />
            {r.required_tags.slice(0, 4).map((t) => (
              <TagChip key={t} label={t} cls="line" />
            ))}
          </div>
        </>
      ) : typeof preview.initial_message === "string" ? (
        <p className="req-q">{preview.initial_message}</p>
      ) : null}
      {effects.length ? <p className="pa-eff">{effects.join("；")}</p> : null}
      {expired ? (
        <p className="pa-eff">这次确认已过期，可以重新说一次。</p>
      ) : (
        <div className="row2 pa-acts">
          <button
            type="button"
            className="btn gray sm press"
            disabled={run.busy}
            onClick={() => void decide(qc, run.id, false)}
          >
            {publish ? "取消发布" : "取消操作"}
          </button>
          <button
            type="button"
            className="btn primary sm press"
            disabled={run.busy}
            onClick={() => void decide(qc, run.id, true)}
          >
            {publish ? "确认发布" : "确认执行"}
          </button>
        </div>
      )}
      <p className="ai-mark">AI 生成 · 确认后才会{publish ? "发布" : "执行"}</p>
    </div>
  )
}

/** a user message whose run has no reply yet: working, waiting for approval, or ended without one */
export function PendingRun({
  runId,
  session,
  text,
  last,
}: {
  runId: string
  session: AgentSessionPublic
  text: string
  last: boolean
}) {
  const qc = useQueryClient()
  const { runs } = useRuns()
  const st = runs[runId]
  useEffect(() => {
    if (!st) void check(qc, runId, session.id)
  }, [st, qc, runId, session.id])
  if (!st) return null
  if (st.status === "AWAITING_APPROVAL" && st.approval)
    return <ApprovalCard run={st} />
  if (st.approved === "PUBLISH_REQUEST") return <Searching />
  if (st.live || st.busy)
    return st.research ? (
      <ResearchProgress
        stage={st.stage}
        onStop={() => void stop(qc, runId, session.id)}
      />
    ) : (
      <Thinking />
    )
  if (!SETTLED.has(st.status))
    return (
      <div className="pa-state">
        还在处理，
        <button
          type="button"
          className="link"
          onClick={() => void check(qc, runId, session.id, true)}
        >
          刷新看看
        </button>
      </div>
    )
  if (st.status === "CANCELLED") return <div className="pa-state">已停止</div>
  if (st.status === "FAILED_RETRYABLE")
    return (
      <div className="pa-state">
        模型服务暂时不可用，已完成的草稿仍保留。
        <button
          type="button"
          className="link"
          onClick={() => void retry(qc, runId, session.id)}
        >
          继续重试
        </button>
      </div>
    )
  if (st.status === "FAILED_FINAL")
    return (
      <div className="pa-state">
        这次没有完成
        {st.error &&
        /[\u4e00-\u9fa5]/.test(st.error) &&
        !/[(){}[\]=]|SQL|Error|Exception/i.test(st.error) &&
        st.error.length <= 60
          ? `：${st.error}`
          : "，请重新发送。"}
        {last ? (
          <button
            type="button"
            className="link"
            onClick={() => void send(qc, { session, text })}
          >
            重新发送
          </button>
        ) : null}
      </div>
    )
  return null
}

/** under a stored "model unavailable" reply: retry the same run while the server still allows it */
export function RetryRun({
  runId,
  sessionId,
}: {
  runId: string
  sessionId: string
}) {
  const qc = useQueryClient()
  const { runs } = useRuns()
  const st = runs[runId]
  useEffect(() => {
    if (!st) void check(qc, runId, sessionId)
  }, [st, qc, runId, sessionId])
  if (st?.live || st?.busy) return <Thinking />
  if (st?.status !== "FAILED_RETRYABLE") return null
  return (
    <div className="pa-state">
      <button
        type="button"
        className="link"
        onClick={() => void retry(qc, runId, sessionId)}
      >
        继续重试
      </button>
    </div>
  )
}
