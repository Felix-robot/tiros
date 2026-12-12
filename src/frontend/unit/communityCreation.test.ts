import { expect, test } from "bun:test"
import { spaceIntent, spaceNameFromPrompt } from "../src/components/mobile/conversation"

test("a creation request opens a real community form with a suggested name", () => {
  expect(spaceIntent.test("帮我创建一个关于羽毛球的空间")).toBe(true)
  expect(spaceNameFromPrompt("帮我创建一个关于羽毛球的空间")).toBe("羽毛球")
  expect(spaceNameFromPrompt("创建「AI Builders」空间")).toBe("AI Builders")
  expect(spaceNameFromPrompt("创建空间")).toBe("")
  expect(spaceIntent.test("你好")).toBe(false)
  expect(spaceIntent.test("我想找羽毛球搭子")).toBe(false)
})
