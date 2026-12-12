import { expect, test } from "bun:test"
import { inviteCodeFromInput, inviteCodeFromSearch, inviteDaysLeft, inviteTokenFromInput } from "../src/components/mobile/inviteLink"

test("six-character invite code survives typing, scanning and login", () => {
  expect(inviteCodeFromInput("A7K9P2")).toBe("A7K9P2")
  expect(inviteCodeFromInput(" a7k-9p2 ")).toBe("A7K9P2")
  expect(inviteCodeFromInput("https://demo.example/join/A7K9P2")).toBe("A7K9P2")
  expect(inviteCodeFromInput("https://demo.example/join/a7k9p2/")).toBe("A7K9P2")
  expect(inviteCodeFromInput("https://demo.example/?join=A7K9P2")).toBe("A7K9P2")
  expect(inviteCodeFromInput("A7K0P2")).toBeNull()
  expect(inviteCodeFromInput("A7K9P")).toBeNull()
  expect(inviteCodeFromInput("https://demo.example/admin/join/A7K9P2")).toBeNull()
  expect(inviteCodeFromSearch("?join=b4d8f3")).toBe("B4D8F3")
  expect(inviteCodeFromSearch("?join=../../x")).toBeNull()
  const token = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_-AB"
  expect(inviteCodeFromInput(token)).toBeNull()
  expect(inviteTokenFromInput("A7K9P2")).toBeNull()
})

test("invite expiry counts remaining whole days", () => {
  const now = Date.parse("2026-12-10T00:00:00Z")
  expect(inviteDaysLeft("2026-12-17T00:00:00", now)).toBe(7)
  expect(inviteDaysLeft("2026-12-10T12:00:00+00:00", now)).toBe(1)
  expect(inviteDaysLeft("2026-12-01T00:00:00Z", now)).toBe(0)
})
