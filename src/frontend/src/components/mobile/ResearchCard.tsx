import { useQuery } from "@tanstack/react-query"
import { Check, ExternalLink, FileSearch, Info, Search, UsersRound } from "lucide-react"
import { useEffect, useState } from "react"
import { PersonaService, type WebResearchCard } from "@/client"
import {
  citeParts,
  reportBlocks,
  researchProgressFrom,
  researchSteps,
  sourceDate,
  type ReportPart,
  type ResearchProgress,
} from "./researchReport"

const heading = {
  completed: "检索结果",
  partial: "部分结果",
  no_results: "未找到资料",
  failed: "检索失败",
  quota_exceeded: "次数已用完",
}

export function ResearchCard({
  owner,
  messageId,
  card,
  retry,
  openPerson,
}: {
  owner: string
  messageId: string
  card: WebResearchCard
  retry: (question: string) => void
  openPerson: (userId: string) => void
}) {
  const [reportOpen, setReportOpen] = useState(false)
  const [sourcesOpen, setSourcesOpen] = useState(false)
  const [focus, setFocus] = useState(0)
  const [peopleOpen, setPeopleOpen] = useState(false)
  const quota = useQuery({
    queryKey: ["web-research-quota", owner],
    queryFn: async () => (await PersonaService.getWebResearchQuota()).data,
    staleTime: 30000,
  })
  const sourceId = (n: number) => `research-${messageId}-source-${n}`
  function cite(n: number) {
    setSourcesOpen(true)
    setFocus(n)
    requestAnimationFrame(() =>
      document.getElementById(sourceId(n))?.scrollIntoView({ block: "nearest", behavior: "smooth" }),
    )
  }
  const text = (parts: ReportPart[]) =>
    parts.map((part, index) =>
      typeof part === "string" ? (
        part
      ) : (
        <button
          key={index}
          type="button"
          className="research-cite"
          aria-label={`查看来源 ${part.cite}`}
          onClick={() => cite(part.cite)}
        >
          [{part.cite}]
        </button>
      ),
    )
  const recommendation = card.recommendation
  return (
    <section className={`research-card ${card.status}`} aria-label="检索结果">
      <header>
        <FileSearch size={17} />
        <strong>{heading[card.status]}</strong>
        {card.sources.length > 0 && <small>{card.as_of_text}</small>}
      </header>
      {card.question && <p className="research-question">{card.question}</p>}
      <p className="research-status">{card.status_text}</p>
      {card.summary && <p className="research-summary">{text(citeParts(card.summary))}</p>}
      {(card.report || card.sources.length > 0) && (
        <div className="research-actions">
          {card.report && (
            <button
              type="button"
              className={reportOpen ? "" : "primary"}
              onClick={() => setReportOpen((value) => !value)}
            >
              {reportOpen ? "收起报告" : "查看完整报告"}
            </button>
          )}
          {card.sources.length > 0 && (
            <button type="button" onClick={() => setSourcesOpen((value) => !value)}>
              {sourcesOpen ? "收起来源" : `查看来源 (${card.sources.length})`}
            </button>
          )}
        </div>
      )}
      {reportOpen && card.report && (
        <div className="research-report">
          {reportBlocks(card.report).map((block, index) =>
            block.kind === "heading" ? (
              <h4 key={index}>{text(block.parts)}</h4>
            ) : block.kind === "item" ? (
              <p key={index} className="item">
                {text(block.parts)}
              </p>
            ) : (
              <p key={index}>{text(block.parts)}</p>
            ),
          )}
          <small>没有标注编号的内容没有来源支撑，请谨慎参考。</small>
        </div>
      )}
      {sourcesOpen && (
        <>
          <ol className="research-sources">
            {card.sources.map((source) => (
              <li
                key={source.n}
                id={sourceId(source.n)}
                className={focus === source.n ? "focused" : ""}
              >
                <span>{source.n}</span>
                <div>
                  <b>{source.title}</b>
                  <small>
                    {[source.site, sourceDate(source)].filter(Boolean).join(" · ")}
                  </small>
                  <a href={source.url} target="_blank" rel="noreferrer noopener">
                    <ExternalLink size={13} />
                    查看原文
                  </a>
                </div>
              </li>
            ))}
          </ol>
          <p className="research-notice">
            <Info size={13} />
            {card.source_notice}
          </p>
        </>
      )}
      {card.retryable && card.question && (
        <button type="button" className="match-action" onClick={() => retry(card.question!)}>
          重试
        </button>
      )}
      {recommendation && recommendation.members.length > 0 && (
        <div className="research-recommend">
          <p>
            <UsersRound size={15} />
            {recommendation.text}
          </p>
          {!peopleOpen ? (
            <button type="button" className="match-action" onClick={() => setPeopleOpen(true)}>
              看看
            </button>
          ) : (
            <>
              <ul>
                {recommendation.members.map((member) => (
                  <li key={`${member.community_id}-${member.user_id}`}>
                    <div>
                      <b>{member.name || "群成员"}</b>
                      {member.headline && <p>{member.headline}</p>}
                      {(member.featured_tags.length > 0 || member.matched_terms.length > 0) && (
                        <small>
                          {[...member.featured_tags, ...member.matched_terms.filter((term) => !member.featured_tags.includes(term))]
                            .slice(0, 5)
                            .join(" · ")}
                        </small>
                      )}
                    </div>
                    <button type="button" onClick={() => openPerson(member.user_id)}>
                      查看主页
                    </button>
                  </li>
                ))}
              </ul>
              <small>{recommendation.confirm_text}</small>
            </>
          )}
        </div>
      )}
      {quota.data && (
        <small className="research-quota">
          今天还可检索 {quota.data.remaining} 次（共 {quota.data.limit} 次）
        </small>
      )}
    </section>
  )
}

// Live 检索中 steps from the run's SSE stream (agent.research.progress events).
export function useResearchProgress(runId: string | null): ResearchProgress | null {
  const [progress, setProgress] = useState<ResearchProgress | null>(null)
  useEffect(() => {
    if (!runId) return
    const controller = new AbortController()
    let cursor = 0
    const read = async () => {
      for (let attempt = 0; attempt < 3 && !controller.signal.aborted; attempt++) {
        try {
          const token = localStorage.getItem("access_token")
          const response = await fetch(
            `${import.meta.env.VITE_API_URL ?? ""}/api/v1/agent/runs/${runId}/events`,
            {
              headers: {
                ...(token ? { Authorization: `Bearer ${token}` } : {}),
                ...(cursor ? { "Last-Event-ID": String(cursor) } : {}),
              },
              signal: controller.signal,
            },
          )
          if (!response.ok || !response.body) return
          const reader = response.body.getReader()
          const decoder = new TextDecoder()
          let buffer = ""
          while (!controller.signal.aborted) {
            const { done, value } = await reader.read()
            if (done) return
            buffer += decoder.decode(value, { stream: true })
            const end = buffer.lastIndexOf("\n\n")
            if (end < 0) continue
            const complete = buffer.slice(0, end)
            buffer = buffer.slice(end + 2)
            for (const id of complete.matchAll(/^id: (\d+)$/gm)) cursor = Number(id[1])
            const latest = researchProgressFrom(complete)
            if (latest) setProgress(latest)
          }
        } catch {
          if (controller.signal.aborted) return
          await new Promise((resolve) => window.setTimeout(resolve, 800))
        }
      }
    }
    void read()
    return () => controller.abort()
  }, [runId])
  return progress
}

export function ResearchProgressCard({ progress }: { progress: ResearchProgress }) {
  const current = Math.max(
    0,
    researchSteps.findIndex((step) => step.stage === progress.stage),
  )
  return (
    <section className="research-card research-progress" aria-label="检索中">
      <header>
        <Search size={17} />
        <strong>检索中</strong>
      </header>
      <ol>
        {researchSteps.map((step, index) => (
          <li
            key={step.stage}
            className={index < current ? "done" : index === current ? "current" : ""}
          >
            <span>{index < current && <Check size={12} />}</span>
            <div>
              <b>{step.title}</b>
              <small>{index === current && progress.text ? progress.text : step.hint}</small>
            </div>
          </li>
        ))}
      </ol>
    </section>
  )
}
