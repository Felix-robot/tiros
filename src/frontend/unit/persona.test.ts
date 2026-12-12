import { expect, test } from "bun:test"
import { boardSummary, cardsEmpty, toggleFeatured, toggleTag } from "../src/components/mobile/personaCards"
import { problemDetail } from "../src/components/mobile/problem"

test("three boards summarize only what was filled", () => {
  expect(cardsEmpty({})).toBe(true)
  const cards = {
    doing: { status: "已有项目" as const, project: "校园互助平台", progress: "验证中" as const },
    help_wanted: { options: ["找合伙人" as const, "找用户" as const] },
    can_offer: { projects: [{ text: "校赛一等奖项目" }], works: [{ text: "作品集", url: "https://a.example" }] },
  }
  expect(cardsEmpty(cards)).toBe(false)
  expect(boardSummary(cards, "doing")).toBe("已有项目 · 校园互助平台 · 验证中")
  expect(boardSummary(cards, "help")).toBe("找合伙人、找用户")
  expect(boardSummary(cards, "offer")).toBe("参与过的项目 1 · 作品链接 1")
})

test("tags stay within limits and featured tags follow removals", () => {
  expect(toggleTag(["产品"], ["产品"], "产品")).toEqual({ tags: [], featured: [] })
  expect(toggleTag(["产品"], [], "设计")).toEqual({ tags: ["产品", "设计"], featured: [] })
  expect(toggleTag(Array.from({ length: 10 }, (_, i) => `t${i}`), [], "new")).toBeNull()
  expect(toggleFeatured(["a", "b", "c"], "d")).toBeNull()
  expect(toggleFeatured(["a", "b"], "a")).toEqual(["b"])
})

test("server problem text is shown only when it is ready-to-show Chinese", () => {
  expect(problemDetail({ response: { data: { code: "INVITE_UNAVAILABLE", detail: "邀请码不可用" } } }, "x")).toBe("邀请码不可用")
  expect(problemDetail({ detail: "该群聊人数已满" }, "x")).toBe("该群聊人数已满")
  expect(problemDetail({ response: { data: { detail: "One or more fields are invalid" } } }, "请检查")).toBe("请检查")
  expect(problemDetail(null, "失败")).toBe("失败")
})
