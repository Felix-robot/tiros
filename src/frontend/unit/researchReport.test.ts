import { expect, test } from "bun:test"
import { citeParts, reportBlocks, researchProgressFrom, retryPrompt, sourceDate } from "../src/components/mobile/researchReport"

test("report citations link to numbered sources", () => {
  expect(citeParts("补贴最高 **10 万元**[1]，需在校[2][3]。")).toEqual([
    "补贴最高 10 万元", { cite: 1 }, "，需在校", { cite: 2 }, { cite: 3 }, "。",
  ])
  expect(reportBlocks("## 结论\n\n- 第一条[1]\n1. 第二条\n普通段落")).toEqual([
    { kind: "heading", parts: ["结论"] },
    { kind: "item", parts: ["第一条", { cite: 1 }] },
    { kind: "item", parts: ["第二条"] },
    { kind: "text", parts: ["普通段落"] },
  ])
  expect(sourceDate({ published_at: "2026-03-01T08:00:00", fetched_at: "2026-12-10T01:00:00Z" })).toBe("发布于 2026-03-01")
  expect(sourceDate({ published_at: null, fetched_at: "2026-12-10T01:00:00Z" })).toBe("抓取于 2026-12-10")
})

test("research progress follows the latest SSE stage", () => {
  const stream = [
    'id: 2\nevent: agent.run.started\ndata: {"status":"RUNNING"}',
    'id: 3\nevent: agent.research.progress\ndata: {"stage":"UNDERSTANDING","text":"理解需求…"}',
    'id: 4\nevent: agent.research.progress\ndata: {"stage":"SEARCHING","text":"检索公开资料…"}',
  ].join("\n\n")
  expect(researchProgressFrom(stream)).toEqual({ stage: "SEARCHING", text: "检索公开资料…" })
  expect(researchProgressFrom('id: 1\nevent: agent.run.started\ndata: {}')).toBeNull()
})

test("retrying a failed search still asks for a search", () => {
  expect(retryPrompt("帮我查一下大学生创业补贴政策")).toBe("帮我查一下大学生创业补贴政策")
  expect(retryPrompt("大学生创业补贴政策")).toBe("帮我查一下：大学生创业补贴政策")
})
