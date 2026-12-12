/* 已读回执. Derived on the server from the other people's read cursors (backend messaging/receipts.py):
   私聊 — each of my messages carries read_by_peer (null when either side turned 发送已读回执 off), refreshed by
   the chat's 4 s poll; 群聊 — GET /rooms/{id}/receipts gives 「n 人已读」 for my latest messages, polled while the
   chat is on screen; tapping it lists who has / hasn't read (count only above 200 possible readers). */
import { useQuery } from "@tanstack/react-query"
import { useEffect, useState } from "react"
import { orgCall } from "../../api/org"
import { ErrorBlank, Loading, Seg } from "../../core/kit"
import { closeLayer, openSheet } from "../../core/layers"
import { routeKey, useNavState, useRoute } from "../../core/nav"
import { MAv } from "./ui"

/** the page is the one in front and the app is in the foreground: only then do messages count as read */
export function useOnScreen(): boolean {
  const s = useNavState()
  const r = useRoute()
  const [vis, setVis] = useState(document.visibilityState === "visible")
  useEffect(() => {
    const f = () => setVis(document.visibilityState === "visible")
    document.addEventListener("visibilitychange", f)
    return () => document.removeEventListener("visibilitychange", f)
  }, [])
  const top = s.entries[s.entries.length - 1]
  return vis && !!top && !top.under && routeKey(top.r) === routeKey(r)
}

export function DmReceipt({ read }: { read: boolean | null | undefined }) {
  if (read == null) return null
  return (
    <div className={`m-rcpt${read ? " read" : ""}`} role="status">
      {read ? "已读" : "未读"}
    </div>
  )
}

interface ReceiptCount {
  message_id: string
  read_count: number
  total: number
}
export const rk = {
  room: (roomId: string) => ["tiros", "msgs", "receipts", roomId] as const,
  readers: (roomId: string, mid: string) =>
    ["tiros", "msgs", "readers", roomId, mid] as const,
}

/** 「n 人已读」 for my latest messages in a room; polls every 5 s while the chat is on screen */
export function useRoomReceipts(
  roomId: string,
  lastMineId: string | undefined,
  onScreen: boolean,
) {
  const q = useQuery({
    queryKey: rk.room(roomId),
    queryFn: () =>
      orgCall<{ items: ReceiptCount[] }>(`/rooms/${roomId}/receipts`),
    enabled: !!lastMineId,
    refetchInterval: onScreen ? 5_000 : false,
    staleTime: 2_000,
  })
  const { refetch } = q
  /* a message I just sent: ask straight away instead of waiting for the next poll */
  useEffect(() => {
    if (lastMineId) void refetch()
  }, [lastMineId, refetch])
  return new Map((q.data?.items ?? []).map((i) => [i.message_id, i]))
}

export function GroupReceipt({
  roomId,
  c,
}: {
  roomId: string
  c: ReceiptCount | undefined
}) {
  if (!c || c.total <= 0) return null
  const label =
    c.read_count >= c.total
      ? "全部已读"
      : c.read_count === 0
        ? "未读"
        : `${c.read_count} 人已读`
  return (
    <button
      type="button"
      className={`m-rcpt tap${c.read_count > 0 ? " read" : ""}`}
      aria-label={`${label}，查看已读成员`}
      onClick={() =>
        openSheet({
          title: "消息接收人",
          left: null,
          right: { label: "完成", onClick: () => void closeLayer() },
          snaps: [0.5, 0.88],
          children: <Readers roomId={roomId} mid={c.message_id} />,
        })
      }
    >
      {label}
    </button>
  )
}

interface Person {
  user_id: string
  name: string
  avatar_media_id: string | null
}
interface ReadersData {
  read_count: number
  total: number
  count_only: boolean
  read: Person[]
  unread: Person[]
}
function Readers({ roomId, mid }: { roomId: string; mid: string }) {
  const [tab, setTab] = useState<"read" | "unread">("read")
  const q = useQuery({
    queryKey: rk.readers(roomId, mid),
    queryFn: () =>
      orgCall<ReadersData>(`/rooms/${roomId}/messages/${mid}/receipts`),
    refetchInterval: 5_000,
  })
  if (q.isPending) return <Loading skel={false} />
  if (q.isError || !q.data)
    return <ErrorBlank error={q.error} retry={() => void q.refetch()} />
  const d = q.data
  const unreadN = Math.max(0, d.total - d.read_count)
  if (d.count_only)
    return (
      <div className="rcpt-count">
        <b>{d.read_count} 人已读</b>
        <span>{unreadN} 人未读</span>
        <small>群成员较多，只显示人数</small>
      </div>
    )
  const list = tab === "read" ? d.read : d.unread
  return (
    <div className="rcpt-sheet">
      <Seg<"read" | "unread">
        id="rcpt-seg"
        items={[
          ["read", `已读 ${d.read_count}`],
          ["unread", `未读 ${unreadN}`],
        ]}
        active={tab}
        onChange={setTab}
      />
      {list.length ? (
        <ul className="rcpt-list">
          {list.map((p) => (
            <li key={p.user_id}>
              <MAv name={p.name} id={p.user_id} media={p.avatar_media_id} />
              <span>{p.name}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="rcpt-empty">
          {tab === "read" ? "还没有人读过" : "大家都读过了"}
        </p>
      )}
    </div>
  )
}
