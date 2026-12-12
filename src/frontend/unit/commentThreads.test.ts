import { expect, test } from "bun:test"
import { orderCommentThreads } from "../src/components/mobile/commentThreads"

test("places loaded replies under their parent while preserving each thread's order", () => {
  const comments = [
    { id: "a", parent_id: null },
    { id: "b", parent_id: null },
    { id: "c", parent_id: "a" },
    { id: "d", parent_id: "b" },
    { id: "e", parent_id: "a" },
  ]
  expect(orderCommentThreads(comments).map((item) => item.id)).toEqual(["a", "c", "e", "b", "d"])
  expect(comments.map((item) => item.id)).toEqual(["a", "b", "c", "d", "e"])
})

test("keeps a visible reply when its parent is unavailable", () => {
  expect(orderCommentThreads([{ id: "reply", parent_id: "hidden" }])).toEqual([
    { id: "reply", parent_id: "hidden" },
  ])
})
