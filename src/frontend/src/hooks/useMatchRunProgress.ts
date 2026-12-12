import { useEffect, useState } from "react"

type MatchRunProgress = {
  status: string
  lastEventId: number
  candidateCount: number | null
  transport: "sse" | "polling"
  error: string | null
}

const terminalStatuses = new Set(["COMPLETED", "FAILED"])

/**
 * Resumable Match Run progress. The database event sequence is authoritative:
 * reconnects send Last-Event-ID, while repeated failures fall back to REST
 * reconciliation/polling. Refresh persistence is scoped to the current run.
 */
export function useMatchRunProgress(runId: string | null): MatchRunProgress {
  const [progress, setProgress] = useState<MatchRunProgress>({
    status: "QUEUED",
    lastEventId: 0,
    candidateCount: null,
    transport: "sse",
    error: null,
  })

  useEffect(() => {
    if (!runId) return
    const controller = new AbortController()
    const storageKey = `match-run:${runId}:last-event-id`
    let cursor = Number(sessionStorage.getItem(storageKey) ?? 0)
    let failures = 0

    const headers = (): HeadersInit => {
      const token = localStorage.getItem("access_token")
      return {
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(cursor ? { "Last-Event-ID": String(cursor) } : {}),
      }
    }

    const reconcile = async () => {
      const response = await fetch(`/api/v1/match-runs/${runId}`, {
        headers: headers(),
        signal: controller.signal,
      })
      if (!response.ok)
        throw new Error(`REST reconciliation failed: ${response.status}`)
      const run = await response.json()
      setProgress((current) => ({
        ...current,
        status: run.status,
        candidateCount: run.candidate_count,
        transport: "polling",
        error: null,
      }))
      return terminalStatuses.has(run.status)
    }

    const poll = async () => {
      while (!controller.signal.aborted) {
        if (await reconcile()) return
        await new Promise((resolve) => window.setTimeout(resolve, 1500))
      }
    }

    const stream = async () => {
      while (!controller.signal.aborted && failures < 3) {
        try {
          const response = await fetch(`/api/v1/match-runs/${runId}/events`, {
            headers: headers(),
            signal: controller.signal,
          })
          if (!response.ok || !response.body) {
            throw new Error(`SSE failed: ${response.status}`)
          }
          const reader = response.body.getReader()
          const decoder = new TextDecoder()
          let buffer = ""
          while (!controller.signal.aborted) {
            const { done, value } = await reader.read()
            if (done) break
            buffer += decoder.decode(value, { stream: true })
            const frames = buffer.split("\n\n")
            buffer = frames.pop() ?? ""
            for (const frame of frames) {
              const id = Number(frame.match(/^id: (\d+)$/m)?.[1] ?? 0)
              const data = frame.match(/^data: (.+)$/m)?.[1]
              if (!id || !data) continue
              cursor = id
              sessionStorage.setItem(storageKey, String(id))
              const payload = JSON.parse(data)
              setProgress((current) => ({
                ...current,
                status: payload.status ?? current.status,
                candidateCount:
                  payload.candidate_count ?? current.candidateCount,
                lastEventId: id,
                transport: "sse",
                error: null,
              }))
            }
          }
          if (await reconcile()) return
        } catch (error) {
          if (controller.signal.aborted) return
          failures += 1
          setProgress((current) => ({
            ...current,
            error:
              error instanceof Error ? error.message : "SSE reconnect failed",
          }))
          await new Promise((resolve) =>
            window.setTimeout(resolve, failures * 500),
          )
        }
      }
      await poll()
    }

    void stream()
    return () => controller.abort()
  }, [runId])

  return progress
}
