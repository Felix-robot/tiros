/* Tiros (root tab): the Personal Agent conversation. V9 header (menu · the bot and its name · records; calls are not in this release),
   the feed with day separators, and the composer. Messages, runs, research, memory proposals and find-people
   results all come from the Agent API; a run in progress shows in place and makes the agent look busy. */
import { useQueryClient } from "@tanstack/react-query"
import { type ReactNode, useEffect, useLayoutEffect, useRef } from "react"
import type {
  AgentMessagePublic,
  MemoryProposalPublic,
  WebResearchCard,
} from "@/client"
import { AgentAv } from "../../core/bot"
import {
  Blank,
  Circle,
  Composer,
  ErrorBlank,
  Hdr,
  Loading,
  MenuBtn,
} from "../../core/kit"
import { reduce } from "../../core/motion"
import { useNav } from "../../core/nav"
import { dayLabel, startOfDay, toMs } from "../../core/util"
import { useCurrentSession, useMessages, useProposals, useQuota } from "./data"
import {
  InsightNote,
  PendingRun,
  ProposalNote,
  RetryRun,
  Thinking,
} from "./feed"
import { PeopleFoundCard, type PeopleSearchCard } from "./found"
import {
  AiCardStarter,
  ProfileNudge,
  useFirstRunGuide,
  useProfileIncomplete,
} from "./guide"
import { useAgentIdentity } from "./look"
import { MatchCard } from "./match"
import { Md } from "./md"
import { ResearchCard } from "./research"
import { discard, resend, retry, send, useRuns } from "./runs"

/** a research retry is a new question: keep the user's words, asking for a search when they did not */
const retryPrompt = (q: string) =>
  /帮我查|查一下|搜一下|检索|上网查/.test(q) ? q : `帮我查一下：${q}`

export function TirosScreen() {
  const nav = useNav()
  const qc = useQueryClient()
  const agent = useAgentIdentity()
  const { session, sid, q: sessions } = useCurrentSession()
  const msgs = useMessages(sid)
  const pendingP = useProposals("PENDING")
  const approvedP = useProposals("APPROVED")
  const rejectedP = useProposals("REJECTED")
  const quota = useQuota()
  const { runs, out } = useRuns()
  const scroll = useRef<HTMLDivElement>(null)
  const incomplete = useProfileIncomplete()
  useFirstRunGuide()

  const all: AgentMessagePublic[] = msgs.data
    ? [...msgs.data.pages].reverse().flat()
    : []
  const mine = out.filter((o) => o.sessionId === sid)
  const working =
    Object.values(runs).some(
      (r) => r.sessionId === sid && (r.live || r.busy),
    ) || mine.some((o) => !o.error)

  /* keep the newest in view: on opening a conversation, and when something arrives while the user is near the end */
  const seen = useRef<{ sid: string | null; tail: string; shown: boolean }>({
    sid: null,
    tail: "",
    shown: false,
  })
  /* h: the feed's height last handled; keep: distance from the bottom to hold while older messages load */
  const pin = useRef({ h: 0, keep: -1, opened: 0 })
  const tail = `${all.length}:${mine.length}:${working}`
  useLayoutEffect(() => {
    const sc = scroll.current
    const was = seen.current
    if (!sc || (was.tail === tail && was.sid === sid)) return
    const p = pin.current
    /* a conversation counts as opened once its messages are on screen */
    const fresh = was.sid !== sid || !was.shown
    const near = sc.scrollHeight - sc.scrollTop - sc.clientHeight < 240
    if (p.keep >= 0 && !fresh) {
      sc.scrollTop = sc.scrollHeight - p.keep
      p.keep = -1
    } else if (fresh || near) {
      if (fresh || reduce()) sc.scrollTop = sc.scrollHeight
      else sc.scrollTo({ top: sc.scrollHeight, behavior: "smooth" })
    }
    if (fresh) p.opened = performance.now()
    p.h = (sc.firstElementChild as HTMLElement | null)?.offsetHeight ?? 0
    seen.current = { sid, tail, shown: tail !== "0:0:false" }
  }, [sid, tail])
  /* cards fill in after they arrive (results, sources): stay at the end if the user was there */
  useEffect(() => {
    const sc = scroll.current
    const feed = sc?.firstElementChild as HTMLElement | null | undefined
    if (!sc || !feed) return
    const ro = new ResizeObserver(() => {
      const p = pin.current
      const h = feed.offsetHeight
      const grew = h - p.h
      p.h = h
      if (grew <= 0) return
      if (p.keep >= 0) {
        sc.scrollTop = sc.scrollHeight - p.keep
        p.keep = -1
        return
      }
      if (sc.scrollHeight - grew - sc.scrollTop - sc.clientHeight > 240) return
      if (reduce() || performance.now() - p.opened < 1500)
        sc.scrollTop = sc.scrollHeight
      else sc.scrollTo({ top: sc.scrollHeight, behavior: "smooth" })
    })
    ro.observe(feed)
    return () => ro.disconnect()
  }, [])

  const name = agent.name
  const head = (
    <Hdr
      cls="root tiros-hd pa-hd"
      l={
        <div className="hdr-side">
          <MenuBtn />
        </div>
      }
      c={
        <button
          type="button"
          className="pa-head"
          aria-label={`${name}，形象、人设与记忆`}
          onClick={() => void nav.push({ n: "agent" })}
        >
          <AgentAv look={agent.look} size={64} cls="pa" name={name} />
          <b>{name}</b>
        </button>
      }
      r={
        <div className="hdr-side r">
          <Circle
            icon="history"
            label="对话记录"
            onClick={() => void nav.push({ n: "records" })}
          />
        </div>
      }
    />
  )

  /* who asked what in each run, and the proposals made while it ran */
  const asked = new Map<string, AgentMessagePublic>()
  const replied = new Set<string>()
  for (const m of all)
    if (m.run_id) {
      if (m.role === "user") asked.set(m.run_id, m)
      else replied.add(m.run_id)
    }
  const props = new Map<string, MemoryProposalPublic[]>()
  const proposals = [
    ...(pendingP.data ?? []),
    ...(approvedP.data ?? []),
    ...(rejectedP.data ?? []),
  ]
  for (const p of proposals) {
    const t = toMs(p.created_at)
    let at: AgentMessagePublic | null = null
    for (const m of all) {
      if (m.role !== "assistant" || !m.run_id) continue
      const u = asked.get(m.run_id)
      if (u && toMs(u.created_at) <= t && t <= toMs(m.created_at) + 1000) at = m
    }
    if (at) props.set(at.id, [...(props.get(at.id) ?? []), p])
  }
  const lastFailure = [...all]
    .reverse()
    .find(
      (m) =>
        m.role === "assistant" &&
        (m.content_json as { failure_code?: unknown })?.failure_code,
    )

  const items: ReactNode[] = []
  let day = -1
  const add = (at: string | number, node: ReactNode) => {
    const d = startOfDay(toMs(at))
    if (d !== day) {
      items.push(
        <div className="day" key={`day-${d}`}>
          {dayLabel(at)}
        </div>,
      )
      day = d
    }
    items.push(node)
  }
  const lastUser = [...all].reverse().find((m) => m.role === "user")
  const lastReply = [...all].reverse().find((m) => m.role === "assistant")
  for (const m of all) {
    if (m.role === "user") {
      add(
        m.created_at,
        <div className="me-text" key={m.id}>
          {m.content}
        </div>,
      )
      if (m.run_id && !replied.has(m.run_id) && session)
        items.push(
          <PendingRun
            key={`run-${m.id}`}
            runId={m.run_id}
            session={session}
            text={m.content}
            last={m === lastUser}
          />,
        )
      continue
    }
    if (m.role !== "assistant") continue
    const cj = (m.content_json ?? {}) as Record<string, unknown>
    const nodes: ReactNode[] = []
    if (cj.type === "web_research") {
      const card = cj as unknown as WebResearchCard
      const runId = m.run_id
      const question =
        card.question || (runId ? asked.get(runId)?.content : "") || ""
      nodes.push(
        <ResearchCard
          key={m.id}
          card={card}
          onRetry={() => {
            const st = runId ? runs[runId] : undefined
            if (runId && sid && st?.status === "FAILED_RETRYABLE")
              void retry(qc, runId, sid)
            else void send(qc, { session, text: retryPrompt(question) })
          }}
        />,
      )
    } else {
      if (m.content.trim())
        nodes.push(
          <div className="t-text" key={m.id}>
            <Md text={m.content} />
            <p className="ai-mark">AI 生成</p>
          </div>,
        )
      if (cj.type === "people_search")
        nodes.push(
          <PeopleFoundCard
            key={`found-${m.id}`}
            card={cj as unknown as PeopleSearchCard}
            session={session}
            latest={m === lastReply}
          />,
        )
      if (cj.match_run_id || cj.match_request_id)
        nodes.push(<MatchCard key={`match-${m.id}`} msg={m} />)
      if (cj.failure_code && m === lastFailure && m.run_id && sid)
        nodes.push(
          <RetryRun key={`retry-${m.id}`} runId={m.run_id} sessionId={sid} />,
        )
    }
    for (const p of props.get(m.id) ?? [])
      nodes.push(<ProposalNote key={`prop-${p.id}`} p={p} />)
    if (cj.insight_reminder && typeof cj.insight_reminder === "object")
      nodes.push(
        <InsightNote
          key={`ins-${m.id}`}
          r={cj.insight_reminder as Record<string, unknown>}
        />,
      )
    for (const [i, n] of nodes.entries()) {
      if (i === 0) add(m.created_at, n)
      else items.push(n)
    }
  }
  for (const o of mine) {
    add(
      o.at,
      <div
        className={`me-text${o.error ? " failed" : ""}`}
        key={`out-${o.cmid}`}
      >
        {o.text}
      </div>,
    )
    items.push(
      o.error ? (
        <div className="pa-state pa-out-err" key={`err-${o.cmid}`}>
          没有发出去：{o.error}
          <button
            type="button"
            className="link"
            onClick={() => resend(qc, o.cmid, session)}
          >
            重新发送
          </button>
          <button
            type="button"
            className="link"
            onClick={() => discard(o.cmid)}
          >
            删除
          </button>
        </div>
      ) : (
        <Thinking key={`think-${o.cmid}`} />
      ),
    )
  }

  let body: ReactNode
  if (sessions.isPending || (sid && msgs.isPending))
    body = <Loading skel="chat" />
  else if (sessions.isError)
    body = (
      <ErrorBlank
        error={sessions.error}
        retry={() => void sessions.refetch()}
      />
    )
  else if (msgs.isError)
    body = <ErrorBlank error={msgs.error} retry={() => void msgs.refetch()} />
  else if (!items.length)
    body = incomplete ? (
      <AiCardStarter
        agentName={name}
        session={sid ? session : null}
        disabled={working}
      />
    ) : (
      <Blank title="想做什么、缺什么人">
        告诉 {name}，有合适的人会在这里出现。
        <span className="pa-ai-line">
          回复由 AI 生成，可能有误，请注意核实。
        </span>
      </Blank>
    )
  else
    body = (
      <>
        {msgs.hasNextPage ? (
          <button
            type="button"
            className="link pa-earlier"
            disabled={msgs.isFetchingNextPage}
            onClick={() => {
              const sc = scroll.current
              if (sc) pin.current.keep = sc.scrollHeight - sc.scrollTop
              void msgs.fetchNextPage().finally(() =>
                setTimeout(() => {
                  pin.current.keep = -1
                }, 1000),
              )
            }}
          >
            {msgs.isFetchingNextPage ? "正在加载…" : "查看更早的消息"}
          </button>
        ) : (
          <p className="pa-ai-note">
            {name} 的回复由 AI 生成，可能有误，请注意核实
          </p>
        )}
        {items}
      </>
    )

  const left = quota.data?.remaining
  return (
    <>
      {head}
      <div className="scroll" ref={scroll}>
        <div className="feed">{body}</div>
      </div>
      <div className="dock root">
        <div className="chips" id="chips">
          <ProfileNudge session={sid ? session : null} />
          {left != null && left <= 5 ? (
            <span className="chip glass pa-quota">
              {left > 0 ? `今日检索剩余 ${left} 次` : "今天的检索次数已用完"}
            </span>
          ) : null}
        </div>
        <Composer
          placeholder={`想做什么、缺什么人，告诉 ${name}`}
          label={`告诉 ${name} 你的需求`}
          draftKey="tiros:agent"
          disabled={working}
          onSend={(text) => {
            void send(qc, { session: sid ? session : null, text })
          }}
        />
      </div>
    </>
  )
}
