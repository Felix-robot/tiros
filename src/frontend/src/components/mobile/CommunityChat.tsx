import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useEffect, useRef, useState } from "react"
import { CommunitiesService, ContactsService, MediaService, MessagingService } from "@/client"
import { Avatar, Composer, Top } from "./Controls"
import { newMobileId } from "./model"
import { inviteCodeFromInput, inviteTokenFromInput } from "./inviteLink"
import { AuthorizedImage } from "./AuthorizedImage"
import { downloadMessageAttachment, uploadMessageAttachment } from "./mediaClient"
import type { Nav } from "./Social"
import { FEATURES } from "./features"

function GroupTirosReply({ owner, roomId, messageId }: { owner: string; roomId: string; messageId: string }) {
  const [notice, setNotice] = useState("")
  const result = useQuery({
    queryKey: ["group-tiros", owner, roomId, messageId],
    queryFn: async () => (await MessagingService.getGroupTirosResult({
      path: { room_id: roomId, message_id: messageId },
    })).data,
    refetchInterval: 15000,
  })
  const add = useMutation({
    mutationFn: async (handle: string) => ContactsService.postContactRequest({ body: { handle } }),
    onSuccess: () => setNotice("联系人申请已发出。"),
    onError: () => setNotice("无法申请，可能已有联系人关系。"),
  })
  return <aside className="community-tiros-reply">
    <strong>Tiros · 群内公开标签</strong>
    {result.isLoading && <p>正在查找…</p>}
    {result.isError && <p>这条推荐已不可用。</p>}
    {result.data && (result.data.candidates.length === 0
      ? <p>暂时没有成员公开匹配的标签。可以换个关键词，或请成员先确认公开标签。</p>
      : <><p>找到 {result.data.total} 位成员，以下结果会随公开资料和权限变化。</p>
        {result.data.candidates.map((candidate) => <div key={candidate.user_id}>
          <span>{candidate.display_name} · @{candidate.handle} · {candidate.matched_tags.join("、")}</span>
          {FEATURES.contactRequests && <button disabled={add.isPending} onClick={() => void add.mutateAsync(candidate.handle)}>申请联系</button>}
        </div>)}</>)}
    {notice && <p role="status">{notice}</p>}
  </aside>
}

export function CommunityList({ owner, go, initialToken = "", onConsumed }: {
  owner: string; go: Nav; initialToken?: string; onConsumed?: () => void
}) {
  const cache = useQueryClient()
  const [token, setToken] = useState(initialToken)
  useEffect(() => { if (initialToken) setToken(initialToken) }, [initialToken])
  const [problem, setProblem] = useState("")
  const [showHidden, setShowHidden] = useState(false)
  function clearInvitation() {
    sessionStorage.removeItem("tiros.pendingInvite")
    sessionStorage.removeItem("tiros.inviteAttempt")
    const url = new URL(window.location.href)
    url.searchParams.delete("invite")
    window.history.replaceState(window.history.state, "", url)
    setToken("")
    onConsumed?.()
  }
  const communities = useQuery({
    queryKey: ["communities", owner],
    queryFn: async () => (await CommunitiesService.getCommunities()).data,
    refetchInterval: 5000,
  })
  const join = useMutation({
    mutationFn: async (input: string) => {
      const raw = inviteTokenFromInput(input)
      if (!raw) throw Error("请输入有效邀请令牌或链接")
      const preview = (await CommunitiesService.getInvitePreview({ path: { token: raw } })).data
      const target = preview.community_id
      if (preview.join_policy === "REQUEST_APPROVAL") {
        await CommunitiesService.postJoinRequest({ path: { token: raw } })
        return { target, pending: true }
      }
      const saved = sessionStorage.getItem("tiros.inviteAttempt")
      const previous = saved ? JSON.parse(saved) as { token: string; key: string } : null
      const key = previous?.token === raw ? previous.key : newMobileId()
      sessionStorage.setItem("tiros.inviteAttempt", JSON.stringify({ token: raw, key }))
      await CommunitiesService.postRedeemInvite({
        path: { token: raw }, headers: { "Idempotency-Key": key },
      })
      return { target, pending: false }
    },
    onSuccess: async ({ target, pending }) => {
      clearInvitation()
      setProblem(pending ? "入群申请已提交，等待管理员审核。" : "已加入群聊。")
      await cache.invalidateQueries({ queryKey: ["communities", owner] })
      if (!pending) go("community-chat", target)
    },
    onError: () => setProblem("邀请无效或已过期，请联系群管理员。"),
  })
  const autoJoin = useRef(false)
  useEffect(() => {
    if (!initialToken) { autoJoin.current = false; return }
    setToken(initialToken)
    if (initialToken && !autoJoin.current) {
      autoJoin.current = true
      join.mutate(initialToken)
    }
  }, [initialToken, join.mutate])
  return (
    <>
      <section className="community-panel" aria-label="我的群聊">
        <div className="community-panel-head">
          <strong>群聊与社区</strong>
          <span className="community-panel-actions">
            <button onClick={() => setShowHidden((value) => !value)}>{showHidden ? "收起隐藏" : "查看隐藏"}</button>
            <button onClick={() => go("community-create")}>创建</button>
          </span>
        </div>
        {communities.isError && <p role="status">群聊加载失败。<button onClick={() => void communities.refetch()}>重试</button></p>}
        {communities.data?.filter((item) => showHidden || !item.my_hidden).sort((a, b) => Number(b.my_pinned) - Number(a.my_pinned)).map((community) => (
          <button className="contact-row" key={community.id}
            onClick={() => go("community-chat", community.id)}>
            <Avatar name={community.name} color={2} />
            <span><b>{community.my_alias || community.name}</b><small>{community.kind === "PROJECT" ? "项目组" : community.kind === "COMMUNITY" ? "社区" : "群聊"} · {community.member_count} 人{(community.my_unread_count ?? 0) > 0 ? ` · ${community.my_unread_count} 条未读` : ""}{community.my_pinned ? " · 已置顶" : ""}{community.my_mute_mode !== "NONE" ? " · 已免打扰" : ""}{community.my_hidden ? " · 已隐藏" : ""}</small></span>
          </button>
        ))}
        <form className="community-join" onSubmit={(event) => {
          event.preventDefault()
          const code = inviteCodeFromInput(token)
          if (code) { setToken(""); go("invite-code", code) }
          else void join.mutateAsync(token)
        }}>
          <input aria-label="邀请码或邀请链接" value={token} onChange={(event) => setToken(event.target.value)} placeholder="输入邀请码，或粘贴邀请链接" />
          <button disabled={join.isPending || !token.trim()}>加入</button>
        </form>
        {token && <button className="plain" onClick={clearInvitation}>取消本次邀请</button>}
        {problem && <p role="status">{problem}</p>}
      </section>
    </>
  )
}

export function CommunityCreatePage({ owner, go, back, initialName = "" }: {
  owner: string; go: Nav; back: () => void; initialName?: string
}) {
  const cache = useQueryClient()
  const [name, setName] = useState(initialName)
  const [kind, setKind] = useState<"GROUP" | "COMMUNITY" | "PROJECT">("GROUP")
  const [approval, setApproval] = useState(false)
  const [problem, setProblem] = useState("")
  const create = useMutation({
    mutationFn: async () => (await CommunitiesService.postCommunity({ body: {
      name: name.trim(), kind, join_policy: approval ? "REQUEST_APPROVAL" : "INVITE_ONLY",
    } })).data,
    onSuccess: async (community) => {
      await cache.invalidateQueries({ queryKey: ["communities", owner] })
      go("community-chat", community.id, true)
    },
    onError: () => setProblem("创建失败，请检查名称后重试。"),
  })
  return <>
    <Top title="创建群聊" back={back} />
    <form className="ti-scroll community-form" onSubmit={(event) => { event.preventDefault(); void create.mutateAsync() }}>
      <label>名称<input required maxLength={255} value={name} onChange={(event) => setName(event.target.value)} /></label>
      {FEATURES.groupKinds && <label>类型<select value={kind} onChange={(event) => setKind(event.target.value as typeof kind)}>
        <option value="GROUP">群聊</option><option value="COMMUNITY">社区</option><option value="PROJECT">项目组</option>
      </select></label>}
      {FEATURES.joinApproval && <label><input type="checkbox" checked={approval} onChange={(event) => setApproval(event.target.checked)} /> 入群需要管理员审核</label>}
      <button className="primary" disabled={create.isPending || !name.trim()}>创建</button>
      {problem && <p role="status">{problem}</p>}
    </form>
  </>
}

export function CommunityChatPage({ owner, id, back, go }: {
  owner: string; id: string; back: () => void; go: Nav
}) {
  const cache = useQueryClient()
  const [draft, setDraft] = useState("")
  const pendingMessage = useRef<{ content: string; id: string } | null>(null)
  const [problem, setProblem] = useState("")
  const joined = cache.getQueryData<string>(["community-join-message", owner, id])
  const [filesOpen, setFilesOpen] = useState(false)
  const fileInput = useRef<HTMLInputElement>(null)
  const pendingAttachment = useRef<{ file: File; clientId: string; mediaId?: string; messageId?: string; version?: number } | null>(null)
  const community = useQuery({
    queryKey: ["community", owner, id],
    queryFn: async () => (await CommunitiesService.getCommunity({ path: { community_id: id } })).data,
  })
  const rooms = useQuery({
    queryKey: ["community-rooms", owner, id],
    queryFn: async () => (await MessagingService.getRooms({ path: { community_id: id } })).data,
  })
  const room = rooms.data?.[0]
  const messages = useQuery({
    queryKey: ["community-messages", owner, room?.id], enabled: !!room,
    queryFn: async () => (await MessagingService.getMessages({ path: { room_id: room!.id }, query: { limit: 100 } })).data,
    refetchInterval: 2500,
  })
  const readCursor = useQuery({
    queryKey: ["community-read-cursor", owner, room?.id], enabled: !!room,
    queryFn: async () => (await MessagingService.readCursor({ path: { room_id: room!.id } })).data,
  })
  const markRead = useMutation({
    mutationFn: async (seq: number) => (await MessagingService.postReadCursor({
      path: { room_id: room!.id }, body: { last_read_seq: seq },
    })).data,
    onSuccess: async () => {
      await cache.invalidateQueries({ queryKey: ["community-read-cursor", owner, room?.id] })
      await cache.invalidateQueries({ queryKey: ["communities", owner] })
    },
  })
  const latestSeq = messages.data?.items[messages.data.items.length - 1]?.seq ?? 0
  useEffect(() => {
    if (!filesOpen && !document.hidden && room && readCursor.data &&
        latestSeq > readCursor.data.last_read_seq && !markRead.isPending) {
      markRead.mutate(latestSeq)
    }
  }, [filesOpen, room, readCursor.data, latestSeq, markRead.isPending, markRead.mutate])
  // Sender names: group nickname or public name from the member directory (never the raw user id).
  const directory = useQuery({
    queryKey: ["community-directory-names", owner, id],
    queryFn: async () => (await CommunitiesService.getCommunityDirectory({ path: { community_id: id }, query: { limit: 100 } })).data,
    staleTime: 60_000,
  })
  const memberNames = new Map((directory.data?.items ?? []).map((item) => [item.user_id, item.display_name || (item.handle ? `@${item.handle}` : "群成员")]))
  const files = useInfiniteQuery({
    queryKey: ["community-files", owner, id], enabled: filesOpen,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam }) => (await MediaService.listCommunityFiles({
      path: { community_id: id }, query: { cursor: pageParam, limit: 30 },
    })).data,
    getNextPageParam: (page) => page.next_cursor ?? undefined,
  })
  const makeRoom = useMutation({
    mutationFn: async () => MessagingService.postRoom({ path: { community_id: id }, body: { name: "群聊", room_type: "GENERAL" } }),
    onSuccess: () => void cache.invalidateQueries({ queryKey: ["community-rooms", owner, id] }),
    onError: () => setProblem("创建聊天室失败，请稍后重试。"),
  })
  const send = useMutation({
    mutationFn: async (content: string) => {
      if (pendingMessage.current?.content !== content)
        pendingMessage.current = { content, id: newMobileId() }
      return MessagingService.postMessage({
        path: { room_id: room!.id },
        body: { content, client_message_id: pendingMessage.current.id },
      })
    },
    onSuccess: async (_, content) => {
      pendingMessage.current = null
      setDraft((value) => value.trim() === content ? "" : value)
      await cache.invalidateQueries({ queryKey: ["community-messages", owner, room?.id] })
      await cache.invalidateQueries({ queryKey: ["community-files", owner, id] })
    },
    onError: () => setProblem(community.data?.allow_tiros === false && /@tiros\b/i.test(draft)
      ? "管理员已关闭群内 @Tiros 找人。" : "发送失败，请重试。"),
  })
  const attach = useMutation({
    mutationFn: async (file: File) => {
      if (pendingAttachment.current?.file !== file)
        pendingAttachment.current = { file, clientId: newMobileId() }
      const pending = pendingAttachment.current
      pending.mediaId ??= await uploadMessageAttachment(file)
      if (!pending.messageId) {
        const sent = (await MessagingService.postMessage({ path: { room_id: room!.id }, body: {
          client_message_id: pending.clientId, content: `附件：${file.name.slice(0, 200)}`,
        } })).data
        pending.messageId = sent.id
        pending.version = sent.version
      }
      await MediaService.bindMessageMedia({ path: { message_id: pending.messageId },
        headers: { "If-Match": String(pending.version) }, body: { media_ids: [pending.mediaId] } })
    },
    onSuccess: async () => {
      pendingAttachment.current = null
      if (fileInput.current) fileInput.current.value = ""
      setProblem("")
      await cache.invalidateQueries({ queryKey: ["community-messages", owner, room?.id] })
    },
    onError: () => setProblem("附件发送失败，可点“重试附件”继续。"),
  })
  const requests = useQuery({
    queryKey: ["community-join-requests", owner, id], enabled: FEATURES.joinApproval && !!community.data && community.data.owner_id === owner,
    queryFn: async () => (await CommunitiesService.getJoinRequests({ path: { community_id: id } })).data,
    refetchInterval: 5000,
  })
  const decide = useMutation({
    mutationFn: async ({ requestId, version, approve }: { requestId: string; version: number; approve: boolean }) => {
      const options = { path: { request_id: requestId }, headers: { "If-Match": String(version) } }
      return approve ? CommunitiesService.postApproveJoinRequest(options) : CommunitiesService.postRejectJoinRequest(options)
    },
    onSuccess: () => void cache.invalidateQueries({ queryKey: ["community-join-requests", owner, id] }),
    onError: () => setProblem("处理申请失败，请刷新后重试。"),
  })
  return <>
    <Top title={community.data?.my_alias || community.data?.name || "群聊"} back={back} right={<><button onClick={() => go("community-members", id)}>成员</button><button onClick={() => go("community-settings", id)}>设置</button>{FEATURES.groupFiles && <button onClick={() => setFilesOpen((value) => !value)}>{filesOpen ? "聊天" : "文件"}</button>}{community.data && <button type="button" onClick={() => go("community-invite", id)}>邀请</button>}</>} />
    <section className="ti-scroll community-chat">
      {FEATURES.groupFiles && filesOpen ? <div className="community-files">
        <h2>群文件</h2>
        {files.isError && <p role="status">文件列表加载失败。<button onClick={() => void files.refetch()}>重试</button></p>}
        {files.data?.pages.flatMap((page) => page.items).map((file) => <button className="community-file-row" key={file.id}
          onClick={() => void downloadMessageAttachment(file.id, file.filename).catch(() => setProblem("附件已失效或无权下载。"))}>
          <span>{file.filename}</span><small>{new Date(file.created_at).toLocaleString("zh-CN")} · {Math.ceil(file.size_bytes / 1024)} KB</small>
        </button>)}
        {files.data?.pages[0]?.items.length === 0 && <p>暂无群文件</p>}
        {files.hasNextPage && <button disabled={files.isFetchingNextPage} onClick={() => void files.fetchNextPage()}>加载更多</button>}
        {problem && <p role="status">{problem}</p>}
      </div> : <>
      {community.isError || rooms.isError ? <p role="status">群聊读取失败。<button onClick={() => { void community.refetch(); void rooms.refetch() }}>重试</button></p> : null}
      {joined && <p className="community-join-note" role="status">{joined}</p>}
      {FEATURES.joinApproval && requests.data?.map((request) => <div className="community-request" key={request.id}>
        <span>用户 {request.user_id.slice(0, 8)} 申请入群</span>
        <button onClick={() => void decide.mutateAsync({ requestId: request.id, version: request.version, approve: true })}>批准</button>
        <button onClick={() => void decide.mutateAsync({ requestId: request.id, version: request.version, approve: false })}>拒绝</button>
      </div>)}
      {!rooms.isLoading && !room && <button className="primary" disabled={makeRoom.isPending} onClick={() => void makeRoom.mutateAsync()}>创建聊天室</button>}
      {messages.data?.items.map((message) => <div key={message.id} className={message.sender_id === owner ? "community-message mine" : "community-message"}>
        {message.sender_id === owner ? <small>我</small>
          : <button type="button" className="community-sender" onClick={() => go("person", message.sender_id)}>{memberNames.get(message.sender_id) ?? "群成员"}</button>}
        <p>{message.content}</p>
        {(message.attachments ?? []).map((attachment) => attachment.mime_type.startsWith("image/")
          ? <div key={attachment.id} className="chat-attachment"><AuthorizedImage id={attachment.id} alt={attachment.filename} /></div>
          : <button key={attachment.id} className="chat-attachment-link" onClick={() => void downloadMessageAttachment(attachment.id, attachment.filename).catch(() => setProblem("附件已失效或无权下载。"))}>下载 {attachment.filename}</button>)}
        {community.data?.allow_tiros && room && /@tiros\b/i.test(message.content) &&
          <GroupTirosReply owner={owner} roomId={room.id} messageId={message.id} />}
      </div>)}
      {problem && <p role="status">{problem}</p>}
      </>}
    </section>
    {room && !filesOpen && <div className="pa-compose"><div className="chat-attach-controls"><label className="attach-pick">添加图片或文件<input ref={fileInput} type="file" accept="image/png,image/jpeg,image/webp,video/mp4,video/webm,application/pdf,text/plain" aria-label="选择群聊附件" disabled={attach.isPending} onChange={(event) => { const file = event.target.files?.[0]; if (file) void attach.mutateAsync(file) }} /></label>{pendingAttachment.current && <button disabled={attach.isPending} onClick={() => void attach.mutateAsync(pendingAttachment.current!.file)}>重试附件</button>}</div><Composer value={draft} change={setDraft} busy={send.isPending}
      send={() => { if (draft.trim()) void send.mutateAsync(draft.trim()) }}
      placeholder={community.data?.allow_tiros ? "发送群消息，输入 @Tiros 找人" : "发送群消息"} /></div>}
  </>
}
