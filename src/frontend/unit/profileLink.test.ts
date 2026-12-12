import { expect, test } from "bun:test"
import { profileHandleFromSearch, profileShareUrl } from "../src/components/mobile/profileLink"

test("public profile link survives login and rejects invalid handles", () => {
  const url = profileShareUrl("https://demo.example", "alice_dev")
  expect(url).toBe("https://demo.example/?profile=alice_dev")
  expect(profileHandleFromSearch(new URL(url).search)).toBe("alice_dev")
  expect(profileHandleFromSearch("?profile=Alice_Dev")).toBe("alice_dev")
  expect(profileHandleFromSearch("?profile=../../admin")).toBeNull()
  expect(() => profileShareUrl("https://demo.example", "../../admin")).toThrow()
})
