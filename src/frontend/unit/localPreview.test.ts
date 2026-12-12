import { expect, test } from "bun:test"
import { clearLocalPreview, localPreviewBytes, localPreviewKeys } from "../src/components/mobile/model"

test("local preview cleanup targets only legacy pocket keys", () => {
  const values = new Map([
    ["tiro.mobile.1.first", "旧联系人"],
    ["tiro.mobile.1.second", "旧空间"],
    ["access_token", "must-stay"],
    ["theme", "dark"],
  ])
  const keys = [...values.keys()]
  const storage = {
    length: keys.length,
    key: (index: number) => keys[index] ?? null,
    getItem: (key: string) => values.get(key) ?? null,
  }
  expect(localPreviewKeys(storage)).toEqual(keys.slice(0, 2))
  expect(localPreviewBytes(storage)).toBe(new Blob(["旧联系人", "旧空间"]).size)
})

test("clearing local preview removes old data while preserving login and theme", async () => {
  const values = new Map([
    ["tiro.mobile.1.first", "旧联系人"],
    ["access_token", "keep-token"],
    ["theme", "dark"],
  ])
  let deletedDatabase = ""
  const previousStorage = globalThis.localStorage
  const previousIndexedDB = globalThis.indexedDB
  Object.defineProperty(globalThis, "localStorage", { configurable: true, value: {
    get length() { return values.size },
    key: (index: number) => [...values.keys()][index] ?? null,
    removeItem: (key: string) => values.delete(key),
  } })
  Object.defineProperty(globalThis, "indexedDB", { configurable: true, value: {
    deleteDatabase: (name: string) => {
      deletedDatabase = name
      const request = { onsuccess: null as null | (() => void), onerror: null, onblocked: null }
      queueMicrotask(() => request.onsuccess?.())
      return request
    },
  } })
  try {
    await clearLocalPreview()
    expect(deletedDatabase).toBe("tiro-local-media")
    expect([...values.keys()]).toEqual(["access_token", "theme"])
  } finally {
    Object.defineProperty(globalThis, "localStorage", { configurable: true, value: previousStorage })
    Object.defineProperty(globalThis, "indexedDB", { configurable: true, value: previousIndexedDB })
  }
})
