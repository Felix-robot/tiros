import { expect, test } from "bun:test"
import { inviteShareUrl, inviteTokenFromInput } from "../src/components/mobile/inviteLink"

const token = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_-AB"

test("generated group invite survives paste and QR scanning", () => {
  const url = inviteShareUrl("https://demo.example", token)
  expect(url).toBe(`https://demo.example/?invite=${token}`)
  expect(inviteTokenFromInput(url)).toBe(token)
  expect(inviteTokenFromInput(`?invite=${token}`)).toBe(token)
  expect(inviteTokenFromInput(token)).toBe(token)
  expect(inviteTokenFromInput(`https://demo.example/community-invites/${token}`)).toBe(token)
  expect(inviteTokenFromInput("https://demo.example/?invite=../../admin")).toBeNull()
  expect(inviteTokenFromInput("https://demo.example/posts?invite=" + token)).toBeNull()
})
