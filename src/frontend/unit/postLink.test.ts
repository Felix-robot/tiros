import { expect, test } from "bun:test"
import { postIdFromSearch, postShareUrl } from "../src/components/mobile/postLink"

const id = "aabbccdd-1122-3344-5566-77889900aabb"

test("post share link survives a login redirect without accepting arbitrary paths", () => {
  const url = postShareUrl("https://demo.example", id)
  expect(url).toBe(`https://demo.example/?post=${id}`)
  expect(postIdFromSearch(new URL(url).search)).toBe(id)
  expect(postIdFromSearch("?post=../../admin")).toBeNull()
  expect(postIdFromSearch("?post=not-a-post")).toBeNull()
  expect(() => postShareUrl("https://demo.example", "../../admin")).toThrow()
})
