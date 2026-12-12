import { expect, test } from "bun:test"
import { loadPocket } from "../src/components/mobile/model"

test("old local task no longer hijacks new Agent messages while history is preserved", () => {
  const previousStorage = globalThis.localStorage
  const oldTurn = { id: "old", time: 1, role: "assistant", content: "旧版演示回复" }
  Object.defineProperty(globalThis, "localStorage", { configurable: true, value: {
    getItem: () => JSON.stringify({
      people: [{ id: "peer", name: "旧联系人", color: 0, notes: [] }],
      spaces: [],
      dock: ["pa"],
      turns: [oldTurn],
      pending: { kind: "remove", value: "peer" },
    }),
  } })
  try {
    const pocket = loadPocket("owner")
    expect(pocket.pending).toBeNull()
    expect(pocket.turns).toEqual([oldTurn])
    expect(pocket.people[0]?.name).toBe("旧联系人")
  } finally {
    Object.defineProperty(globalThis, "localStorage", { configurable: true, value: previousStorage })
  }
})
