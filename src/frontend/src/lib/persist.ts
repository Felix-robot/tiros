/* Instant open on a slow link: the signed-in user's query cache is kept on the device (localStorage) and put
   back before the first render, so 首页 / 消息 / 发现 / 我 show what they showed last time right away while
   the fresh data loads in the background (every restored query is stale, so mounting it refetches).

   - Per user: the record carries the token's user id (JWT "sub"); another account never sees it.
   - Across releases: the copy is kept (a release used to wipe it, so the first open after every release was
     slow, 12-12). DATA_VERSION says what shape the saved data has: bump it by hand, in the same commit, when a
     change makes old cached query data wrong for the new code (a field renamed or removed, a query key reused
     for different data). New optional fields do not need a bump: every restored query is refetched on mount,
     so code must already cope with a field missing for a moment.
   - At most MAX_AGE old, at most MAX_TOTAL characters; one query over MAX_ONE is left out.
   - Only the app's own queries ("tiros" keys) that succeeded; never media (object URLs only live in the page),
     searches, or the admin pages.
   - Cleared on sign-out, session end and account deletion (clearPersisted). */
import { dehydrate, hydrate, type QueryClient } from "@tanstack/react-query"

const KEY = "tiros-qc"
/** bump by hand when cached query data changes shape (see above); never tie it to the build id */
export const DATA_VERSION = "d1"
const BUSTER = DATA_VERSION
const MAX_AGE = 24 * 3600 * 1000
const MAX_ONE = 300_000
const MAX_TOTAL = 1_500_000

interface Saved {
  uid: string
  buster: string
  at: number
  state: ReturnType<typeof dehydrate>
}

/** the signed-in user's id from the access token (no check of the signature: only used to pick the cache) */
export function tokenUser(): string | null {
  try {
    const t = localStorage.getItem("access_token")
    if (!t) return null
    const p = t.split(".")[1]
    if (!p) return null
    const json = atob(p.replace(/-/g, "+").replace(/_/g, "/"))
    return (JSON.parse(json) as { sub?: string }).sub ?? null
  } catch {
    return null
  }
}

export function clearPersisted() {
  try {
    localStorage.removeItem(KEY)
  } catch {}
}

const keep = (key: readonly unknown[]) =>
  key[0] === "tiros" && !key.includes("search") && !key.includes("report-post")

/** put last visit's data back; call before the first render */
export function restoreQueries(qc: QueryClient) {
  const uid = tokenUser()
  let raw: string | null = null
  try {
    raw = localStorage.getItem(KEY)
  } catch {}
  if (!raw) return
  try {
    const s = JSON.parse(raw) as Saved
    if (
      !uid ||
      s.uid !== uid ||
      s.buster !== BUSTER ||
      Date.now() - s.at > MAX_AGE
    ) {
      clearPersisted()
      return
    }
    hydrate(qc, s.state)
  } catch {
    clearPersisted()
  }
}

function save(qc: QueryClient) {
  const uid = tokenUser()
  if (!uid) return
  const state = dehydrate(qc, {
    shouldDehydrateQuery: (q) =>
      q.state.status === "success" &&
      q.state.data !== undefined &&
      keep(q.queryKey),
    shouldDehydrateMutation: () => false,
  })
  /* drop the biggest queries first until the whole record fits */
  const sized = state.queries
    .map((q) => ({ q, n: JSON.stringify(q.state.data)?.length ?? 0 }))
    .filter((x) => x.n <= MAX_ONE)
    .sort((a, b) => a.n - b.n)
  let total = 0
  const queries = []
  for (const x of sized) {
    if (total + x.n > MAX_TOTAL) break
    total += x.n
    /* a restored query must look like a finished fetch: no in-flight promise, idle */
    queries.push({
      ...x.q,
      promise: undefined,
      state: { ...x.q.state, fetchStatus: "idle" as const },
    })
  }
  const rec: Saved = {
    uid,
    buster: BUSTER,
    at: Date.now(),
    state: { mutations: [], queries },
  }
  try {
    localStorage.setItem(KEY, JSON.stringify(rec))
  } catch {
    /* storage full: keep nothing rather than a stale copy */
    clearPersisted()
  }
}

/** keep the device copy up to date: a second after the cache changes, and when the page is hidden */
export function persistQueries(qc: QueryClient) {
  let t = 0
  const later = () => {
    if (t) return
    t = window.setTimeout(() => {
      t = 0
      save(qc)
    }, 1000)
  }
  qc.getQueryCache().subscribe((e) => {
    if (
      e.type === "updated" &&
      e.action.type === "success" &&
      keep(e.query.queryKey)
    )
      later()
    else if (e.type === "removed" && keep(e.query.queryKey)) later()
  })
  const now = () => {
    if (t) window.clearTimeout(t)
    t = 0
    save(qc)
  }
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") now()
  })
  window.addEventListener("pagehide", now)
}
