/* Share sheet (V9 openShare): one sheet for profiles, posts and groups. Top: what is shared. Middle: recent chats
   (several can be picked) that really receive a message with the link. Bottom: system share, copy link, and the
   apps a web page cannot open. Owned by the messages group; other groups import openShare from here. */
import { type QueryClient, useQueryClient } from "@tanstack/react-query"
import { type FormEvent, type ReactNode, useState } from "react"
import { MarketplaceService, MessagingService } from "@/client"
import { useMe } from "../../api/me"
import { Ico } from "../../core/icons"
import { Av, SearchField } from "../../core/kit"
import {
  closeLayer,
  openAlert,
  openLayer,
  Sheet,
  toast,
} from "../../core/layers"
import { clientId, norm } from "../../core/util"
import { openMutualDm, useContactPeople } from "../contacts/people"
import {
  K,
  msgErr,
  roomQuery,
  SHARE_LABEL,
  type ShareInfo,
  shareJson,
  shareText,
} from "./data"
import { type ChatRow, useChatList } from "./rows"

export interface ShareTarget {
  kind: "post" | "profile" | "group"
  /** post id, profile handle or community id */
  id: string
  title: string
  sub?: string
  /** AI-generated (the card says so and carries ai_generated) */
  ai?: boolean
  /** absolute link to the thing */
  link: string
}

/** 好友 (互相关注, 12-12: = 联系人) with no conversation yet, as rows that open one when something is sent
    (POST /contacts/mutual). Share and 邀请成员 list them after the chats. */
export function useFriendRows(rows: ChatRow[]): ChatRow[] {
  const me = useMe()
  const people = useContactPeople(me.id)
  const have = new Set(rows.map((r) => r.peerId).filter(Boolean))
  return (people.data ?? [])
    .filter((p) => p.mutual && !p.conversationId && !have.has(p.id))
    .map((p) => ({
      key: `friend:${p.id}`,
      kind: "dm" as const,
      id: "",
      title: p.name,
      avId: p.id,
      media: p.avatarId,
      peerId: p.id,
      handle: p.handle,
      preview: "",
      at: 0,
      lastSeq: 0,
      unread: 0,
      badge: 0,
      atMe: false,
      atAll: false,
      pinned: false,
      muted: false,
      hidden: false,
      canSend: true,
    }))
}

/** one message into one chat: groups and DMs also get the card as structured content (connection chats only keep text, parsed back by parseShare) */
export async function sendToChat(
  qc: QueryClient,
  target: ChatRow,
  text: string,
  json?: Record<string, unknown>,
) {
  let row = target
  if (row.kind === "dm" && !row.id && row.peerId) {
    const c = await openMutualDm(qc, row.peerId)
    if (!c.conversation_id) throw new Error("私信没打开，请稍后再试")
    row = { ...row, id: String(c.conversation_id) }
  }
  if (row.kind === "group") {
    const roomId = row.roomId ?? (await qc.fetchQuery(roomQuery(row.id)))?.id
    if (!roomId) throw new Error("这个群聊暂时打不开")
    await MessagingService.postMessage({
      path: { room_id: roomId },
      body: {
        client_message_id: clientId(),
        content: text,
        content_json: json,
      },
    })
    void qc.invalidateQueries({ queryKey: K.roomMsgs(roomId) })
  } else if (row.kind === "dm") {
    await MessagingService.postDirectMessage({
      path: { conversation_id: row.id },
      body: {
        client_message_id: clientId(),
        content: text,
        content_json: json,
      },
    })
    void qc.invalidateQueries({ queryKey: K.dmMsgs(row.id) })
  } else {
    await MarketplaceService.postConnectionMessage({
      path: { connection_id: row.id },
      body: { client_message_id: clientId(), body: text },
    })
    void qc.invalidateQueries({ queryKey: K.connChat(row.id) })
  }
}
export function refreshLists(qc: QueryClient) {
  for (const k of [K.lastAll, K.dms, K.connChats, K.groups])
    void qc.invalidateQueries({ queryKey: k })
}

async function copyLink(link: string) {
  try {
    await navigator.clipboard.writeText(link)
    toast("已复制到剪贴板。", "check")
  } catch {
    toast("无法访问剪贴板。可以长按上方的链接手动复制")
  }
}

const blockOf = (r: ChatRow) =>
  r.canSend ? null : (r.why ?? "这个对话不能发消息")

function ShareSheet({ o }: { o: ShareTarget }) {
  const qc = useQueryClient()
  const list = useChatList()
  const [q, setQ] = useState("")
  const [sel, setSel] = useState<string[]>([])
  const [note, setNote] = useState("")
  const [busy, setBusy] = useState(false)
  const friends = useFriendRows(list.rows)
  const rows = [...list.rows.filter((r) => !r.hidden), ...friends]
  const byKey = new Map([...list.rows, ...friends].map((r) => [r.key, r]))
  const pick = (r: ChatRow) => {
    const why = blockOf(r)
    if (why) {
      toast(why)
      return
    }
    setSel((s) =>
      s.includes(r.key) ? s.filter((k) => k !== r.key) : [...s, r.key],
    )
  }
  const send = async (e: FormEvent) => {
    e.preventDefault()
    if (busy) return
    const targets = sel
      .map((k) => byKey.get(k))
      .filter((r): r is ChatRow => !!r && !blockOf(r))
    if (!targets.length) {
      toast("没有可以发送的聊天")
      return
    }
    setBusy(true)
    const info: ShareInfo = {
      kind: o.kind,
      id: o.id,
      title: o.title,
      sub: o.sub,
      ai: o.ai,
      link: o.link,
      note: note.trim() || undefined,
    }
    const text = shareText(info)
    const json = shareJson(info)
    const res = await Promise.allSettled(
      targets.map((r) => sendToChat(qc, r, text, json)),
    )
    refreshLists(qc)
    setBusy(false)
    const ok = targets.filter((_, i) => res[i].status === "fulfilled")
    const failed = res.find(
      (x): x is PromiseRejectedResult => x.status === "rejected",
    )
    if (!failed) {
      await closeLayer()
      toast(`已发送给 ${ok.length} 个聊天`, "check")
      return
    }
    /* the sheet stays open with only the chats that did not get it */
    setSel((s) => s.filter((k) => !ok.some((r) => r.key === k)))
    toast(
      ok.length
        ? `已发送给 ${ok.length} 个聊天；其余没有发出：${msgErr(failed.reason)}`
        : msgErr(failed.reason),
    )
  }

  const nq = norm(q)
  const row = (r: ChatRow) => {
    const why = blockOf(r)
    const on = sel.includes(r.key)
    return (
      <button
        type="button"
        key={r.key}
        className={`row press sh-row ${why ? "off" : ""}`}
        aria-pressed={on}
        aria-disabled={why ? true : undefined}
        onClick={() => pick(r)}
      >
        <Av name={r.title} id={r.avId} />
        <span className="tx">
          <b>{r.title}</b>
          {why ? (
            <small>{why}</small>
          ) : r.kind === "group" ? (
            <small>
              群聊 · {r.group?.member_count ?? r.memberCount ?? 0} 人
            </small>
          ) : null}
        </span>
        <span className={`cbx ${on ? "on" : ""}`} aria-hidden="true">
          <Ico n="check" />
        </span>
      </button>
    )
  }
  let body: ReactNode
  if (nq) {
    const hits = rows.filter((r) => norm(r.title).includes(nq))
    body = hits.length ? (
      <div className="glist sh-list">{hits.map(row)}</div>
    ) : (
      <div className="blank">没有找到「{q.trim()}」</div>
    )
  } else if (!rows.length)
    body = (
      <div className="blank">
        {list.loading ? "正在加载聊天…" : "还没有可以分享的聊天"}
      </div>
    )
  else {
    const more = rows.slice(8)
    body = (
      <>
        <fieldset
          className="sh-recs"
          aria-label="最近聊天"
          style={{ border: 0, padding: 0, minInlineSize: 0 }}
        >
          {rows.slice(0, 8).map((r) => {
            const why = blockOf(r)
            const on = sel.includes(r.key)
            return (
              <button
                type="button"
                key={r.key}
                className={`sh-rec ${on ? "on" : ""} ${why ? "off" : ""}`}
                aria-pressed={on}
                aria-disabled={why ? true : undefined}
                title={why ?? undefined}
                onClick={() => pick(r)}
              >
                <span className="sh-av">
                  <Av name={r.title} id={r.avId} />
                  <span className="sh-ck">
                    <Ico n="check" />
                  </span>
                </span>
                <span className="sh-nm">{r.title}</span>
              </button>
            )
          })}
        </fieldset>
        {more.length ? (
          <>
            <div className="cap">更多聊天</div>
            <div className="glist sh-list">{more.map(row)}</div>
          </>
        ) : null}
      </>
    )
  }

  const sys = typeof navigator.share === "function"
  const foot = sel.length ? (
    <form className="sh-send" onSubmit={(e) => void send(e)}>
      <input
        name="note"
        className="input"
        placeholder="说点什么（选填）"
        maxLength={200}
        autoComplete="off"
        aria-label="附言"
        value={note}
        onChange={(e) => setNote(e.target.value)}
      />
      <button className="btn primary" type="submit" disabled={busy}>
        {busy
          ? "正在发送…"
          : `发送${sel.length > 1 ? `（${sel.length}）` : ""}`}
      </button>
    </form>
  ) : (
    <div className="sh-out">
      <button
        type="button"
        className="sh-app"
        disabled={!sys}
        onClick={() =>
          void navigator
            .share?.({ title: o.title, url: o.link })
            .catch((e: unknown) => {
              if ((e as { name?: string } | null)?.name !== "AbortError")
                toast("系统分享没有完成")
            })
        }
      >
        <span className="sh-ic">
          <Ico n="share" />
        </span>
        <span>{sys ? "其他应用" : "系统分享不可用"}</span>
      </button>
      <button
        type="button"
        className="sh-app"
        onClick={() => void copyLink(o.link)}
      >
        <span className="sh-ic">
          <Ico n="link" />
        </span>
        <span>复制链接</span>
      </button>
      {(["微信", "QQ"] as const).map((app) => (
        <button
          type="button"
          key={app}
          className="sh-app"
          onClick={() =>
            openAlert(
              `分享到${app}`,
              `网页版不能直接打开${app}。可以先复制链接，再到${app}里粘贴发送。`,
              [
                { label: "取消" },
                {
                  label: "复制链接",
                  style: "primary",
                  onClick: () => void copyLink(o.link),
                },
              ],
            )
          }
        >
          <span className="sh-ic">
            <Ico n={app === "微信" ? "chat" : "send"} />
          </span>
          <span>{app}</span>
        </button>
      ))}
    </div>
  )
  return (
    <Sheet
      title="分享"
      left={null}
      right={{ label: "完成", onClick: () => void closeLayer() }}
      /* a short screen (WeChat on a small iPhone) opens it full height, so the chats are not hidden under the foot */
      snaps={window.innerHeight < 720 ? [0.94] : [0.7, 0.94]}
      cls="share"
      foot={foot}
    >
      <div className="sh-what">
        <span>
          <b>{o.title}</b>
          <small>{o.sub || SHARE_LABEL[o.kind]}</small>
        </span>
      </div>
      <SearchField value={q} onChange={setQ} placeholder="搜索好友和聊天" />
      {body}
    </Sheet>
  )
}

/** the share sheet; callers keep this signature */
export function openShare(o: ShareTarget) {
  openLayer(<ShareSheet o={o} />, "sheet")
}
