/* 举报 (V9 report flow, as a page): 1 reason → 2 details → 3 confirm → submitted; then 举报记录 (progress).
   Route: {n:"report", p:{kind:"post"|"comment"|"message", id, roomId?, label?}}; progress: {n:"report", p:{rid}}. */
import { useQuery } from "@tanstack/react-query"
import { useState } from "react"
import {
  ContentModerationService,
  ContentService,
  MessagingService,
} from "@/client"
import { Ico } from "../../core/icons"
import { Loading, NavBar, PillBtn } from "../../core/kit"
import { toast } from "../../core/layers"
import { type Route, useNav } from "../../core/nav"
import { fmtTime } from "../../core/util"
import { K, ms, msgErr } from "./data"

const REASONS = [
  "骚扰或不当言论",
  "虚假身份或冒充他人",
  "诈骗或违法信息",
  "色情或低俗内容",
  "垃圾广告",
  "其他",
] as const
type Reason = (typeof REASONS)[number]
const CONTENT_CODE: Record<
  Reason,
  "SPAM" | "HARASSMENT" | "FRAUD" | "ILLEGAL" | "OTHER"
> = {
  骚扰或不当言论: "HARASSMENT",
  虚假身份或冒充他人: "FRAUD",
  诈骗或违法信息: "ILLEGAL",
  色情或低俗内容: "OTHER",
  垃圾广告: "SPAM",
  其他: "OTHER",
}
const MESSAGE_CODE: Record<
  Reason,
  | "ACADEMIC_FRAUD"
  | "HARASSMENT"
  | "SCAM"
  | "SPAM"
  | "ILLEGAL_TRANSACTION"
  | "OTHER"
> = {
  骚扰或不当言论: "HARASSMENT",
  虚假身份或冒充他人: "OTHER",
  诈骗或违法信息: "SCAM",
  色情或低俗内容: "OTHER",
  垃圾广告: "SPAM",
  其他: "OTHER",
}
type Kind = "post" | "comment" | "message"
const KIND_LABEL: Record<Kind, string> = {
  post: "这条帖子",
  comment: "这条评论",
  message: "这条消息",
}

/* reports sent from this browser (message reports have no list on the server) */
interface Sent {
  id: string
  kind: Kind
  label: string
  reason: string
  detail: string
  at: number
  status: string
}
const SKEY = "tiros.msgs.reports"
function sentAll(): Record<string, Sent> {
  try {
    return JSON.parse(sessionStorage.getItem(SKEY) ?? "{}") as Record<
      string,
      Sent
    >
  } catch {
    return {}
  }
}
function remember(s: Sent) {
  try {
    sessionStorage.setItem(SKEY, JSON.stringify({ ...sentAll(), [s.id]: s }))
  } catch {
    /* only this visit then */
  }
}

function Rows({
  label,
  reason,
  detail,
}: {
  label: string
  reason: string
  detail: string
}) {
  return (
    <div className="glist set">
      <div className="row">
        <span className="tx">
          <b>对象</b>
        </span>
        <span className="val">{label}</span>
      </div>
      <div className="row">
        <span className="tx">
          <b>原因</b>
        </span>
        <span className="val">{reason}</span>
      </div>
      {detail ? (
        <div className="row" style={{ alignItems: "flex-start" }}>
          <span className="tx">
            <b>补充说明</b>
            <small style={{ whiteSpace: "pre-wrap" }}>{detail}</small>
          </span>
        </div>
      ) : null}
    </div>
  )
}

function ReportFlow({ r }: { r: Route }) {
  const nav = useNav()
  const kind: Kind =
    r.p?.kind === "comment"
      ? "comment"
      : r.p?.kind === "message"
        ? "message"
        : "post"
  const id = String(r.p?.id ?? r.id ?? "")
  const given = typeof r.p?.label === "string" ? r.p.label : ""
  const post = useQuery({
    queryKey: ["tiros", "msgs", "report-post", id],
    enabled: kind === "post" && !given && !!id,
    retry: false,
    staleTime: 60_000,
    queryFn: async () =>
      (await ContentService.getPost({ path: { post_id: id } })).data,
  })
  const label =
    given || (post.data ? `${post.data.author_name} 的帖子` : KIND_LABEL[kind])
  const [step, setStep] = useState(1)
  const [reason, setReason] = useState<Reason | null>(null)
  const [detail, setDetail] = useState("")
  const [busy, setBusy] = useState(false)
  const [rid, setRid] = useState("")

  const submit = async () => {
    if (!reason || busy) return
    setBusy(true)
    const details = `${reason}${detail.trim() ? `\n${detail.trim()}` : ""}`
    try {
      let res: { id: string; status: string }
      if (kind === "message")
        res = (
          await MessagingService.postReport({
            path: { message_id: id },
            body: { reason_code: MESSAGE_CODE[reason], details },
          })
        ).data
      else if (kind === "comment")
        res = (
          await ContentModerationService.moderationReportComment({
            path: { comment_id: id },
            body: { reason_code: CONTENT_CODE[reason], details },
          })
        ).data
      else
        res = (
          await ContentModerationService.moderationReportPost({
            path: { post_id: id },
            body: { reason_code: CONTENT_CODE[reason], details },
          })
        ).data
      remember({
        id: res.id,
        kind,
        label,
        reason,
        detail: detail.trim(),
        at: Date.now(),
        status: res.status,
      })
      setRid(res.id)
      setStep(4)
    } catch (e) {
      toast(msgErr(e))
    } finally {
      setBusy(false)
    }
  }

  const steps = <p className="rp-step">第 {Math.min(step, 3)} 步，共 3 步</p>
  const title =
    step === 1
      ? "举报"
      : step === 2
        ? "补充说明"
        : step === 3
          ? "确认举报"
          : "举报已提交"
  const right =
    step === 2 ? (
      <PillBtn label="下一步" onClick={() => setStep(3)} />
    ) : step === 3 ? (
      <PillBtn
        label={busy ? "正在提交…" : "提交"}
        disabled={busy}
        onClick={() => void submit()}
      />
    ) : step === 4 ? (
      <PillBtn label="完成" onClick={() => void nav.pop()} />
    ) : undefined
  return (
    <>
      <NavBar
        t={title}
        right={right}
        onBack={step === 2 || step === 3 ? () => setStep(step - 1) : undefined}
      />
      <div className="scroll set-scroll">
        {step === 1 ? (
          <>
            {steps}
            <p className="as-msg">为什么举报「{label}」？</p>
            <div className="glist set">
              {REASONS.map((t) => (
                <button
                  type="button"
                  key={t}
                  className="row press"
                  onClick={() => {
                    setReason(t)
                    setStep(2)
                  }}
                >
                  <span className="tx">
                    <b>{t}</b>
                  </span>
                  <Ico n="chev" c="chev" />
                </button>
              ))}
            </div>
          </>
        ) : step === 2 ? (
          <>
            {steps}
            <label className="field">
              <span>{reason}</span>
              <textarea
                maxLength={300}
                placeholder="补充时间、经过等细节（选填）"
                value={detail}
                onChange={(e) => setDetail(e.target.value)}
              />
            </label>
            <p className="foot">说明越具体，平台越容易核实。</p>
          </>
        ) : step === 3 ? (
          <>
            {steps}
            <Rows label={label} reason={reason ?? ""} detail={detail.trim()} />
            <p className="foot">提交后可以在「举报记录」里查看处理进度。</p>
          </>
        ) : (
          <>
            <div className="rp-done">
              <span className="rp-ok">
                <Ico n="check" />
              </span>
              <b>举报已提交</b>
              <p>
                举报编号{" "}
                <span className="mono-s">{rid.slice(0, 8).toUpperCase()}</span>
              </p>
              <p className="sub">平台处理后，这里的进度会更新。</p>
            </div>
            <button
              type="button"
              className="btn gray block"
              onClick={() => nav.replace({ n: "report", p: { rid } })}
            >
              查看进度
            </button>
          </>
        )}
      </div>
    </>
  )
}

const STEPS = ["已提交", "处理完成"]
function ReportProgress({ rid }: { rid: string }) {
  const local = sentAll()[rid]
  const mine = useQuery({
    queryKey: K.reports,
    enabled: local?.kind !== "message",
    staleTime: 0,
    queryFn: async () =>
      (await ContentModerationService.moderationListMyContentReports()).data,
  })
  const server = mine.data?.find((x) => x.id === rid)
  if (!local && !server)
    return (
      <>
        <NavBar t="举报记录" />
        <div className="scroll">
          {mine.isLoading ? (
            <Loading />
          ) : (
            <div className="blank">没有这条举报</div>
          )}
        </div>
      </>
    )
  const status = server?.status ?? local?.status ?? "OPEN"
  const reached = status === "RESOLVED" ? 1 : 0
  const at = local?.at ?? ms(server?.created_at)
  const reason = local?.reason ?? server?.details.split("\n")[0] ?? ""
  const detail =
    local?.detail ?? server?.details.split("\n").slice(1).join("\n") ?? ""
  const label = local?.label ?? (server?.comment_id ? "评论" : "帖子")
  return (
    <>
      <NavBar t="举报记录" />
      <div className="scroll set-scroll">
        <div className="rp-head">
          <small>举报编号</small>
          <b className="mono-s">{rid.slice(0, 8).toUpperCase()}</b>
        </div>
        <ol className="rp-steps">
          {STEPS.map((l, i) => (
            <li key={l} className={i <= reached ? "on" : ""}>
              <span className="dot" />
              <b>{l}</b>
              <small>
                {i === 0
                  ? fmtTime(at)
                  : i <= reached
                    ? server?.resolved_at
                      ? fmtTime(ms(server.resolved_at))
                      : ""
                    : i === reached + 1
                      ? "等待处理"
                      : ""}
              </small>
            </li>
          ))}
        </ol>
        <Rows label={label} reason={reason} detail={detail} />
        {server?.resolution ? (
          <p className="foot">处理结果：{server.resolution}</p>
        ) : null}
        <p className="foot">
          平台处理后，这里会显示结果；在那之前显示「等待处理」。
        </p>
      </div>
    </>
  )
}

export function ReportScreen({ r }: { r: Route }) {
  const rid = typeof r.p?.rid === "string" ? r.p.rid : ""
  return rid ? <ReportProgress rid={rid} /> : <ReportFlow r={r} />
}
