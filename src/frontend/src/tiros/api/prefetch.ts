/* The first screen's data, asked for all at once as soon as the app's code is in (main.tsx), instead of one
   wave after another as components mount (account -> conversations -> messages…). Each round trip to the Hong
   Kong server costs 0.3–0.7 s from mainland China. Same keys and fetchers as the hooks, so the screens pick
   the answers up; anything already fresh (restored from the device copy, lib/persist.ts) is not asked again. */
import type { QueryClient } from "@tanstack/react-query"
import { dmsQuery, groupsQuery } from "../screens/msgs/data"
import {
  likelySession,
  messagesQuery,
  preferenceQuery,
  quotaQuery,
  sessionsQuery,
} from "../screens/tiros/data"
import { accountQuery, myProfileQuery } from "./me"

export function prefetchHome(qc: QueryClient) {
  const go = (p: Promise<unknown>) => void p.catch(() => undefined)
  /* most needed first (where the browser still queues requests, e.g. HTTP/1.1, order decides) */
  const sessions = qc.prefetchQuery(sessionsQuery)
  /* the conversation on screen: known from last time (its id is kept on the device), so its messages load
     alongside the list instead of after it */
  const sid = likelySession(qc)
  if (sid) go(qc.prefetchInfiniteQuery(messagesQuery(sid)))
  else
    go(
      sessions.then(() => {
        const s = likelySession(qc)
        if (s) return qc.prefetchInfiniteQuery(messagesQuery(s))
      }),
    )
  go(qc.prefetchQuery(accountQuery))
  go(qc.prefetchQuery(preferenceQuery))
  go(qc.prefetchQuery(myProfileQuery))
  go(qc.prefetchQuery(quotaQuery))
  /* the 消息 badge */
  go(qc.prefetchQuery(groupsQuery))
  go(qc.prefetchQuery(dmsQuery))
}
