export type Note = {
  id: string
  body: string
  time: number
  senderId?: string
  mine: boolean
  media?: "image" | "file" | "voice"
  blob?: string
}
export type Person = {
  id: string
  name: string
  color: number
  group?: string[]
  notes: Note[]
  paNotes?: Note[]
  wall?: number
}
export type Space = {
  id: string
  name: string
  description?: string
  sections?: string[]
}
export type Task = {
  kind: "space" | "add" | "group" | "members" | "clear" | "remove"
  value?: string
}
export type ChatTurn = {
  id: string
  time: number
  role: "user" | "assistant"
  content: string
  link?: { name: string; id: string }
}
export type Pocket = {
  nickname?: string
  avatar?: string
  people: Person[]
  dock: string[]
  turns: ChatTurn[]
  pending: Task | null
  spaces: Space[]
  persona: string
  tone: number
  motion: boolean
}

// Browsers on a local HTTP preview allow getRandomValues but may omit randomUUID.
export function newMobileId(): string {
  if (crypto.randomUUID) return crypto.randomUUID()
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 15) | 64
  bytes[8] = (bytes[8] & 63) | 128
  const hex = Array.from(bytes, (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("")
  return [
    hex.slice(0, 8),
    hex.slice(8, 12),
    hex.slice(12, 16),
    hex.slice(16, 20),
    hex.slice(20),
  ].join("-")
}

export function initialPocket(): Pocket {
  return {
    people: [],
    spaces: [],
    dock: ["pa", "discover", "market", "social"],
    turns: [],
    pending: null,
    persona: "",
    tone: 0,
    motion: true,
  }
}

export function loadPocket(owner: string): Pocket {
  try {
    const saved = JSON.parse(
      localStorage.getItem("tiro.mobile.1." + owner) || "null",
    )
    if (saved && Array.isArray(saved.people) && Array.isArray(saved.spaces)) {
      const restored = {
        ...initialPocket(),
        ...saved,
        pending: null,
      }
      const typed = restored as Pocket
      if (!typed.dock.includes("market"))
        typed.dock = [
          "pa",
          "market",
          ...typed.dock.filter((id: string) => id !== "pa"),
        ]
      if (!typed.dock.includes("discover"))
        typed.dock = [
          ...typed.dock.slice(0, 1),
          "discover",
          ...typed.dock.slice(1),
        ]
      return typed
    }
  } catch {
    /* Start fresh if this browser has no readable preview. */
  }
  return initialPocket()
}

const POCKET_PREFIX = "tiro.mobile.1."

export function localPreviewKeys(storage: Pick<Storage, "length" | "key">): string[] {
  return Array.from({ length: storage.length }, (_, index) => storage.key(index))
    .filter((key): key is string => key?.startsWith(POCKET_PREFIX) ?? false)
}

export function localPreviewBytes(storage: Pick<Storage, "length" | "key" | "getItem">): number {
  return localPreviewKeys(storage).reduce(
    (total, key) => total + new Blob([storage.getItem(key) ?? ""]).size, 0,
  )
}

export async function clearLocalPreview(): Promise<void> {
  await new Promise<void>((resolve, reject) => {
    const request = indexedDB.deleteDatabase("tiro-local-media")
    request.onsuccess = () => resolve()
    request.onerror = () => reject(request.error)
    request.onblocked = () => reject(Error("Close other tabs before clearing local media"))
  })
  for (const key of localPreviewKeys(localStorage)) localStorage.removeItem(key)
}

function mediaDatabase(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open("tiro-local-media", 1)
    request.onupgradeneeded = () => request.result.createObjectStore("files")
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error)
  })
}

export async function storeMedia(blob: Blob): Promise<string> {
  const db = await mediaDatabase()
  const key = newMobileId()
  try {
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction("files", "readwrite")
      tx.objectStore("files").put(blob, key)
      tx.oncomplete = () => resolve()
      tx.onabort = () => reject(tx.error)
      tx.onerror = () => reject(tx.error)
    })
    return key
  } finally {
    db.close()
  }
}

export async function readMedia(key: string): Promise<Blob | undefined> {
  const db = await mediaDatabase()
  try {
    return await new Promise<Blob | undefined>((resolve, reject) => {
      const request = db.transaction("files").objectStore("files").get(key)
      request.onsuccess = () => resolve(request.result)
      request.onerror = () => reject(request.error)
    })
  } finally {
    db.close()
  }
}
