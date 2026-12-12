import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useRef, useState } from "react"
import { AgentService, type AgentSessionPublic } from "@/client"
import { newMobileId } from "./model"

const title = "Tiros · 主对话"

export function usePersonalAgent(owner: string) {
  const cache = useQueryClient()
  const sessionKey = ["tiro-sessions", owner]
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const sessions = useQuery({
    queryKey: sessionKey,
    queryFn: async () =>
      (await AgentService.listAgentSessions({ query: { limit: 100 } })).data,
  })
  const available = sessions.data ?? []
  const currentSession = available.find((s) => s.id === selectedId)
    ?? available.find((s) => s.title === title)
    ?? available[0]
  const sessionId = currentSession?.id ?? null
  const messageKey = ["tiro-messages", owner, sessionId]
  const messages = useQuery({
    queryKey: messageKey,
    enabled: !!sessionId,
    queryFn: async () =>
      (
        await AgentService.listAgentMessages({
          path: { session_id: sessionId! },
        })
      ).data,
  })
  const [sending, setSending] = useState(false)
  const lock = useRef(false)
  const [problem, setProblem] = useState("")
  const [optimistic, setOptimistic] = useState("")
  const retry = useRef<{ text: string; id: string } | null>(null)
  async function send(text: string) {
    if (!text.trim() || lock.current) return false
    lock.current = true
    setSending(true)
    setProblem("")
    setOptimistic(text)
    let accepted = false
    try {
      let id = sessionId ?? (await sessions.refetch({ throwOnError: true })).data?.[0]?.id
      if (!id) {
        id = (await AgentService.createAgentSession({ body: { title } })).data
          .id
        setSelectedId(id)
        await cache.invalidateQueries({ queryKey: sessionKey })
      }
      if (retry.current?.text !== text)
        retry.current = { text, id: newMobileId() }
      await AgentService.createAgentRun({
        path: { session_id: id },
        body: {
          client_context: { match_after_publish: true },
          message: { content: text, client_message_id: retry.current.id },
        },
      })
      accepted = true
      retry.current = null
      await cache.invalidateQueries({ queryKey: ["tiro-messages", owner, id] })
      await cache.invalidateQueries({ queryKey: ["tiro-tasks", owner] })
      return true
    } catch {
      setProblem(
        accepted
          ? "已发送，暂时无法读取回复。可以重新加载对话。"
          : "发送失败，请检查连接后重试。",
      )
      return accepted
    } finally {
      lock.current = false
      setOptimistic("")
      setSending(false)
    }
  }
  return {
    messages: messages.data ?? [],
    sessions: available,
    sessionId,
    selectSession: (id: string) => setSelectedId(id),
    newSession: async () => {
      const created = (await AgentService.createAgentSession({ body: { title: "新对话" } })).data
      setSelectedId(created.id)
      await cache.invalidateQueries({ queryKey: sessionKey })
      return created
    },
    renameSession: async (item: AgentSessionPublic, nextTitle: string) => {
      await AgentService.renameAgentSession({
        path: { session_id: item.id },
        headers: { "If-Match": `"${item.version}"` },
        body: { title: nextTitle },
      })
      await cache.invalidateQueries({ queryKey: sessionKey })
    },
    archiveSession: async (item: AgentSessionPublic) => {
      await AgentService.archiveAgentSession({
        path: { session_id: item.id },
        headers: { "If-Match": `"${item.version}"` },
      })
      if (selectedId === item.id) setSelectedId(null)
      await cache.invalidateQueries({ queryKey: sessionKey })
    },
    send,
    sending,
    optimistic,
    problem,
    loadError: sessions.isError || messages.isError,
    reload: async () => {
      await sessions.refetch()
      if (sessionId) await messages.refetch()
    },
  }
}
