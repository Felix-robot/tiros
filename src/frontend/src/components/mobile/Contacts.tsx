import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useEffect, useRef, useState } from "react"
import { ContactsService, MediaService, MessagingService, PublicProfilesService } from "@/client"
import { Avatar, Composer, Top } from "./Controls"
import { newMobileId } from "./model"
import { AuthorizedImage } from "./AuthorizedImage"
import { downloadMessageAttachment, uploadMessageAttachment } from "./mediaClient"
import type { Nav } from "./Social"
import { FEATURES } from "./features"

export function ContactList({ owner, go }: { owner: string; go: Nav }) {
  const cache = useQueryClient()
  const [problem, setProblem] = useState("")
  const contacts = useQuery({
    queryKey: ["contacts", owner],
    queryFn: async () => (await ContactsService.getContacts()).data,
    refetchInterval: 5000,
  })
  const conversations = useQuery({
    queryKey: ["direct-conversations", owner],
    queryFn: async () => (await MessagingService.getConversations()).data,
    refetchInterval: 5000,
  })
  const decide = useMutation({
    mutationFn: async ({ id, version, accept }: { id: string; version: number; accept: boolean }) => {
      const options = { path: { contact_id: id }, headers: { "If-Match": String(version) } }
      return accept ? ContactsService.postAcceptContact(options) : ContactsService.postDeclineContact(options)
    },
    onSuccess: () => void cache.invalidateQueries({ queryKey: ["contacts", owner] }),
    onError: () => setProblem("处理联系人申请失败，请刷新后重试。"),
  })
  return <section className="community-panel" aria-label="联系人">
    <div className="community-panel-head"><strong>通讯录</strong>{FEATURES.contactRequests && <button onClick={() => go("contact-search")}>添加联系人</button>}</div>
    {contacts.isError && <p role="status">联系人读取失败。<button onClick={() => void contacts.refetch()}>重试</button></p>}
    {contacts.data?.filter((item) => item.status === "PENDING" && item.recipient_id === owner)
      .map((item) => <div className="community-request" key={item.id}>
        <Avatar name={item.peer_name} color={1} />
        <span>{item.peer_name} 申请添加你</span>
        <button disabled={decide.isPending} onClick={() => void decide.mutateAsync({ id: item.id, version: item.version, accept: true })}>接受</button>
        <button disabled={decide.isPending} onClick={() => void decide.mutateAsync({ id: item.id, version: item.version, accept: false })}>拒绝</button>
      </div>)}
    {contacts.data?.filter((item) => item.status === "PENDING" && item.requester_id === owner)
      .map((item) => <p key={item.id}>{item.peer_name} · 等待对方接受</p>)}
    {contacts.data?.filter((item) => item.status === "ACCEPTED")
      .map((item) => <button className="contact-row" key={item.id} onClick={() => go("contact-chat", item.id)}>
        <Avatar name={item.peer_name} color={1} />
        <span><b>{item.peer_name}</b><small>@{item.peer_handle}{(conversations.data?.find(
          (conversation) => conversation.id === item.conversation_id)?.unread_count ?? 0) > 0
          ? ` · ${conversations.data?.find((conversation) => conversation.id === item.conversation_id)?.unread_count} 条未读` : ""}</small></span>
      </button>)}
    {problem && <p role="status">{problem}</p>}
  </section>
}

export function ContactSearchPage({ owner, back }: { owner: string; back: () => void }) {
  const cache = useQueryClient()
  const [query, setQuery] = useState("")
  const [problem, setProblem] = useState("")
  const search = useQuery({
    queryKey: ["contact-search", owner, query.trim()],
    enabled: query.trim().length >= 2,
    queryFn: async () => (await PublicProfilesService.profilesSearchPeople({
      query: { q: query.trim(), limit: 20 },
    })).data,
  })
  const add = useMutation({
    mutationFn: async (handle: string) => (await ContactsService.postContactRequest({ body: { handle } })).data,
    onSuccess: async () => {
      setProblem("申请已发出，等待对方接受。")
      await cache.invalidateQueries({ queryKey: ["contacts", owner] })
    },
    onError: () => setProblem("无法发出申请。请确认对方的公开 handle，或检查是否已有申请。"),
  })
  return <>
    <Top title="添加联系人" back={back} />
    <section className="ti-scroll community-form">
      <label>搜索公开姓名或输入准确 handle<input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="例如 alice" /></label>
      {search.data?.filter((person) => person.user_id !== owner).map((person) => <div className="community-request" key={person.user_id}>
        <Avatar name={person.display_name} color={1} />
        <span>{person.display_name} @{person.handle}</span>
        <button disabled={add.isPending} onClick={() => void add.mutateAsync(person.handle)}>申请</button>
      </div>)}
      {query.trim().length >= 3 && <button disabled={add.isPending} onClick={() => void add.mutateAsync(query.trim().replace(/^@/, ""))}>按 handle 申请</button>}
      {search.isError && <p role="status">搜索失败，请重试。</p>}
      {problem && <p role="status">{problem}</p>}
    </section>
  </>
}

export function ContactChatPage({ owner, id, back, go }: { owner: string; id: string; back: () => void; go: Nav }) {
  const cache = useQueryClient()
  const [draft, setDraft] = useState("")
  const [problem, setProblem] = useState("")
  const pending = useRef<{ body: string; id: string } | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const pendingAttachment = useRef<{ file: File; clientId: string; mediaId?: string; messageId?: string; version?: number } | null>(null)
  const contacts = useQuery({
    queryKey: ["contacts", owner],
    queryFn: async () => (await ContactsService.getContacts()).data,
    refetchInterval: 5000,
  })
  const contact = contacts.data?.find((item) => item.id === id && item.status === "ACCEPTED")
  const conversationId = contact?.conversation_id
  const messages = useQuery({
    queryKey: ["contact-messages", owner, conversationId], enabled: !!conversationId,
    queryFn: async () => (await MessagingService.getDirectMessages({
      path: { conversation_id: conversationId! }, query: { limit: 100 },
    })).data,
    refetchInterval: 2500,
  })
  const readCursor = useQuery({
    queryKey: ["direct-read-cursor", owner, conversationId], enabled: !!conversationId,
    queryFn: async () => (await MessagingService.getConversationReadCursor({
      path: { conversation_id: conversationId! },
    })).data,
  })
  const markRead = useMutation({
    mutationFn: async (seq: number) => (await MessagingService.postConversationReadCursor({
      path: { conversation_id: conversationId! }, body: { last_read_seq: seq },
    })).data,
    onSuccess: async () => {
      await cache.invalidateQueries({ queryKey: ["direct-read-cursor", owner, conversationId] })
      await cache.invalidateQueries({ queryKey: ["direct-conversations", owner] })
    },
  })
  const latestSeq = messages.data?.[messages.data.length - 1]?.seq ?? 0
  useEffect(() => {
    if (conversationId && !document.hidden && readCursor.data &&
        latestSeq > readCursor.data.last_read_seq && !markRead.isPending) {
      markRead.mutate(latestSeq)
    }
  }, [conversationId, readCursor.data, latestSeq, markRead.isPending, markRead.mutate])
  const send = useMutation({
    mutationFn: async (body: string) => {
      if (pending.current?.body !== body) pending.current = { body, id: newMobileId() }
      return MessagingService.postDirectMessage({
        path: { conversation_id: conversationId! },
        body: { content: body, client_message_id: pending.current.id },
      })
    },
    onSuccess: async (_, body) => {
      pending.current = null
      setDraft((value) => value.trim() === body ? "" : value)
      await cache.invalidateQueries({ queryKey: ["contact-messages", owner, conversationId] })
    },
    onError: () => setProblem("消息发送失败，请重试。"),
  })
  const remove = useMutation({
    mutationFn: async () => ContactsService.deleteContact({
      path: { contact_id: id }, headers: { "If-Match": String(contact!.version) },
    }),
    onSuccess: async () => { await cache.invalidateQueries({ queryKey: ["contacts", owner] }); back() },
    onError: () => setProblem("移除联系人失败，请刷新后重试。"),
  })
  const attach = useMutation({
    mutationFn: async (file: File) => {
      if (pendingAttachment.current?.file !== file)
        pendingAttachment.current = { file, clientId: newMobileId() }
      const pendingFile = pendingAttachment.current
      pendingFile.mediaId ??= await uploadMessageAttachment(file)
      if (!pendingFile.messageId) {
        const sent = (await MessagingService.postDirectMessage({
          path: { conversation_id: conversationId! },
          body: { client_message_id: pendingFile.clientId, content: `附件：${file.name.slice(0, 200)}` },
        })).data
        pendingFile.messageId = sent.id
        pendingFile.version = sent.version
      }
      await MediaService.bindMessageMedia({ path: { message_id: pendingFile.messageId },
        headers: { "If-Match": String(pendingFile.version) }, body: { media_ids: [pendingFile.mediaId] } })
    },
    onSuccess: async () => {
      pendingAttachment.current = null
      if (fileInput.current) fileInput.current.value = ""
      setProblem("")
      await cache.invalidateQueries({ queryKey: ["contact-messages", owner, conversationId] })
    },
    onError: () => setProblem("附件发送失败，可点“重试附件”继续。"),
  })
  return <>
    <Top title={contact?.peer_name ?? "联系人"} back={back} right={contact && <><button type="button" onClick={() => go("person", contact.peer_id)}>主页</button><button onClick={() => void remove.mutateAsync()}>移除</button></>} />
    <section className="ti-scroll community-chat">
      {!contacts.isLoading && !contact && <p role="status">联系人不存在或连接已失效。</p>}
      {messages.isError && <p role="status">消息加载失败。<button onClick={() => void messages.refetch()}>重试</button></p>}
      {messages.data?.map((message) => <div key={message.id} className={message.sender_id === owner ? "community-message mine" : "community-message"}>
        <small>{message.sender_id === owner ? "我" : contact?.peer_name}</small><p>{message.content}</p>
        {(message.attachments ?? []).map((attachment) => attachment.mime_type.startsWith("image/")
          ? <div key={attachment.id} className="chat-attachment"><AuthorizedImage id={attachment.id} alt={attachment.filename} /></div>
          : <button key={attachment.id} className="chat-attachment-link" onClick={() => void downloadMessageAttachment(attachment.id, attachment.filename).catch(() => setProblem("附件已失效或无权下载。"))}>下载 {attachment.filename}</button>)}
      </div>)}
      {problem && <p role="status">{problem}</p>}
    </section>
    {conversationId && <div className="pa-compose"><div className="chat-attach-controls"><label className="attach-pick">添加图片或文件<input ref={fileInput} type="file" accept="image/png,image/jpeg,image/webp,video/mp4,video/webm,application/pdf,text/plain" aria-label="选择私信附件" disabled={attach.isPending} onChange={(event) => { const file = event.target.files?.[0]; if (file) void attach.mutateAsync(file) }} /></label>{pendingAttachment.current && <button disabled={attach.isPending} onClick={() => void attach.mutateAsync(pendingAttachment.current!.file)}>重试附件</button>}</div><Composer value={draft} change={setDraft} busy={send.isPending}
      send={() => { if (draft.trim()) void send.mutateAsync(draft.trim()) }} placeholder="发送私信" /></div>}
  </>
}
