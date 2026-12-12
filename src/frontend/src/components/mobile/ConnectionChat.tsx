import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { useRef, useState } from "react"
import { MarketplaceService } from "@/client"
import { CandidateChatChoices, useCandidateChat } from "./CandidatePaChat"
import { ChatHistory } from "./ChatHistory"
import { Avatar, Composer, Top } from "./Controls"
import { newMobileId } from "./model"
import type { Nav } from "./Social"

function messageTime(value: string) {
  return Date.parse(/Z$|[+-]\d\d:\d\d$/.test(value) ? value : value + "Z")
}

export function ConnectionList({
  owner,
  open,
}: {
  owner: string
  open: (id: string) => void
}) {
  const chats = useQuery({
    queryKey: ["connection-chats", owner],
    queryFn: async () => (await MarketplaceService.listConnectionChats()).data,
    refetchInterval: 2500,
  })
  return chats.data?.map((chat) => (
    <div className="contact-entry" key={chat.id}>
      <button className="contact-row" onClick={() => open(chat.id)}>
        <Avatar name={chat.title} color={1} />
        <span>
          <b>{chat.title}</b>
          <small>{chat.latest_message}</small>
        </span>
        <time>
          {new Date(messageTime(chat.updated_at)).toLocaleTimeString("zh-CN", {
            hour: "2-digit",
            minute: "2-digit",
          })}
        </time>
      </button>
    </div>
  ))
}

export function ConnectionChat({
  owner,
  id,
  newChat,
  tone,
  go,
  back,
  voice,
}: {
  owner: string
  id: string
  newChat: boolean
  tone: number
  go: Nav
  back: () => void
  voice: (put: (text: string) => void) => void
}) {
  const cache = useQueryClient()
  const [draft, setDraft] = useState("")
  const retry = useRef<{ body: string; id: string } | null>(null)
  const submitting = useRef(false)
  const origin = useCandidateChat(owner, id, newChat)
  const connectionId = newChat ? origin.data?.connection_id : id
  const thread = useInfiniteQuery({
    queryKey: ["connection-chat", owner, connectionId],
    enabled: !!connectionId,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam }) =>
      (
        await MarketplaceService.listConnectionMessages({
          path: { connection_id: connectionId! },
          query: { before: pageParam },
        })
      ).data,
    getPreviousPageParam: (first) => first.older_than ?? undefined,
    getNextPageParam: () => undefined,
    refetchInterval: 2500,
  })
  const current = thread.data?.pages[thread.data.pages.length - 1]
  const title = current?.title ?? origin.data?.title
  const candidateId = newChat
    ? id
    : current?.requester_id === owner
      ? current?.candidate_id
      : undefined
  const canSend = connectionId
    ? current?.status === "ACCEPTED" ||
      (current?.status === "PENDING" && current.requester_id !== owner)
    : origin.data?.can_invite === true
  const send = useMutation({
    mutationFn: async (body: string) => {
      if (connectionId) {
        if (retry.current?.body !== body)
          retry.current = { body, id: newMobileId() }
        await MarketplaceService.postConnectionMessage({
          path: { connection_id: connectionId },
          body: { body, client_message_id: retry.current.id },
        })
        return connectionId
      }
      if (!origin.data) throw Error("Candidate unavailable")
      const { data } = await MarketplaceService.postConnection({
        headers: { "Idempotency-Key": "pa-chat:" + id },
        body: {
          request_id: origin.data.request_id,
          match_run_id: origin.data.match_run_id,
          candidate_id: id,
          initial_message: body,
        },
      })
      return data.id
    },
    onSuccess: async (savedId, body) => {
      retry.current = null
      setDraft((value) => (value.trim() === body ? "" : value))
      if (newChat) go("connection-chat", savedId, true)
      await Promise.all([
        cache.invalidateQueries({
          queryKey: ["connection-chat", owner, savedId],
        }),
        cache.invalidateQueries({ queryKey: ["candidate-chat", owner] }),
        cache.invalidateQueries({ queryKey: ["connection-chats", owner] }),
      ])
    },
  })
  if (!title || (connectionId && !current))
    return (
      <>
        <Top title="聊天" back={back} />
        {origin.isError || thread.isError ? (
          <p className="connection-status" role="status">
            聊天加载失败。
            <button
              className="plain"
              onClick={() =>
                void (connectionId ? thread.refetch() : origin.refetch())
              }
            >
              重试
            </button>
          </p>
        ) : (
          <p className="connection-status" role="status">
            正在打开聊天…
          </p>
        )}
      </>
    )
  const notes =
    thread.data?.pages.flatMap((page) =>
      page.messages.map((message) => ({
        id: message.id,
        body: message.body,
        time: messageTime(message.created_at),
        mine: message.sender_id === owner,
      })),
    ) ?? []
  return (
    <>
      <ChatHistory
        child={false}
        person={{ id: connectionId ?? id, name: title, color: 1, notes }}
        people={[]}
        tone={tone}
        searching={false}
        back={back}
        openPa={() => go("pa")}
        closeSearch={() => {}}
        loadOlder={
          thread.hasPreviousPage
            ? async () => {
                await thread.fetchPreviousPage({ throwOnError: true })
              }
            : undefined
        }
        loadingOlder={thread.isFetchingPreviousPage}
        toolbar={
          candidateId && (
            <CandidateChatChoices
              active="person"
              openPa={() => go("candidate-pa-chat", candidateId, true)}
            />
          )
        }
      />
      {current?.status === "PENDING" && (
        <p className="connection-status">
          {current.requester_id === owner
            ? "对方回复后，可以继续聊天。"
            : "回复即可开始聊天。"}
        </p>
      )}
      {current?.status === "DECLINED" && (
        <p className="connection-status">对方已婉拒这次聊天。</p>
      )}
      {newChat && !connectionId && origin.data && !origin.data.can_invite && (
        <p className="connection-status">需求已暂停或候选条件已变化，暂不能发送新邀请。</p>
      )}
      {send.isError && (
        <p className="connection-status" role="status">
          消息发送失败，请重试。
        </p>
      )}
      {canSend && (
        <div className="thread-compose">
          <Composer
            value={draft}
            change={setDraft}
            busy={send.isPending}
            placeholder="写消息…"
            onVoice={() => voice(setDraft)}
            send={() => {
              if (submitting.current || !draft.trim()) return
              submitting.current = true
              void send
                .mutateAsync(draft.trim())
                .catch(() => {})
                .finally(() => {
                  submitting.current = false
                })
            }}
          />
        </div>
      )}
    </>
  )
}
