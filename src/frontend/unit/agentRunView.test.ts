import { expect, test } from "bun:test"
import { needsRunStatus } from "../src/components/mobile/agentRunView"

test("retryable model outage remains actionable until a real reply arrives", () => {
  const failure = {
    run_id: "run-1", role: "assistant", content: "模型服务暂时不可用，已经完成的草稿会保留，请稍后重试。",
    content_json: { failure_code: "MODEL_UNAVAILABLE" },
  }
  expect(needsRunStatus("run-1", [failure])).toBe(true)
  expect(needsRunStatus("run-1", [{ ...failure, content_json: {} }])).toBe(true)
  expect(needsRunStatus("run-1", [failure, {
    run_id: "run-1", role: "assistant", content: "草稿已保留", content_json: {},
  }])).toBe(false)
  expect(needsRunStatus("run-2", [failure])).toBe(true)
})
