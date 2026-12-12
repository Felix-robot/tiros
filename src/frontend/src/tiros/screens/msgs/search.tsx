/* 搜索聊天记录 (V9 search, 消息 scope): before typing, recent chats; then 全部 · 会话 · 聊天记录 · 文件.
   Route {n:"msearch", p:{target?, title?}}: with a target (community id or conversation id) only that chat. */
import {
  keepPreviousData,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { type ReactNode, useEffect, useState } from "react"
import { type SearchItem, SearchService } from "@/client"
import { Ico } from "../../core/icons"
import { Av, ErrorBlank, Loading, SearchField, Seg } from "../../core/kit"
import { type Route, useNav } from "../../core/nav"
import { fmtTime, norm } from "../../core/util"
import { chatKey, ms, openGroupChat } from "./data"
import { type ChatRow, useChatList } from "./rows"

type Cat = "all" | "chats" | "messages" | "files"
const CATS: [Cat, string][] = [
  ["all", "全部"],
  ["chats", "会话"],
  ["messages", "聊天记录"],
  ["files", "文件"],
]

function Hl({ text, q }: { text: string; q: string }) {
  const i = q ? text.toLowerCase().indexOf(q.toLowerCase()) : -1
  if (i < 0) return <>{text}</>
  return (
    <>
      {text.slice(0, i)}
      <mark>{text.slice(i, i + q.length)}</mark>
      {text.slice(i + q.length)}
    </>
  )
}

function useSearch(category: "MESSAGES" | "FILES", q: string, on: boolean) {
  return useQuery({
    queryKey: ["tiros", "msgs", "search", category, q],
    enabled: on && q.length >= 2,
    placeholderData: keepPreviousData,
    staleTime: 15_000,
    queryFn: async () =>
      (await SearchService.searchAll({ query: { q, category, limit: 50 } }))
        .data.items,
  })
}

export function MsgSearchScreen({ r }: { r: Route }) {
  const nav = useNav()
  const qc = useQueryClient()
  const target = typeof r.p?.target === "string" ? r.p.target : ""
  const title = typeof r.p?.title === "string" ? r.p.title : ""
  const [q, setQ] = useState("")
  const [dq, setDq] = useState("")
  const [cat, setCat] = useState<Cat>("all")
  useEffect(() => {
    const t = window.setTimeout(() => setDq(q.trim()), 300)
    return () => window.clearTimeout(t)
  }, [q])
  const list = useChatList()
  const msgs = useSearch("MESSAGES", dq, true)
  const files = useSearch("FILES", dq, !target)
  const rowOf = (x: SearchItem) =>
    list.rows.find(
      (c) =>
        c.key ===
        chatKey(
          x.target_kind === "COMMUNITY" ? "group" : "dm",
          x.target_id ?? "",
        ),
    )
  const open = (row: ChatRow | undefined, x?: SearchItem) => {
    if (row?.kind === "group" || x?.target_kind === "COMMUNITY")
      void openGroupChat(nav, qc, row?.id ?? x?.target_id ?? "")
    else if (row)
      void nav.push({ n: "chat", id: row.id, p: { kind: row.kind } })
    else if (x?.target_id)
      void nav.push({ n: "chat", id: x.target_id, p: { kind: "dm" } })
  }
  const qt = q.trim()
  const nq = norm(qt)

  const chatRow = (c: ChatRow) => (
    <button
      type="button"
      key={c.key}
      className="crow compact"
      onClick={() => open(c)}
    >
      <Av name={c.title} id={c.avId} />
      <div className="mid">
        <div className="nm">
          <b>
            <Hl text={c.title} q={qt} />
          </b>
        </div>
      </div>
    </button>
  )
  const msgRow = (x: SearchItem) => {
    const c = rowOf(x)
    const name = c?.title ?? (x.target_kind === "COMMUNITY" ? "群聊" : "私信")
    return (
      <button
        type="button"
        key={x.id}
        className="crow compact"
        onClick={() => open(c, x)}
      >
        <Av name={name} id={c?.avId ?? x.target_id} />
        <div className="mid">
          <div className="nm">
            <b>{name}</b>
          </div>
          <div className="pv">
            <Hl text={x.excerpt.replace(/\s+/g, " ")} q={dq} />
          </div>
        </div>
        <div className="meta">
          <span className="time">{fmtTime(ms(x.created_at))}</span>
        </div>
      </button>
    )
  }
  const fileRow = (x: SearchItem) => {
    const c = rowOf(x)
    return (
      <button
        type="button"
        key={x.id}
        className="crow compact"
        onClick={() => open(c, x)}
      >
        <span className="fileic">
          <Ico n="file" />
        </span>
        <div className="mid">
          <div className="nm">
            <b>
              <Hl text={x.title} q={dq} />
            </b>
          </div>
          <div className="pv">
            {c?.title ?? "聊天"} · {fmtTime(ms(x.created_at))}
          </div>
        </div>
      </button>
    )
  }

  let body: ReactNode = null
  const found = (msgs.data ?? []).filter(
    (x) => !target || x.target_id === target,
  )
  if (!qt) {
    if (!target) {
      const recent = list.rows.filter((c) => !c.hidden).slice(0, 6)
      body = recent.length ? (
        <>
          <div className="sec-title">
            <span>最近聊天</span>
          </div>
          <div className="list plain">{recent.map(chatRow)}</div>
        </>
      ) : null
    }
  } else if (target) {
    body =
      qt.length < 2 ? (
        <div className="blank">至少输入两个字</div>
      ) : msgs.isLoading || dq !== qt ? (
        <Loading skel={false} label="正在搜索" />
      ) : msgs.error ? (
        <ErrorBlank error={msgs.error} retry={() => void msgs.refetch()} />
      ) : found.length ? (
        <div className="list plain">{found.map(msgRow)}</div>
      ) : (
        <div className="blank">没有找到相关消息</div>
      )
  } else {
    const chats = list.rows.filter((c) => norm(c.title).includes(nq))
    const fs = files.data ?? []
    const lim = cat === "all" ? 3 : 99
    const sec = <T,>(
      key: Cat,
      t: string,
      arr: T[],
      row: (x: T) => ReactNode,
    ) =>
      arr.length && (cat === "all" || cat === key) ? (
        <div key={key}>
          <div className="sec-title">
            <span>{t}</span>
            {cat === "all" && arr.length > lim ? (
              <button type="button" onClick={() => setCat(key)}>
                全部 {arr.length}
              </button>
            ) : null}
          </div>
          <div className="list plain">{arr.slice(0, lim).map(row)}</div>
        </div>
      ) : null
    const waiting =
      qt.length >= 2 && (dq !== qt || msgs.isLoading || files.isLoading)
    const total = chats.length + found.length + fs.length
    body = (
      <>
        <Seg items={CATS} active={cat} onChange={setCat} id="msq-seg" />
        {waiting && !total ? (
          <Loading skel={false} label="正在搜索" />
        ) : !total ? (
          <div className="blank">
            <b>没有找到「{qt}」</b>
            {qt.length < 2 ? "聊天记录和文件至少输入两个字" : null}
          </div>
        ) : (
          <>
            {sec("chats", "会话", chats, chatRow)}
            {sec("messages", "聊天记录", found, msgRow)}
            {sec("files", "文件", fs, fileRow)}
          </>
        )}
        {total &&
        cat !== "all" &&
        !(cat === "chats" ? chats : cat === "messages" ? found : fs).length ? (
          <div className="blank">这一类没有结果</div>
        ) : null}
      </>
    )
  }
  return (
    <div className="scroll srch" style={{ paddingTop: 62 }}>
      <div className="search-wrap">
        <SearchField
          value={q}
          onChange={setQ}
          placeholder="搜索聊天记录"
          label="搜索"
          autoFocus
        />
        <button type="button" className="cancel" onClick={() => void nav.pop()}>
          取消
        </button>
      </div>
      {target ? (
        <p className="foot" style={{ margin: "-4px 4px 10px" }}>
          在「{title}」中搜索
        </p>
      ) : null}
      {body}
    </div>
  )
}
