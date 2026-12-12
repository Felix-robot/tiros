/* Web research in the conversation: the progress card while a search runs, and the result card
   (content_json.type == "web_research"): summary with numbered citations, the full report in place, sources,
   members of the user's communities who did related things. No share and no contact button here (V9 doc §5.3). */
import { type ReactNode, useEffect, useRef, useState } from "react"
import type {
  MemberRecommendation,
  RecommendedMember,
  WebResearchCard,
  WebResearchSourcePublic,
} from "@/client"
import { Orb } from "../../core/bot"
import { Ico, type IconName } from "../../core/icons"
import { openSheet } from "../../core/layers"
import { useNav } from "../../core/nav"
import { Md } from "./md"
import { Inst, PersonAv, type PersonBits, personRoute } from "./person"

const STEPS: [string, string][] = [
  ["UNDERSTANDING", "理解需求"],
  ["SEARCHING", "检索公开资料"],
  ["ORGANIZING", "整理来源"],
]

export function ResearchProgress({
  stage,
  onStop,
}: {
  stage: string | null
  onStop?: () => void
}) {
  const at = Math.max(
    0,
    STEPS.findIndex(([k]) => k === stage),
  )
  return (
    <div className="req rc" role="status" aria-live="polite">
      <div className="req-top">
        <b>
          <Orb state="searching" size={20} />
          正在查资料
        </b>
        {onStop ? (
          <button type="button" className="link rc-stop" onClick={onStop}>
            停止
          </button>
        ) : null}
      </div>
      <ol className="rc-steps">
        {STEPS.map(([k, l], i) => (
          <li
            key={k}
            className={`rc-step${i < at ? " done" : i === at ? " on" : ""}`}
          >
            <span className="dot" aria-hidden="true">
              {i < at ? <Ico n="check" /> : null}
            </span>
            {l}
            {i === at ? "…" : ""}
          </li>
        ))}
      </ol>
    </div>
  )
}

const HEAD: Record<string, [IconName, string]> = {
  completed: ["globe", "检索结果"],
  partial: ["globe", "部分结果"],
  no_results: ["search", "未找到资料"],
  failed: ["info", "检索失败"],
  quota_exceeded: ["clock", "次数已用完"],
}

const safeUrl = (u: string) => (/^https?:\/\//i.test(u) ? u : undefined)
const sourceDate = (s: WebResearchSourcePublic) =>
  s.published_at
    ? `发布于 ${s.published_at.slice(0, 10)}`
    : s.fetched_at
      ? `抓取于 ${s.fetched_at.slice(0, 10)}`
      : ""

function SourceList({
  sources,
  focus,
}: {
  sources: WebResearchSourcePublic[]
  focus?: number
}) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (focus == null) return
    const el = ref.current?.querySelector<HTMLElement>(`[data-n="${focus}"]`)
    el?.scrollIntoView({ block: "center" })
  }, [focus])
  return (
    <div className="glist src-list" ref={ref}>
      {sources.map((s) => (
        <a
          key={s.n}
          data-n={s.n}
          className={`row press${s.n === focus ? " flash" : ""}`}
          href={safeUrl(s.url)}
          target="_blank"
          rel="noopener noreferrer nofollow"
        >
          <span className="src-n">{s.n}</span>
          <span className="tx">
            <b>{s.title || s.url}</b>
            <small>{[s.site, sourceDate(s)].filter(Boolean).join(" · ")}</small>
          </span>
          <Ico n="chev" c="chev" />
        </a>
      ))}
    </div>
  )
}

function openSources(sources: WebResearchSourcePublic[], focus?: number) {
  openSheet({
    title: "来源",
    left: null,
    right: { label: "完成" },
    lead: "打开原网页核对内容和发布时间",
    children: <SourceList sources={sources} focus={focus} />,
  })
}

const memberBits = (m: RecommendedMember): PersonBits => ({
  userId: m.user_id,
  name: m.name || "同学",
  handle: m.handle,
  avatarMediaId: m.avatar_media_id,
  institution: m.institution,
  headline: m.headline,
})

function Members({ rec }: { rec: MemberRecommendation }) {
  const nav = useNav()
  return (
    <div className="list plain">
      {rec.members.map((m) => {
        const p = memberBits(m)
        return (
          <button
            type="button"
            key={m.user_id}
            className="crow compact press"
            onClick={() => void nav.push(personRoute(p))}
          >
            <PersonAv p={p} />
            <div className="mid">
              <div className="nm">
                <b>{p.name}</b>
              </div>
              <div className="pv">
                <Inst p={p} />
                {p.institution && (m.headline || m.featured_tags.length)
                  ? " · "
                  : null}
                {[m.headline, m.featured_tags.slice(0, 3).join(" · ")]
                  .filter(Boolean)
                  .join(" · ")}
              </div>
            </div>
            <Ico n="chev" c="chev" />
          </button>
        )
      })}
    </div>
  )
}

function Recommendation({ rec }: { rec: MemberRecommendation }) {
  if (!rec.members.length) return null
  return (
    <button
      type="button"
      className="tag-prop rc-rec press"
      onClick={() =>
        openSheet({
          title: "社群里的同学",
          left: null,
          right: { label: "完成" },
          foot: <p className="rc-confirm">{rec.confirm_text}</p>,
          children: <Members rec={rec} />,
        })
      }
    >
      <span>{rec.text}</span>
      <span className="stack" aria-hidden="true">
        {rec.members.slice(0, 3).map((m) => (
          <PersonAv key={m.user_id} p={memberBits(m)} />
        ))}
      </span>
    </button>
  )
}

export function ResearchCard({
  card,
  onRetry,
}: {
  card: WebResearchCard
  onRetry?: () => void
}) {
  const [open, setOpen] = useState(false)
  const sources = card.sources ?? []
  const has =
    (card.status === "completed" || card.status === "partial") &&
    sources.length > 0 &&
    !!card.summary
  const [ic, head] = HEAD[card.status] ?? HEAD.failed
  const cite = (n: number, key: string): ReactNode =>
    sources.some((s) => s.n === n) ? (
      <button
        key={key}
        type="button"
        className="cite"
        aria-label={`来源 ${n}`}
        onClick={() => openSources(sources, n)}
      >
        {n}
      </button>
    ) : (
      `[${n}]`
    )
  const full = card.report && card.report.trim() !== (card.summary ?? "").trim()
  const retry =
    card.retryable && onRetry ? (
      <div className="row2 rc-acts">
        <button type="button" className="btn gray sm press" onClick={onRetry}>
          重试
        </button>
      </div>
    ) : null
  return (
    <div className="req rc">
      <div className="req-top">
        <b>
          <Ico n={ic} />
          {head}
        </b>
      </div>
      {has ? (
        <>
          <p className="rc-asof">
            {card.status === "completed"
              ? `${card.as_of_text} · ${card.status_text}`
              : card.as_of_text}
          </p>
          <Md
            text={(open ? card.report : card.summary) ?? ""}
            cite={cite}
            cls="rc-sum"
          />
          {full ? (
            <button
              type="button"
              className="link rc-more"
              aria-expanded={open}
              onClick={() => setOpen(!open)}
            >
              {open ? "收起" : "查看完整报告"}
              <Ico n={open ? "collapse" : "expand"} />
            </button>
          ) : null}
          {card.status === "partial" ? (
            <>
              <p className="rc-miss">
                {card.missing.length
                  ? `没找到：${card.missing.join("、")}`
                  : card.status_text}
              </p>
              {retry}
            </>
          ) : null}
          {card.recommendation ? (
            <Recommendation rec={card.recommendation} />
          ) : null}
          <button
            type="button"
            className="rc-src press"
            onClick={() => openSources(sources)}
          >
            <Ico n="link" />
            <span>来源 {sources.length}</span>
            <Ico n="chev" c="chev" />
          </button>
        </>
      ) : (
        <>
          <p className="req-q rc-status">{card.status_text}</p>
          {card.status === "quota_exceeded" ? null : retry}
        </>
      )}
      <p className="ai-mark">AI 生成{has ? ` · ${card.source_notice}` : ""}</p>
    </div>
  )
}
