/* The chat list model: groups, direct chats and matching chats in one list, with V9's unread rules
   (chatBadge): a muted group counts only messages that @ you or @所有人 (IMPORTANT) or nothing (SILENT);
   a muted direct or matching chat counts nothing; the row still shows the number, in grey. */
import { useQueries } from "@tanstack/react-query"
import { useEffect, useRef } from "react"
import type {
  CommunityPublic,
  ConnectionPublic,
  MessageAttachmentPublic,
} from "@/client"
import { useMe } from "../../api/me"
import {
  chatKey,
  dirQuery,
  dmLastQuery,
  lastQuery,
  liveGroups,
  ms,
  parseShare,
  roomQuery,
  sharePreview,
  useConnChats,
  useConnections,
  useContacts,
  useDms,
  useGroups,
  useInvites,
  useLocal,
} from "./data"

/** avatar_media_id on contact and conversation items (added 12-12; older generated types lack it) */
const avatarOf = (x: unknown): string | null | undefined =>
  (x as { avatar_media_id?: string | null } | undefined)?.avatar_media_id

export interface ChatRow {
  key: string
  kind: "group" | "dm" | "conn"
  /** community id, conversation id or connection id */
  id: string
  roomId?: string | null
  title: string
  avId: string
  /** the peer's (or group's) uploaded avatar, when the viewer may see it */
  media?: string | null
  peerId?: string
  handle?: string | null
  memberCount?: number
  preview: string
  at: number
  /** newest message seq (groups, direct chats): 删除 clears up to it on this device */
  lastSeq: number
  /** the number on the row */
  unread: number
  /** what the row adds to the tab badge */
  badge: number
  atMe: boolean
  atAll: boolean
  pinned: boolean
  muted: boolean
  hidden: boolean
  canSend: boolean
  /** a direct chat that grew out of a matching chat: that chat's messages are shown in it too */
  connId?: string
  why?: string
  status?: string
  group?: CommunityPublic
}

export interface Invitation {
  conn: ConnectionPublic
  name: string
  handle?: string | null
  media?: string | null
  /** not looked at yet (the opening message is unread on the server) */
  unread: boolean
}

const clamp = (v: number, lo: number, hi: number) =>
  Math.max(lo, Math.min(hi, v))
export const mentions = (text: string, names: (string | undefined | null)[]) =>
  names.some((n) => !!n && text.includes(`@${n}`))

/** what a message says in one line (V9 previewOf, without the sender) */
export function bodyPreview(
  content: string,
  json: Record<string, unknown> | null | undefined,
  att: MessageAttachmentPublic[] | undefined,
): string {
  const sh = parseShare(content, json)
  if (sh) return sharePreview(sh)
  const a = att?.[0]
  if (a)
    return a.mime_type.startsWith("image/")
      ? "[图片]"
      : a.mime_type.startsWith("video/")
        ? "[视频]"
        : `[文件] ${a.filename}`
  return content.replace(/\s+/g, " ").trim()
}

export function useChatList() {
  const me = useMe()
  const local = useLocal()
  const groupsQ = useGroups()
  const dmsQ = useDms()
  const contactsQ = useContacts()
  const connsQ = useConnections()
  const connChatsQ = useConnChats()
  const invitesQ = useInvites()
  const groups = liveGroups(groupsQ.data)

  const rooms = useQueries({ queries: groups.map((g) => roomQuery(g.id)) })
  const roomIds = groups.map((_, i) => rooms[i]?.data?.id ?? null)
  const lasts = useQueries({
    queries: groups.map((g, i) => ({
      ...lastQuery(
        roomIds[i] ?? "",
        clamp(g.my_unread_count ?? 0, 1, 50),
        g.last_message_seq ?? 0,
      ),
      enabled: !!roomIds[i],
    })),
  })
  const lastOf = (i: number) => {
    const items = lasts[i]?.data?.items ?? []
    return items[items.length - 1]
  }
  const dirs = useQueries({
    queries: groups.map((g, i) => {
      const m = lastOf(i)
      return {
        ...dirQuery(g.id),
        staleTime: 5 * 60_000,
        enabled: !!m && m.sender_id !== me.id,
      }
    }),
  })

  const connById = new Map((connsQ.data ?? []).map((c) => [c.id, c]))
  const contactById = new Map((contactsQ.data ?? []).map((c) => [c.id, c]))
  /* contacts are cached for a minute: a direct chat whose contact is not in the list yet (accepted on the
     other side) refetches them once, so the new row gets its name */
  const asked = useRef(new Set<string>())
  const missing = (dmsQ.data ?? []).find(
    (c) =>
      c.contact_id &&
      !contactById.has(c.contact_id) &&
      !asked.current.has(c.contact_id),
  )?.contact_id
  const refetchContacts = contactsQ.refetch
  useEffect(() => {
    if (!missing || !contactsQ.isSuccess) return
    asked.current.add(missing)
    void refetchContacts()
  }, [missing, contactsQ.isSuccess, refetchContacts])
  /* a pending invitation to me shows as 协作邀请, not as a chat, until I accept or reply */
  const connAll = (connChatsQ.data ?? []).filter((s) => {
    const c = connById.get(s.id)
    return !(c && c.status === "PENDING" && c.recipient_id === me.id)
  })
  /* an accepted matching chat continues in its direct conversation: one row, both tracks inside */
  const convOfConn = new Map(
    (dmsQ.data ?? [])
      .filter((c) => c.connection_id)
      .map((c) => [c.connection_id ?? "", c]),
  )
  const connChats = connAll.filter((s) => !convOfConn.has(s.id))
  const connSummary = new Map(connAll.map((s) => [s.id, s]))
  const dms = dmsQ.data ?? []
  const dmLasts = useQueries({
    queries: dms.map((c) => ({
      ...dmLastQuery(c.id, c.next_message_seq),
      enabled: c.next_message_seq > 0, // seq starts at 1: one message is enough to show it
    })),
  })

  const summaryById = new Map((connChatsQ.data ?? []).map((s) => [s.id, s]))
  const connUnread = (id: string) => connSummary.get(id)?.unread_count ?? 0
  const invites = (invitesQ.data ?? []).filter(
    (c) => c.status === "PENDING" && c.recipient_id === me.id,
  )

  const rows: ChatRow[] = []
  groups.forEach((g, i) => {
    const L = local.get(chatKey("group", g.id))
    const items = lasts[i]?.data?.items ?? []
    const last = lastOf(i)
    const shown = last && last.seq > (L.clearedSeq ?? 0) ? last : undefined
    const dir = dirs[i]?.data
    const myNames = [
      me.name,
      dir?.find((d) => d.user_id === me.id)?.display_name,
    ]
    const n = g.my_unread_count ?? 0
    const fresh = n
      ? items.filter((m) => m.sender_id !== me.id && !m.deleted_at).slice(-n)
      : []
    const atMe = fresh.some((m) => mentions(m.content, myNames))
    const important = fresh.filter(
      (m) => mentions(m.content, myNames) || m.content.includes("@所有人"),
    ).length
    const mode = g.my_mute_mode ?? "NONE"
    const unread = n || (L.unread ? 1 : 0)
    let preview = "打个招呼吧"
    if (shown) {
      const who =
        shown.kind === "TIROS_REPLY"
          ? "Tiro"
          : shown.sender_id === me.id
            ? "你"
            : (dir?.find((d) => d.user_id === shown.sender_id)?.display_name ??
              "")
      if (shown.deleted_at) preview = `${who || "有人"}撤回了一条消息`
      else if (shown.moderation_status !== "VISIBLE")
        preview = "一条消息已被隐藏"
      else {
        const body = bodyPreview(
          shown.content,
          shown.content_json,
          shown.attachments,
        )
        preview = who ? `${who}：${body}` : body
      }
    }
    rows.push({
      key: chatKey("group", g.id),
      kind: "group",
      id: g.id,
      roomId: roomIds[i],
      title: g.my_alias || g.name,
      avId: g.id,
      memberCount: g.member_count,
      preview,
      at: last ? ms(last.created_at) : ms(g.created_at),
      lastSeq: last?.seq ?? 0,
      unread,
      badge: mode === "SILENT" ? 0 : mode === "IMPORTANT" ? important : unread,
      atMe,
      atAll: !atMe && fresh.some((m) => m.content.includes("@所有人")),
      pinned: !!g.my_pinned,
      muted: mode !== "NONE",
      hidden: !!g.my_hidden && !n,
      canSend: true,
      group: g,
    })
  })

  dms.forEach((c, j) => {
    const L = local.get(chatKey("dm", c.id))
    const last = dmLasts[j]?.data?.[0]
    const shown =
      last && last.seq > (L.clearedSeq ?? 0) && !L.gone?.includes(last.id)
        ? last
        : undefined
    const contact = c.contact_id ? contactById.get(c.contact_id) : undefined
    const sum = c.connection_id ? connSummary.get(c.connection_id) : undefined
    const peer = contact?.peer_id ?? sum?.peer_user_id ?? ""
    const n = (c.unread_count ?? 0) + (sum ? connUnread(sum.id) : 0)
    const dmAt = last ? ms(last.created_at) : 0
    const connAt = sum ? ms(sum.updated_at) : 0
    const at = Math.max(dmAt, connAt) || ms(c.updated_at)
    const unread = n || (L.unread ? 1 : 0)
    const muted = (c.my_mute_mode ?? "NONE") !== "NONE"
    let preview = "打个招呼吧"
    if (sum && connAt > dmAt && connAt > (L.clearedAt ?? 0))
      preview = bodyPreview(sum.latest_message, null, undefined)
    else if (shown) {
      const body = shown.deleted_at
        ? "撤回了一条消息"
        : bodyPreview(shown.content, shown.content_json, shown.attachments)
      preview =
        shown.sender_id === me.id
          ? shown.deleted_at
            ? `你${body}`
            : `你：${body}`
          : shown.deleted_at
            ? `对方${body}`
            : body
    }
    rows.push({
      key: chatKey("dm", c.id),
      kind: "dm",
      id: c.id,
      title: contact?.peer_name || sum?.peer_display_name || "对方",
      avId: peer || c.id,
      media:
        avatarOf(contact) ?? avatarOf(c) ?? sum?.peer_avatar_media_id ?? null,
      peerId: peer,
      handle: contact?.peer_handle ?? sum?.peer_handle ?? null,
      preview,
      at,
      lastSeq: last?.seq ?? Math.max(0, c.next_message_seq - 1),
      unread,
      badge: muted ? 0 : unread,
      atMe: false,
      atAll: false,
      pinned: !!c.my_pinned,
      muted,
      hidden: !!c.my_hidden && !n,
      canSend: c.status === "ACTIVE",
      connId: c.connection_id ?? undefined,
      why: c.status === "ACTIVE" ? undefined : "这个对话已关闭",
      status: c.status,
    })
  })

  connChats.forEach((s) => {
    const L = local.get(chatKey("conn", s.id))
    const conn = connById.get(s.id)
    const peer = s.peer_user_id
    const at = ms(s.updated_at)
    const n = s.unread_count ?? 0
    const status = conn?.status ?? ""
    const canSend =
      status === "ACCEPTED" ||
      (status === "PENDING" && conn?.recipient_id === me.id)
    const unread = n || (L.unread ? 1 : 0)
    rows.push({
      key: chatKey("conn", s.id),
      kind: "conn",
      id: s.id,
      title: s.peer_display_name || "协作对象",
      avId: peer || s.id,
      media: s.peer_avatar_media_id ?? null,
      peerId: peer,
      handle: s.peer_handle ?? null,
      preview:
        (L.clearedAt ?? 0) >= at
          ? "打个招呼吧"
          : bodyPreview(s.latest_message, null, undefined),
      at,
      lastSeq: 0,
      unread,
      badge: L.muted ? 0 : unread,
      atMe: false,
      atAll: false,
      pinned: !!L.pinned,
      muted: !!L.muted,
      hidden: L.hiddenAt != null && L.hiddenAt >= at && !n,
      canSend,
      why: canSend
        ? undefined
        : status === "PENDING"
          ? "对方回复之前只能发一条消息"
          : "这个对话已关闭",
      status,
    })
  })

  rows.sort((a, b) => Number(b.pinned) - Number(a.pinned) || b.at - a.at)
  const invitations: Invitation[] = invites.map((c) => ({
    conn: c,
    name: summaryById.get(c.id)?.peer_display_name || "有人",
    handle: summaryById.get(c.id)?.peer_handle,
    media: summaryById.get(c.id)?.peer_avatar_media_id ?? null,
    unread: (summaryById.get(c.id)?.unread_count ?? 1) > 0,
  }))
  const total =
    rows.reduce((t, r) => t + r.badge, 0) +
    invitations.filter((v) => v.unread).length
  return {
    rows,
    invitations,
    total,
    loading: groupsQ.isLoading || dmsQ.isLoading || connChatsQ.isLoading,
    error: groupsQ.error ?? null,
    refetch: () => {
      void groupsQ.refetch()
      void dmsQ.refetch()
      void connChatsQ.refetch()
      void invitesQ.refetch()
    },
  }
}

/** the 消息 tab badge: unread across groups, direct and matching chats, plus open collaboration invitations */
export function useMsgsUnread(): number {
  return useChatList().total
}
