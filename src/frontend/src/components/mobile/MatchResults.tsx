import { useInfiniteQuery } from "@tanstack/react-query"
import { UserRound } from "lucide-react"
import { useLayoutEffect, useRef } from "react"
import { MarketplaceService, type AgentMessagePublic } from "@/client"
import { CandidateChatChoices } from "./CandidatePaChat"

export function MatchResults({
  owner,
  message,
  openChat,
  openPa,
}: {
  owner: string
  message: AgentMessagePublic
  openChat: (candidateId: string) => void
  openPa: (candidateId: string) => void
}) {
  const matchId = message.content_json.match_run_id
  const requestId = message.content_json.match_request_id
  const results = useInfiniteQuery({
    queryKey: ["tiro-match", owner, message.id],
    initialPageParam: undefined as string | undefined,
    retry: false,
    queryFn: async ({ pageParam }) => {
      let id = typeof matchId === "string" ? matchId : undefined
      let count =
        typeof message.content_json.match_count === "number"
          ? message.content_json.match_count
          : undefined
      if (!id && typeof requestId === "string" && message.run_id) {
        const { data } = await MarketplaceService.postMatchRun({
          path: { request_id: requestId },
          headers: { "Idempotency-Key": "pa-match:" + message.run_id },
        })
        id = data.id
        count = data.candidate_count
      }
      if (!id) throw Error("Missing match run")
      const { data } = await MarketplaceService.listMatchResults({
        path: { run_id: id },
        query: { limit: 10, cursor: pageParam },
      })
      return { ...data, count }
    },
    getNextPageParam: (page) => page.next_cursor ?? undefined,
  })
  const card = useRef<HTMLElement>(null)
  const showResult = results.isSuccess
  useLayoutEffect(() => {
    const panel = card.current
    const scroller = panel?.closest<HTMLElement>(".pa-feed")
    if (!showResult || !panel || !scroller) return
    const content = panel.getBoundingClientRect()
    const viewport = scroller.getBoundingClientRect()
    // Keep the first result visible when the loading row grows into the list.
    if (content.top >= viewport.top && content.top < viewport.bottom) {
      scroller.scrollTop += Math.max(
        0,
        Math.min(
          content.top - viewport.top,
          content.bottom - viewport.bottom + 12,
        ),
      )
    }
  }, [showResult])
  const candidates = results.data?.pages.flatMap((page) => page.items) ?? []
  const total = results.data?.pages[0]?.count
  return (
    <section ref={card} className="pa-matches" aria-label="找人结果">
      {results.isPending && <p role="status">正在匹配候选人…</p>}
      {results.isError && !candidates.length && (
        <button className="match-action" onClick={() => void results.refetch()}>
          匹配暂时失败，重试
        </button>
      )}
      {results.isSuccess && !candidates.length && <p>暂时没有匹配的候选人。</p>}
      {candidates.length > 0 && (
        <>
          <h3>
            {total === undefined
              ? "匹配到的候选人"
              : "找到 " + total + " 位候选人"}
          </h3>
          <ul>
            {candidates.map((person) => (
              <li key={person.candidate_id}>
                <span className="match-avatar">
                  <UserRound size={17} />
                </span>
                <div>
                  <b>{person.title}</b>
                  {person.description && <p>{person.description}</p>}
                  {person.tags.length > 0 && (
                    <small>{person.tags.join(" · ")}</small>
                  )}
                  <CandidateChatChoices
                    openPerson={() => openChat(person.candidate_id)}
                    openPa={() => openPa(person.candidate_id)}
                  />
                  {!person.can_invite && <small>当前条件已变化，不能发送新邀请；已有连接仍可继续交流。</small>}
                </div>
              </li>
            ))}
          </ul>
          {results.hasNextPage && (
            <button
              className="match-action"
              disabled={results.isFetchingNextPage}
              onClick={() => void results.fetchNextPage()}
            >
              {results.isFetchingNextPage
                ? "正在加载…"
                : results.isFetchNextPageError
                  ? "加载失败，重试"
                  : "查看更多"}
            </button>
          )}
        </>
      )}
    </section>
  )
}
