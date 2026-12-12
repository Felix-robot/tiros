import { expect, test } from "bun:test"
import { accentKey, readAccent } from "../src/components/mobile/appearance"

test("accent preference is account scoped and rejects unknown stored colors", () => {
  const saved = new Map<string, string>([[accentKey("alice"), "sage"], [accentKey("bob"), "unsafe"]])
  const storage = { getItem: (key: string) => saved.get(key) ?? null }
  expect(readAccent("alice", storage)).toBe("sage")
  expect(readAccent("bob", storage)).toBe("steel")
  expect(readAccent("other", storage)).toBe("steel")
})
