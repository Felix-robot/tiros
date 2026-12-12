import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useEffect } from "react"
import { AgentService } from "@/client"
import { ResearchProgressCard, useResearchProgress } from "./ResearchCard"

export const settled = new Set([
  "COMPLETED",
  "CANCELLED",
  "FAILED_FINAL",
  "FAILED_RETRYABLE",
  "AWAITING_APPROVAL",
])

export function PendingRun({
  runId,
  sessionId,
  owner,
}: {
  runId: string
  sessionId: string
  owner: string
}) {
  const cache = useQueryClient()
  const run = useQuery({
    queryKey: ["tiro-tasks", owner, runId],
    queryFn: async () =>
      (await AgentService.getAgentRun({ path: { run_id: runId } })).data,
    refetchInterval: (q) =>
      q.state.data && !settled.has(q.state.data.status) ? 900 : false,
  })
  const status = run.data?.status
  const research = useResearchProgress(
    status && !settled.has(status) ? runId : null,
  )
  const refresh = () =>
    cache.invalidateQueries({ queryKey: ["tiro-messages", owner, sessionId] })
  useEffect(() => {
    if (status === "COMPLETED")
      void cache.invalidateQueries({
        queryKey: ["tiro-messages", owner, sessionId],
      })
  }, [status, cache, owner, sessionId])
  const approval = useQuery({
    queryKey: ["tiro-approval", owner, runId],
    enabled: status === "AWAITING_APPROVAL",
    queryFn: async () => {
      const response = await AgentService.streamAgentRunEvents({
        path: { run_id: runId },
        responseType: "text",
        timeout: 12000,
      })
      const blocks = String(response.data)
        .split(/\r?\n\r?\n/)
        .reverse()
      const event = blocks.find((b) =>
        b.includes("event: agent.approval.required"),
      )
      const payload = event
        ?.split(/\r?\n/)
        .find((line) => line.startsWith("data: "))
        ?.slice(6)
      if (!payload) throw Error("缺少审批回执")
      return (
        await AgentService.getApproval({
          path: { approval_id: JSON.parse(payload).approval_id },
        })
      ).data
    },
  })
  const decision = useMutation({
    mutationFn: async (accept: boolean) => {
      const a = approval.data
      if (!a) throw Error("无法读取待确认操作")
      const args = { path: { approval_id: a.id }, body: { version: a.version } }
      return accept
        ? AgentService.approveToolCall(args)
        : AgentService.rejectToolCall(args)
    },
    onSettled: async () => {
      await Promise.all([run.refetch(), refresh(), approval.refetch()])
    },
  })
  const retry = useMutation({
    mutationFn: () => AgentService.retryAgentRun({ path: { run_id: runId } }),
    onSuccess: async () => {
      await Promise.all([run.refetch(), refresh()])
    },
  })
  if (run.isError || (status === "AWAITING_APPROVAL" && approval.isError))
    return (
      <button
        className="plain"
        onClick={() => {
          void run.refetch()
          if (status === "AWAITING_APPROVAL") void approval.refetch()
        }}
      >
        状态读取失败，重试
      </button>
    )
  if (status === "COMPLETED") return null
  if (status === "FAILED_RETRYABLE")
    return (
      <div className="speaker" role="status">
        模型服务暂时不可用，已完成的草稿仍保留。{" "}
        <button disabled={retry.isPending} onClick={() => retry.mutate()}>
          {retry.isPending ? "正在重试…" : "继续重试"}
        </button>
        {retry.isError && <small>重试未启动，请刷新状态后再试。</small>}
      </div>
    )
  if (research && status !== "AWAITING_APPROVAL" && status !== "CANCELLED" && !status?.startsWith("FAILED"))
    return <ResearchProgressCard progress={research} />
  if (status !== "AWAITING_APPROVAL")
    return (
      <p className="speaker">
        {status === "CANCELLED"
          ? "任务已取消"
          : status?.startsWith("FAILED")
            ? "任务执行失败"
            : "Tiros 正在处理…"}
      </p>
    )
  const a = approval.data
  if (!a) return <p className="speaker">正在读取待确认操作…</p>
  const effects = a.display_summary.effects
  const findPeople = a.display_summary.match_after_publish === true
  const expiry = /Z$|[+-]\d\d:\d\d$/.test(a.expires_at)
    ? a.expires_at
    : a.expires_at + "Z"
  const expired = Date.parse(expiry) <= Date.now()
  const preview = a.display_summary.preview
  return (
    <div className="approval-bubble">
      <strong>{String(a.display_summary.summary ?? a.action_type)}</strong>
      {Array.isArray(effects) && <p>{effects.map(String).join("，")}</p>}
      {typeof preview === "object" && preview !== null && (
        <dl className="approval-preview">
          {Object.entries(preview).map(([key, value]) => (
            <div key={key}>
              <dt>{previewLabel[key] ?? key}</dt>
              <dd>{formatPreview(value)}</dd>
            </div>
          ))}
        </dl>
      )}
      {a.status === "PENDING" && !expired ? (
        <div>
          <button
            disabled={decision.isPending}
            onClick={() => decision.mutate(false)}
          >
            {findPeople ? "取消发布" : "取消操作"}
          </button>
          <button
            disabled={decision.isPending}
            onClick={() => decision.mutate(true)}
          >
            {findPeople || a.action_type === "publish_request"
              ? "确认发布"
              : "确认执行"}
          </button>
        </div>
      ) : (
        <small>{expired ? "确认已过期" : "已处理"}</small>
      )}
      {decision.isError && <small>操作未完成，请检查当前状态。</small>}
    </div>
  )
}

const previewLabel: Record<string, string> = {
  goal: "目标",
  raw_text: "描述",
  required_tags: "必要标签",
  optional_tags: "可选标签",
  visibility_scope: "可见范围",
}

function formatPreview(value: unknown) {
  if (Array.isArray(value)) return value.map(String).join("、") || "无"
  if (value && typeof value === "object") return JSON.stringify(value)
  return String(value ?? "未设置")
}
