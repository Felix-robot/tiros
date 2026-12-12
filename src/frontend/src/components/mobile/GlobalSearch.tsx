import { useInfiniteQuery, useMutation, useQuery } from "@tanstack/react-query"
import { useDeferredValue, useState } from "react"
import { ContactsService, MessagingService, PublicProfilesService, SearchService, type SearchItem, type SearchPage } from "@/client"
import { AuthorizedImage } from "./AuthorizedImage"
import { Top } from "./Controls"
import { downloadMessageAttachment } from "./mediaClient"
import type { Nav } from "./Social"
import { FEATURES } from "./features"

type Category = SearchPage["category"]
const categories: { id: Category; label: string }[] = [
  { id: "ALL", label: "全部" }, { id: "PEOPLE", label: "找人" },
  { id: "COMMUNITIES", label: "群聊" }, { id: "CHANNELS", label: "频道" },
  { id: "POSTS", label: "帖子" }, { id: "MESSAGES", label: "聊天" },
  { id: "FILES", label: "文件" },
]
const labelFor = (kind: Category) => categories.find((item) => item.id === kind)?.label ?? kind

export function GlobalSearch({ owner, back, go }: { owner: string; back: () => void; go: Nav }) {
  const [query, setQuery] = useState("")
  const [category, setCategory] = useState<Category>("ALL")
  const [profileHandle, setProfileHandle] = useState<string | null>(null)
  const [problem, setProblem] = useState("")
  const deferred = useDeferredValue(query.trim())
  const search = useInfiniteQuery({
    queryKey: ["global-search", owner, deferred, category],
    enabled: deferred.length >= 2,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam }) => (await SearchService.searchAll({
      query: { q: deferred, category, cursor: pageParam, limit: 20 },
    })).data,
    getNextPageParam: (page) => page.next_cursor ?? undefined,
  })
  const profile = useQuery({
    queryKey: ["global-search-profile", profileHandle], enabled: !!profileHandle,
    queryFn: async () => (await PublicProfilesService.profilesGetPublicProfile({
      path: { handle: profileHandle! },
    })).data,
  })
  const addContact = useMutation({
    mutationFn: async () => ContactsService.postContactRequest({ body: { handle: profileHandle! } }),
    onSuccess: () => setProblem("联系人申请已发出，等待对方确认。"),
    onError: () => setProblem("无法发送申请；可能已申请、已添加或被对方屏蔽。"),
  })
  async function open(item: SearchItem) {
    setProblem("")
    if (item.kind === "PEOPLE" && item.handle) { setProfileHandle(item.handle); return }
    if (item.kind === "COMMUNITIES") { go("community-chat", item.id); return }
    if (item.kind === "CHANNELS") { go("discover-channel", item.id); return }
    if (item.kind === "POSTS") { go("discover-post", item.id); return }
    if (item.kind === "FILES") {
      try { await downloadMessageAttachment(item.id, item.title) }
      catch { setProblem("文件已失效或无权下载。") }
      return
    }
    if (item.kind === "MESSAGES") {
      if (item.target_kind === "COMMUNITY" && item.target_id) { go("community-chat", item.target_id); return }
      if (item.target_kind === "CONVERSATION" && item.target_id) {
        try {
          const contacts = (await ContactsService.getContacts()).data
          const contact = contacts.find((row) => row.conversation_id === item.target_id)
          if (contact) { go("contact-chat", contact.id); return }
          const conversations = (await MessagingService.getConversations()).data
          const conversation = conversations.find((row) => row.id === item.target_id)
          if (conversation?.connection_id) { go("connection-chat", conversation.connection_id); return }
        } catch { /* The relationship may have changed since the search. */ }
      }
      go("social")
    }
  }
  if (profileHandle) return <>
    <Top title="公开主页" back={() => { setProfileHandle(null); setProblem("") }} />
    <section className="ti-scroll global-search-profile">
      {profile.isLoading && <p>正在加载公开主页…</p>}
      {profile.isError && <p role="status">主页已不可访问。</p>}
      {profile.data?.cover_media_id && <AuthorizedImage id={profile.data.cover_media_id} alt="主页封面" />}
      {profile.data?.avatar_media_id && <AuthorizedImage id={profile.data.avatar_media_id} alt="头像" />}
      {profile.data && <>
        <h1>{profile.data.display_name}</h1><p>@{profile.data.handle}</p>
        {profile.data.institution && <p>{profile.data.institution} · 自填资料，未经认证</p>}
        <p>{profile.data.bio}</p>
        <div className="global-search-tags">{profile.data.tags.map((tag) => <span key={tag.id}>{tag.text}</span>)}</div>
        <button type="button" className="plain" onClick={() => go("person", profile.data!.user_id)}>查看 ta 的三板块和画像</button>
        {FEATURES.contactRequests && profile.data.user_id !== owner && <button className="primary" disabled={addContact.isPending}
          onClick={() => void addContact.mutateAsync()}>申请添加联系人</button>}
      </>}
      {problem && <p role="status">{problem}</p>}
    </section>
  </>
  const items = search.data?.pages.flatMap((page) => page.items) ?? []
  return <>
    <Top title="搜索" back={back} />
    <section className="ti-scroll global-search">
      <input autoFocus aria-label="搜索人、群聊、频道、帖子、聊天或文件" value={query}
        onChange={(event) => setQuery(event.target.value)} placeholder="搜索人、群聊、帖子、聊天或文件" />
      <div className="global-search-tabs" role="tablist">{categories.map((entry) => <button key={entry.id}
        role="tab" aria-selected={category === entry.id} onClick={() => setCategory(entry.id)}>{entry.label}</button>)}</div>
      {deferred.length < 2 && <p>输入至少两个字开始搜索</p>}
      {search.isLoading && <p>正在搜索…</p>}
      {search.isError && <p role="status">搜索失败。<button onClick={() => void search.refetch()}>重试</button></p>}
      {deferred.length >= 2 && !search.isLoading && !search.isError && items.length === 0 && <p>没有可访问的结果</p>}
      {items.map((item, index) => <div key={`${item.kind}-${item.id}`}>
        {category === "ALL" && (index === 0 || items[index - 1]?.kind !== item.kind) && <h2>{labelFor(item.kind)}</h2>}
        <button className="global-search-row" onClick={() => void open(item)}>
          <strong>{item.title}</strong><small>{item.reason}</small>
          {item.excerpt && item.excerpt !== item.title && <span>{item.excerpt}</span>}
        </button>
      </div>)}
      {search.hasNextPage && <button className="global-search-more" disabled={search.isFetchingNextPage}
        onClick={() => void search.fetchNextPage()}>加载更多</button>}
      {problem && <p role="status">{problem}</p>}
    </section>
  </>
}
