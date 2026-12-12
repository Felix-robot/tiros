import { expect, test } from "bun:test"
import { formatMemoryMarkdown, parseMemoryMarkdown } from "../src/components/mobile/memoryMarkdown"

test("imports distinct bullet memories without executing headings", () => {
  expect(parseMemoryMarkdown("# 记忆\n- 周三下午有课\n* 喜欢羽毛球\n- 周三下午有课"))
    .toEqual(["周三下午有课", "喜欢羽毛球"])
})

test("rejects empty, oversized and excessive imports", () => {
  expect(() => parseMemoryMarkdown("# 只有标题")).toThrow()
  expect(() => parseMemoryMarkdown(`- ${"a".repeat(501)}`)).toThrow()
  expect(() => parseMemoryMarkdown(Array.from({ length: 51 }, (_, index) => `- 第${index}条`).join("\n"))).toThrow()
})

test("exports only supplied confirmed memory values", () => {
  expect(formatMemoryMarkdown([{ text: "周三\n下午有课" }, { summary: "喜欢羽毛球" }]))
    .toBe("# 已确认的记忆\n\n- 周三 下午有课\n- 喜欢羽毛球")
})
