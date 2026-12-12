import { useLayoutEffect, useRef, useState, type ReactNode } from "react"
import {
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronUp,
  Search,
  X,
} from "lucide-react"
import { Avatar, Cat, IconButton, MediaNote, PaBadge } from "./Controls"
import type { Note, Person } from "./model"

function dateKey(n: Note) {
  return new Date(n.time).toLocaleDateString("zh-CN")
}
function connected(a: Note | undefined, b: Note | undefined) {
  return (
    !!a &&
    !!b &&
    a.mine === b.mine &&
    a.senderId === b.senderId &&
    dateKey(a) === dateKey(b) &&
    Math.abs(b.time - a.time) < 300000
  )
}
function highlighted(text: string, query: string) {
  if (!query) return text
  const parts = []
  const body = text.toLowerCase(),
    needle = query.toLowerCase()
  let start = 0,
    at = body.indexOf(needle)
  while (at !== -1) {
    parts.push(
      text.slice(start, at),
      <mark key={at}>{text.slice(at, at + query.length)}</mark>,
    )
    start = at + query.length
    at = body.indexOf(needle, start)
  }
  return [...parts, text.slice(start)]
}

export function ChatHistory({
  child,
  person,
  people,
  tone,
  searching,
  back,
  openPa,
  openContact,
  closeSearch,
  loadOlder,
  loadingOlder,
  toolbar,
}: {
  child: boolean
  person: Person
  people: Person[]
  tone: number
  searching: boolean
  back: () => void
  openPa: () => void
  openContact?: () => void
  closeSearch: () => void
  loadOlder?: () => Promise<void>
  loadingOlder?: boolean
  toolbar?: ReactNode
}) {
  const [query, setQuery] = useState("")
  const [index, setIndex] = useState(0)
  const pane = useRef<HTMLDivElement>(null)
  const beforeLoad = useRef<{ top: number; height: number } | null>(null)
  const [olderError, setOlderError] = useState(false)

  const needle = searching ? query.trim() : ""
  const matches = needle
    ? person.notes
        .filter((n) => n.body.toLowerCase().includes(needle.toLowerCase()))
        .reverse()
    : []
  const pos = Math.min(index, Math.max(matches.length - 1, 0))
  const selected = matches[pos]?.id
  const wasSearching = useRef(false)
  const previousCount = useRef(person.notes.length)
  const newest =
    person.notes.length > previousCount.current
      ? person.notes[person.notes.length - 1]?.id
      : undefined
  useLayoutEffect(() => {
    const scroller = pane.current
    if (!scroller) return
    previousCount.current = person.notes.length
    if (selected)
      scroller
        .querySelector('[data-hit="true"]')
        ?.scrollIntoView({ block: "center", behavior: "instant" })
    else if (beforeLoad.current) {
      scroller.scrollTop =
        beforeLoad.current.top +
        scroller.scrollHeight -
        beforeLoad.current.height
      beforeLoad.current = null
    } else if (!searching && !wasSearching.current) {
      scroller.scrollTop = scroller.scrollHeight
    }
    if (!searching && wasSearching.current) {
      setQuery("")
      setIndex(0)
    }
    wasSearching.current = searching
  }, [selected, person.notes.length, searching])
  const peerBadge = (
    <>
      {child ? (
        <span className="child-art">
          <Cat />
        </span>
      ) : (
        <Avatar name={person.name} color={person.color} />
      )}
      <small>{person.name}</small>
    </>
  )
  return (
    <>
      {searching ? (
        <header className="search-header">
          <label>
            <Search size={18} />
            <input
              autoFocus
              type="search"
              aria-label="在此聊天中搜索"
              placeholder="在此聊天中搜索"
              value={query}
              enterKeyHint="search"
              onChange={(e) => {
                setQuery(e.target.value)
                setIndex(0)
              }}
              onKeyDown={(e) => {
                if (e.key === "Escape") closeSearch()
                if (e.key === "Enter" && !e.nativeEvent.isComposing)
                  e.currentTarget.blur()
              }}
            />
          </label>
          <IconButton label="退出查找" onClick={closeSearch}>
            <X />
          </IconButton>
        </header>
      ) : (
        <header className="ti-top pa-header chat-header">
          <IconButton label="返回会话" onClick={back}>
            <ChevronLeft />
          </IconButton>
          <PaBadge tone={tone} label="进入 PA 对话" onClick={openPa} />
          {openContact ? (
            <button
              className="shared-avatar chat-peer"
              data-person={person.id}
              aria-label="查看联系人资料"
              onClick={openContact}
            >
              {peerBadge}
            </button>
          ) : (
            <div className="chat-peer">{peerBadge}</div>
          )}
        </header>
      )}
      {toolbar}
      <div
        ref={pane}
        className={"ti-scroll thread-messages wallpaper-" + (person.wall ?? 0)}
        aria-label={person.name + "的聊天记录"}
      >
        {loadOlder && (
          <div className="connection-older">
            <button
              className="plain"
              disabled={loadingOlder}
              onClick={() => {
                const scroller = pane.current
                if (!scroller) return
                beforeLoad.current = {
                  top: scroller.scrollTop,
                  height: scroller.scrollHeight,
                }
                setOlderError(false)
                void loadOlder().catch(() => {
                  beforeLoad.current = null
                  setOlderError(true)
                })
              }}
            >
              {loadingOlder
                ? "正在读取…"
                : olderError
                  ? "读取失败，重试"
                  : "查看更早消息"}
            </button>
          </div>
        )}
        {person.notes.map((note, i) => {
          const prev = person.notes[i - 1],
            next = person.notes[i + 1]
          const first = !connected(prev, note),
            last = !connected(note, next)
          const group = !!person.group && !note.mine
          const sender = group
            ? people.find((p) => p.id === note.senderId)
            : undefined
          const senderName = sender?.name ?? "群成员"
          const clock = new Date(note.time)
          return (
            <div key={note.id}>
              {(!prev || dateKey(prev) !== dateKey(note)) && (
                <div className="chat-day">
                  <span>
                    {clock.toLocaleDateString("zh-CN", {
                      month: "long",
                      day: "numeric",
                    })}
                  </span>
                </div>
              )}
              <div
                className={[
                  "bubble-row",
                  note.mine ? "out" : "in",
                  first ? "first" : "",
                  last ? "last" : "",
                  group ? "group" : "",
                  note.id === newest ? "arriving" : "",
                ].join(" ")}
                data-hit={selected === note.id}
              >
                {group && (
                  <div className="sender-icon">
                    {last && (
                      <Avatar name={senderName} color={sender?.color ?? 0} />
                    )}
                  </div>
                )}
                <div className="telegram-bubble">
                  {group && first && (
                    <b className="sender-name">{senderName}</b>
                  )}
                  {note.media ? (
                    <MediaNote note={note} />
                  ) : (
                    highlighted(note.body, needle)
                  )}
                  <time dateTime={clock.toISOString()}>
                    {clock.toLocaleTimeString("zh-CN", {
                      hour: "2-digit",
                      minute: "2-digit",
                    })}
                    {note.mine && <Check size={12} />}
                  </time>
                </div>
              </div>
            </div>
          )
        })}
      </div>
      {searching && (
        <div className="search-nav">
          <span role="status">
            {needle
              ? matches.length
                ? pos + 1 + " / " + matches.length
                : "没有匹配的消息"
              : ""}
          </span>
          <button
            aria-label="上一条匹配消息"
            disabled={pos >= matches.length - 1}
            onClick={() => setIndex(pos + 1)}
          >
            <ChevronUp />
          </button>
          <button
            aria-label="下一条匹配消息"
            disabled={pos <= 0}
            onClick={() => setIndex(pos - 1)}
          >
            <ChevronDown />
          </button>
        </div>
      )}
    </>
  )
}
