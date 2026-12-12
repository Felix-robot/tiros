/* Agent runs, kept outside the screens so a run goes on while the user is elsewhere in the app: sending a message
   (the conversation is made on its first one), following a run's events (status, research stages, approvals),
   approve / reject, retry and stop. While a run works the agent shows as working (beginAgentTask). */
import type { QueryClient } from "@tanstack/react-query"
import { useSyncExternalStore } from "react"
import { AgentService, type AgentSessionPublic } from "@/client"
import { readEvents } from "../../api/base"
import { beginAgentTask } from "../../core/bot"
import { toast } from "../../core/layers"
import { clientId } from "../../core/util"
import { agentErrorText, ak, chooseSession } from "./data"

/** a run that is no longer moving on its own */
export const SETTLED = new Set([
  "COMPLETED",
  "CANCELLED",
  "FAILED_FINAL",
  "FAILED_RETRYABLE",
  "AWAITING_APPROVAL",
])

export interface Approval {
  id: string
  version: number
  action: string
  summary: Record<string, unknown>
  expiresAt: string | null
}

export interface RunState {
  id: string
  sessionId: string
  status: string
  /** research stage while a web search runs: UNDERSTANDING, SEARCHING, ORGANIZING */
  stage: string | null
  research: boolean
  approval: Approval | null
  /** what the approval was for, kept while the approved action runs */
  approved: string | null
  /** an approve / reject / retry request is under way */
  busy: boolean
  /** the event stream is open */
  live: boolean
  error: string | null
}

/** a message on its way: shown at once, replaced by the stored copy once the run is accepted */
export interface Outgoing {
  cmid: string
  sessionId: string | null
  text: string
  at: number
  error: string | null
}

interface Snap {
  runs: Record<string, RunState>
  out: Outgoing[]
}
let snap: Snap = { runs: {}, out: [] }
const subs = new Set<() => void>()
const set = (next: Snap) => {
  snap = next
  for (const f of subs) f()
}
const blank = (
  id: string,
  sessionId: string,
  status = "RECEIVED",
): RunState => ({
  id,
  sessionId,
  status,
  stage: null,
  research: false,
  approval: null,
  approved: null,
  busy: false,
  live: false,
  error: null,
})
function patch(id: string, sessionId: string, p: Partial<RunState>) {
  const cur = snap.runs[id] ?? blank(id, sessionId)
  set({ ...snap, runs: { ...snap.runs, [id]: { ...cur, ...p } } })
}
const putOut = (o: Outgoing) =>
  set({ ...snap, out: [...snap.out.filter((x) => x.cmid !== o.cmid), o] })
export const discard = (cmid: string) =>
  set({ ...snap, out: snap.out.filter((x) => x.cmid !== cmid) })

export function useRuns(): Snap {
  return useSyncExternalStore(
    (f) => {
      subs.add(f)
      return () => {
        subs.delete(f)
      }
    },
    () => snap,
  )
}

function refresh(qc: QueryClient, sid: string) {
  return Promise.all(
    [
      ak.messages(sid),
      ak.sessions,
      ak.proposals,
      ak.quota,
      ak.requests,
      ak.memories,
    ].map((queryKey) => qc.invalidateQueries({ queryKey })),
  ).catch(() => undefined)
}

/* ---------------- following a run ---------------- */
const following = new Set<string>()

export async function follow(
  qc: QueryClient,
  run: { id: string; session_id: string; status: string },
  task?: () => void,
) {
  if (following.has(run.id)) {
    task?.()
    return
  }
  following.add(run.id)
  const sid = run.session_id
  patch(run.id, sid, { status: run.status, live: true })
  const end = task ?? beginAgentTask()
  const ctl = new AbortController()
  try {
    await readEvents(
      `/agent/runs/${run.id}/events`,
      (ev) => {
        const d = (
          ev.data && typeof ev.data === "object" ? ev.data : {}
        ) as Record<string, unknown>
        switch (ev.event) {
          case "agent.run.status":
            if (typeof d.status === "string")
              patch(run.id, sid, { status: d.status })
            break
          case "agent.tool.requested":
            if (d.tool === "web_research")
              patch(run.id, sid, {
                research: true,
                stage: snap.runs[run.id]?.stage ?? "UNDERSTANDING",
              })
            break
          case "agent.research.progress":
            patch(run.id, sid, {
              research: true,
              stage: typeof d.stage === "string" ? d.stage : null,
            })
            break
          case "agent.approval.required":
            patch(run.id, sid, {
              status: "AWAITING_APPROVAL",
              approval: {
                id: String(d.approval_id),
                version: Number(d.version ?? 1),
                action: String(d.action_type ?? ""),
                summary: (d.display_summary &&
                typeof d.display_summary === "object"
                  ? d.display_summary
                  : {}) as Record<string, unknown>,
                expiresAt:
                  typeof d.expires_at === "string" ? d.expires_at : null,
              },
            })
            break
          case "agent.message.completed":
            void qc.invalidateQueries({ queryKey: ak.messages(sid) })
            break
          case "agent.run.retryable_failure":
            /* FAILED_RETRYABLE is not an end state for the stream; stop reading here */
            patch(run.id, sid, { status: "FAILED_RETRYABLE" })
            ctl.abort()
            break
          case "agent.run.failed":
            patch(run.id, sid, {
              status: "FAILED_FINAL",
              error: typeof d.message === "string" ? d.message : null,
            })
            ctl.abort()
            break
        }
      },
      ctl.signal,
      { attempts: 4 },
    )
    const fresh = (
      await AgentService.getAgentRun({
        path: { run_id: run.id },
        throwOnError: true,
      })
    ).data
    patch(run.id, sid, {
      status: fresh.status,
      ...(fresh.status === "AWAITING_APPROVAL" ? {} : { approval: null }),
    })
  } catch {
    /* the stored messages tell the rest */
  } finally {
    following.delete(run.id)
    await refresh(qc, sid)
    patch(run.id, sid, { live: false, approved: null })
    end()
  }
}

/* a run seen in the history without a reply: read where it stands, follow it if it is still going */
const checked = new Set<string>()
export async function check(
  qc: QueryClient,
  runId: string,
  sessionId: string,
  force = false,
) {
  if (following.has(runId) || (!force && checked.has(runId))) return
  checked.add(runId)
  try {
    const run = (
      await AgentService.getAgentRun({
        path: { run_id: runId },
        throwOnError: true,
      })
    ).data
    patch(runId, sessionId, { status: run.status })
    /* an approval is read back from the run's events (they replay from the start, then the stream ends) */
    if (run.status === "AWAITING_APPROVAL") void follow(qc, run, () => {})
    else if (!SETTLED.has(run.status)) void follow(qc, run)
  } catch {
    checked.delete(runId)
  }
}

/* ---------------- sending ---------------- */
export async function send(
  qc: QueryClient,
  o: { session: AgentSessionPublic | null; text: string; cmid?: string },
) {
  const cmid = o.cmid ?? clientId()
  let sid = o.session?.id ?? null
  putOut({ cmid, sessionId: sid, text: o.text, at: Date.now(), error: null })
  const end = beginAgentTask()
  try {
    if (!sid) {
      const s = (
        await AgentService.createAgentSession({
          body: { title: o.text.slice(0, 18) },
          throwOnError: true,
        })
      ).data
      qc.setQueryData<AgentSessionPublic[]>(ak.sessions, (old) => [
        s,
        ...(old ?? []).filter((x) => x.id !== s.id),
      ])
      sid = s.id
      chooseSession(s.id)
      putOut({
        cmid,
        sessionId: sid,
        text: o.text,
        at: Date.now(),
        error: null,
      })
    } else if (o.session && !o.session.title?.trim()) {
      /* a conversation without a title takes its first words (as V9 does) */
      const s = o.session
      void AgentService.renameAgentSession({
        path: { session_id: s.id },
        body: { title: o.text.slice(0, 18) },
        headers: { "If-Match": `"${s.version}"` },
      }).then(
        () => qc.invalidateQueries({ queryKey: ak.sessions }),
        () => undefined,
      )
    }
    const run = (
      await AgentService.createAgentRun({
        path: { session_id: sid },
        headers: { "Idempotency-Key": cmid },
        body: {
          message: { client_message_id: cmid, content: o.text },
          client_context: { match_after_publish: true },
        },
        throwOnError: true,
      })
    ).data
    patch(run.id, sid, { status: run.status, live: true })
    await qc.invalidateQueries({ queryKey: ak.messages(sid) })
    discard(cmid)
    void follow(qc, run, end)
  } catch (e) {
    end()
    const msg = agentErrorText(e)
    putOut({ cmid, sessionId: sid, text: o.text, at: Date.now(), error: msg })
    toast(msg)
  }
}

/** the same message again, with the same id, so the server never makes it twice */
export function resend(
  qc: QueryClient,
  cmid: string,
  session: AgentSessionPublic | null,
) {
  const o = snap.out.find((x) => x.cmid === cmid)
  if (o) void send(qc, { session, text: o.text, cmid })
}

/* ---------------- decisions, retry, stop ---------------- */
export async function decide(qc: QueryClient, runId: string, ok: boolean) {
  const st = snap.runs[runId]
  const ap = st?.approval
  if (!st || !ap || st.busy) return
  patch(runId, st.sessionId, { busy: true })
  const end = beginAgentTask()
  try {
    const opts = {
      path: { approval_id: ap.id },
      body: { version: ap.version },
      throwOnError: true as const,
    }
    patch(runId, st.sessionId, { approved: ok ? ap.action : null })
    const run = ok
      ? (await AgentService.approveToolCall(opts)).data
      : (await AgentService.rejectToolCall(opts)).data
    patch(runId, st.sessionId, {
      busy: false,
      approval: null,
      status: run.status,
    })
    if (run.status === "AWAITING_APPROVAL" || !SETTLED.has(run.status)) {
      void follow(qc, run, end)
      return
    }
    await refresh(qc, st.sessionId)
    patch(runId, st.sessionId, { approved: null })
    end()
  } catch (e) {
    end()
    patch(runId, st.sessionId, { busy: false, approved: null })
    toast(agentErrorText(e))
    void check(qc, runId, st.sessionId, true)
  }
}

export async function retry(qc: QueryClient, runId: string, sessionId: string) {
  if (snap.runs[runId]?.busy) return
  patch(runId, sessionId, { busy: true })
  const end = beginAgentTask()
  try {
    const run = (
      await AgentService.retryAgentRun({
        path: { run_id: runId },
        throwOnError: true,
      })
    ).data
    patch(runId, sessionId, {
      busy: false,
      status: run.status,
      error: null,
      stage: null,
    })
    void follow(qc, run, end)
  } catch (e) {
    end()
    patch(runId, sessionId, { busy: false })
    toast(agentErrorText(e))
    void check(qc, runId, sessionId, true)
  }
}

export async function stop(qc: QueryClient, runId: string, sessionId: string) {
  try {
    const run = (
      await AgentService.cancelAgentRun({
        path: { run_id: runId },
        throwOnError: true,
      })
    ).data
    patch(runId, sessionId, { status: run.status, approval: null })
    await refresh(qc, sessionId)
  } catch (e) {
    toast(agentErrorText(e))
  }
}
