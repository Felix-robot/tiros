import type { AgentMessagePublic } from "@/client"

export function needsRunStatus(
  runId: string,
  messages: Pick<AgentMessagePublic, "run_id" | "role" | "content" | "content_json">[],
): boolean {
  return !messages.some((reply) =>
    reply.run_id === runId &&
    reply.role === "assistant" &&
    reply.content_json.failure_code !== "MODEL_UNAVAILABLE" &&
    reply.content !== "模型服务暂时不可用，已经完成的草稿会保留，请稍后重试。"
  )
}
