import { isAxiosError } from "axios"
import { useMutation, useQuery } from "@tanstack/react-query"
import { useEffect, useRef, useState } from "react"
import { PaSharesService, type GuestTurn } from "@/client"
import { ChevronLeft } from "lucide-react"
import { Cat, Composer, IconButton } from "./Controls"
import type { ReactNode } from "react"

function readHistory(key: string): GuestTurn[] {
  try {
    const saved = JSON.parse(sessionStorage.getItem(key) ?? "[]")
    if (
      Array.isArray(saved) &&
      saved.length % 2 === 0 &&
      saved.every(
        (turn, index) =>
          turn?.role === (index % 2 === 0 ? "user" : "assistant") &&
          typeof turn.content === "string" &&
          turn.content.trim() &&
          turn.content.length <= 1000,
      )
    )
      return saved
  } catch {
    /* A fresh visitor can still start a chat. */
  }
  return []
}

export function SharedPaThread({
  shareId,
  viewer,
  back,
  toolbar,
}: {
  shareId: string
  viewer?: string
  back?: () => void
  toolbar?: ReactNode
}) {
  const key = "tiro.visitor." + (viewer ? viewer + "." : "") + shareId
  const [history, setHistory] = useState(() => readHistory(key))
  const [draft, setDraft] = useState("")
  const [sending, setSending] = useState("")
  const lock = useRef(false)
  const end = useRef<HTMLDivElement>(null)
  const card = useQuery({
    queryKey: ["shared-pa", shareId],
    queryFn: async () =>
      (await PaSharesService.getPaShare({ path: { share_id: shareId } })).data,
    retry: false,
  })
  const reply = useMutation({
    mutationFn: async (text: string) =>
      (
        await PaSharesService.chatWithSharedPa({
          path: { share_id: shareId },
          body: {
            messages: [...history.slice(-10), { role: "user", content: text }],
          },
        })
      ).data.reply,
  })
  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest" })
  }, [history, sending])
  async function send() {
    const text = draft.trim()
    if (lock.current || !text) return
    lock.current = true
    setSending(text)
    try {
      const assistant = await reply.mutateAsync(text)
      const next: GuestTurn[] = [
        ...history,
        { role: "user", content: text },
        { role: "assistant", content: assistant },
      ].slice(-60) as GuestTurn[]
      setHistory(next)
      setDraft((value) => (value.trim() === text ? "" : value))
      try {
        sessionStorage.setItem(key, JSON.stringify(next))
      } catch {
        /* Current tab still holds the dialog. */
      }
    } catch (error) {
      if (isAxiosError(error) && error.response?.status === 404)
        void card.refetch()
    } finally {
      setSending("")
      lock.current = false
    }
  }

  return (
    <>
      {(!card.data || card.isError) && toolbar}
      {card.isPending && (
        <p className="connection-status" role="status">
          正在打开 PA 名片…
        </p>
      )}
      {card.isError && (
        <div className="guest-unavailable" role="status">
          <h1>这张 PA 名片暂时无法打开</h1>
          <button className="plain" onClick={() => void card.refetch()}>
            重试
          </button>
        </div>
      )}
      {card.data && !card.isError && (
        <>
          <header className="guest-pa-heading">
            {back && (
              <IconButton label="返回社交" onClick={back}>
                <ChevronLeft />
              </IconButton>
            )}
            <span className="badge-art">
              <Cat tone={card.data.tone} />
            </span>
            <h1>{card.data.display_name}的 PA</h1>
          </header>
          {toolbar}
          <section className="ti-scroll guest-pa-feed" aria-label="访客聊天">
            {!history.length && (
              <p className="hello-bubble">
                你好，我是{card.data.display_name}的 PA。你想聊些什么？
              </p>
            )}
            {history.map((turn, index) => (
              <div
                key={index}
                className={"note" + (turn.role === "user" ? " mine" : "")}
              >
                <div>{turn.content}</div>
              </div>
            ))}
            {sending && (
              <div className="note mine">
                <div>{sending}</div>
              </div>
            )}
            {sending && (
              <p className="speaker" role="status">
                正在回复…
              </p>
            )}
            <div ref={end} />
          </section>
          {reply.isError && (
            <p className="connection-status" role="status">
              暂时没收到回复，可以重新发送。
            </p>
          )}
          <div className="thread-compose">
            <Composer
              value={draft}
              change={setDraft}
              send={() => void send()}
              busy={!!sending}
              placeholder="发消息"
              maxLength={1000}
            />
          </div>
        </>
      )}
    </>
  )
}
