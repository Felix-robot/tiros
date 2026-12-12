/* @Tiro 总结: a member's message with @Tiro (or the old @Tiros) and 总结/整理/归纳/纪要 asks Tiros to summarise the room. The
   summary arrives as a group message of kind TIROS_SUMMARY; SummaryCard draws it as Tiros's card. Owners and
   moderators can append its decisions and todos to the 项目说明's 进度. */
import { useQueryClient } from "@tanstack/react-query"
import { type ReactNode, useState } from "react"
import { CommunitiesService } from "@/client"
import { Ico } from "../../core/icons"
import { toast } from "../../core/layers"
import { useNav } from "../../core/nav"
import { briefKey } from "./brief"
import { msgErr } from "./data"
import "./brief.css"

/** @Tiro, or the old spelling @Tiros; CJK may follow directly (same pattern as the server) */
const MENTION = /@tiros?(?![a-z0-9_])/i
const WORDS = /总结|整理|归纳|纪要/
/** the same test the server uses: such a message asks for a summary, not for people */
export const isSummaryAsk = (text: string) =>
  MENTION.test(text) && WORDS.test(text)

/** the X-Tiros-Summary header of a sent group message, as a toast */
export function summaryToast(headers: unknown, openPlan?: () => void) {
  const h = headers as Record<string, unknown> | undefined
  const v = String(h?.["x-tiros-summary"] ?? "")
  if (v === "queued") toast("Tiro 正在整理…")
  else if (v === "rate_limited") toast("两分钟内已经总结过了")
  else if (v === "quota_exceeded") quotaToast(openPlan)
  /* X-Tiros-Reply: any other @Tiro message without a find-people ask gets Tiro's short reply */
  const r = String(h?.["x-tiros-reply"] ?? "")
  if (r === "rate_limited") toast("Tiro 刚回复过，稍等一会儿再问")
  else if (r === "quota_exceeded") quotaToast(openPlan)
}

/** daily limit reached: one short sentence and a way to the plan page */
function quotaToast(openPlan?: () => void) {
  toast(
    "今天的 Tiro 次数用完了，明天再来",
    undefined,
    openPlan ? { label: "看看会员", onClick: openPlan } : undefined,
  )
}

interface Todo {
  text: string
  owner: string
}
const strs = (v: unknown): string[] =>
  Array.isArray(v)
    ? v.filter((x): x is string => typeof x === "string" && !!x.trim())
    : []
const todos = (v: unknown): Todo[] =>
  Array.isArray(v)
    ? v
        .map((x) =>
          typeof x === "string"
            ? { text: x, owner: "" }
            : {
                text: String((x as Todo)?.text ?? ""),
                owner: String((x as Todo)?.owner ?? ""),
              },
        )
        .filter((t) => t.text.trim())
    : []

export function SummaryCard({
  cid,
  id,
  json,
  canApply,
  time,
}: {
  cid: string | undefined
  id: string
  json: Record<string, unknown> | null | undefined
  canApply: boolean
  time: ReactNode
}) {
  const nav = useNav()
  const qc = useQueryClient()
  const [busy, setBusy] = useState(false)
  const j = json ?? {}
  const points = strs(j.points)
  const decisions = strs(j.decisions)
  const todo = todos(j.todos)
  const open = strs(j.open_questions)
  const n = Number(j.message_count) || 0
  const nothing =
    !points.length && !decisions.length && !todo.length && !open.length
  const apply = async () => {
    if (!cid || busy) return
    setBusy(true)
    try {
      const b = (
        await CommunitiesService.postCommunityBriefApplySummary({
          path: { community_id: cid },
          body: { message_id: id },
        })
      ).data
      qc.setQueryData(briefKey(cid), b)
      toast("已写进项目说明的进度", "check", {
        label: "查看",
        onClick: () => void nav.push({ n: "brief", id: cid }),
      })
    } catch (e) {
      const code = (e as { response?: { data?: { code?: unknown } } })?.response
        ?.data?.code
      toast(
        code === "SUMMARY_EMPTY" ? "这次总结里没有已定的事和待办" : msgErr(e),
      )
    } finally {
      setBusy(false)
    }
  }
  const list = (t: string, items: ReactNode[]) =>
    items.length ? (
      <div className="sum-sec">
        <h4>{t}</h4>
        <ul>{items}</ul>
      </div>
    ) : null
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
        <div className="msg tiros sum-card">
          <b className="sum-t">Tiro 群聊总结{n ? ` · ${n} 条消息` : ""}</b>
          {nothing ? (
            <p className="sum-none">这段讨论里没有整理出要点。</p>
          ) : null}
          {list(
            "要点",
            points.map((p) => <li key={p}>{p}</li>),
          )}
          {list(
            "已定",
            decisions.map((p) => <li key={p}>{p}</li>),
          )}
          {list(
            "待办",
            todo.map((t) => (
              <li key={t.text + t.owner}>
                {t.text}
                {t.owner ? <span className="sum-owner">{t.owner}</span> : null}
              </li>
            )),
          )}
          {list(
            "还没定",
            open.map((p) => <li key={p}>{p}</li>),
          )}
          {canApply && cid && !nothing ? (
            <button
              type="button"
              className="btn tinted sm sum-apply"
              disabled={busy}
              onClick={() => void apply()}
            >
              {busy ? "正在写入…" : "写进项目说明"}
            </button>
          ) : null}
          {time}
        </div>
      </div>
    </div>
  )
}
