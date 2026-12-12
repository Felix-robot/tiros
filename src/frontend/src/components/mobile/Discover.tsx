import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Bell, Bookmark, Flag, Heart, LayoutGrid, MessageCircle, Plus, Search, Send, Share2, Trash2 } from "lucide-react"
import { useState } from "react"
import { ContentModerationService, ContentService, MediaService, NotificationsService, PublicProfilesService, type CommentPublic, type ContentReportCreate, type PostPublic } from "@/client"
import { AuthorizedImage } from "./AuthorizedImage"
import { orderCommentThreads } from "./commentThreads"
import { newMobileId } from "./model"
import { IconButton } from "./Controls"
import { uploadPostImage } from "./mediaClient"
import { postShareUrl } from "./postLink"
import type { Nav } from "./Social"

export function Discover({ owner, openDrawer, go, initialPostId, initialChannelId, initialProfileHandle }: {
  owner: string; openDrawer: () => void; go: Nav; initialPostId?: string; initialChannelId?: string; initialProfileHandle?: string
}) {
  const cache = useQueryClient()
  const [channel, setChannel] = useState<string | null>(initialChannelId ?? null)
  const [channelDirectoryOpen, setChannelDirectoryOpen] = useState(false)
  const [channelSearch, setChannelSearch] = useState("")
  const [joinedChannelsOnly, setJoinedChannelsOnly] = useState(false)
  const [topic, setTopic] = useState<string | null>(null)
  const [body, setBody] = useState("")
  const [draftId, setDraftId] = useState(newMobileId)
  const [images, setImages] = useState<File[]>([])
  const [pendingMediaIds, setPendingMediaIds] = useState<string[]>([])
  const [visibility, setVisibility] = useState<"PUBLIC" | "CONTACTS">("PUBLIC")
  const [compose, setCompose] = useState(false)
  const [openComments, setOpenComments] = useState<string | null>(initialPostId ?? null)
  const [comment, setComment] = useState("")
  const [commentParent, setCommentParent] = useState<string | null>(null)
  const [commentDraftId, setCommentDraftId] = useState(newMobileId)
  const [problem, setProblem] = useState("")
  const [profileHandle, setProfileHandle] = useState<string | null>(initialProfileHandle ?? null)
  const [reportTarget, setReportTarget] = useState<{ kind: "post" | "comment"; id: string } | null>(null)
  const [reason, setReason] = useState<ContentReportCreate["reason_code"]>("SPAM")
  const [reportDetails, setReportDetails] = useState("")
  const [notificationsOpen, setNotificationsOpen] = useState(false)
  const [focusedPost, setFocusedPost] = useState<string | null>(initialPostId ?? null)
  const notifications = useQuery({
    queryKey: ["discover-notifications", owner],
    enabled: notificationsOpen,
    queryFn: async () => (await NotificationsService.listMyNotifications()).data,
  })
  const focused = useQuery({
    queryKey: ["discover-focused-post", focusedPost],
    enabled: !!focusedPost,
    queryFn: async () => (await ContentService.getPost({ path: { post_id: focusedPost! } })).data,
  })
  const publicProfile = useQuery({
    queryKey: ["discover-public-profile", profileHandle],
    enabled: !!profileHandle,
    queryFn: async () => (await PublicProfilesService.profilesGetPublicProfile({ path: { handle: profileHandle! } })).data,
  })
  const profilePosts = useQuery({
    queryKey: ["discover-profile-posts", profileHandle],
    enabled: !!profileHandle,
    queryFn: async () => (await ContentService.profilePosts({ path: { handle: profileHandle! } })).data,
  })
  const profileReplies = useQuery({
    queryKey: ["discover-profile-replies", profileHandle],
    enabled: !!profileHandle && !!publicProfile.data?.reply_history_visible,
    queryFn: async () => (await ContentService.profileReplies({ path: { handle: profileHandle! } })).data,
  })
  const channels = useQuery({
    queryKey: ["discover-channels", owner],
    queryFn: async () => (await ContentService.listChannels()).data,
  })
  const posts = useInfiniteQuery({
    queryKey: ["discover-posts", owner, channel, topic],
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam }) => topic
      ? (await ContentService.topicPosts({ path: { slug: topic }, query: { cursor: pageParam, limit: 20 } })).data
      : (await ContentService.feed({ query: {
        channel_id: channel ?? undefined, cursor: pageParam, limit: 20,
      } })).data,
    getNextPageParam: (page) => page.length === 20 ? page[page.length - 1].id : undefined,
  })
  const comments = useInfiniteQuery({
    queryKey: ["discover-comments", openComments],
    enabled: !!openComments,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam }) => (await ContentService.listComments({
      path: { post_id: openComments! }, query: { cursor: pageParam, limit: 50 },
    })).data,
    getNextPageParam: (page) => page.length === 50 ? page[page.length - 1].id : undefined,
  })
  const refresh = async () => {
    await cache.invalidateQueries({ queryKey: ["discover-posts", owner] })
    await cache.invalidateQueries({ queryKey: ["discover-comments"] })
    await cache.invalidateQueries({ queryKey: ["discover-focused-post"] })
  }
  const publish = useMutation({
    mutationFn: async () => {
      const mediaIds = pendingMediaIds.length === images.length
        ? pendingMediaIds : await Promise.all(images.map(uploadPostImage))
      if (mediaIds.length) setPendingMediaIds(mediaIds)
      const created = (await ContentService.createPost({ body: {
        client_post_id: draftId, body: body.trim(), visibility,
        channel_id: channel ?? undefined,
      } })).data
      if (mediaIds.length) await MediaService.bindPostMedia({
        path: { post_id: created.id }, headers: { "If-Match": String(created.version) },
        body: { media_ids: mediaIds },
      })
    },
    onSuccess: async () => {
      setBody(""); setImages([]); setPendingMediaIds([]); setDraftId(newMobileId())
      setCompose(false); setProblem(""); await refresh()
    },
    onError: () => setProblem("发布失败，请检查图片或频道后重试。已创建的帖子会使用同一草稿编号继续完成。"),
  })
  const reply = useMutation({
    mutationFn: async () => ContentService.createComment({
      path: { post_id: openComments! },
      body: { client_comment_id: commentDraftId, body: comment.trim(), parent_id: commentParent },
    }),
    onSuccess: async () => { setComment(""); setCommentParent(null); setCommentDraftId(newMobileId()); setProblem(""); await refresh() },
    onError: () => setProblem("评论发送失败，请稍后重试。"),
  })
  async function toggleChannel(id: string, joined: boolean) {
    try {
      if (joined) await ContentService.leaveChannel({ path: { channel_id: id } })
      else await ContentService.joinChannel({ path: { channel_id: id } })
      await cache.invalidateQueries({ queryKey: ["discover-channels", owner] })
      setProblem("")
    } catch { setProblem("频道操作失败，请稍后重试。") }
  }
  async function togglePost(post: PostPublic, kind: "like" | "bookmark") {
    try {
      const path = { post_id: post.id }
      if (kind === "like") {
        if (post.liked) await ContentService.unlikePost({ path })
        else await ContentService.likePost({ path })
      } else if (post.bookmarked) await ContentService.unbookmarkPost({ path })
      else await ContentService.bookmarkPost({ path })
      await refresh()
    } catch { setProblem("操作失败，请稍后重试。") }
  }
  async function toggleComment(item: CommentPublic) {
    try {
      if (item.liked) await ContentService.unlikeComment({ path: { comment_id: item.id } })
      else await ContentService.likeComment({ path: { comment_id: item.id } })
      await cache.invalidateQueries({ queryKey: ["discover-comments", openComments] })
      setProblem("")
    } catch { setProblem("评论点赞失败，请稍后重试。") }
  }
  async function sharePost(post: PostPublic) {
    const url = postShareUrl(window.location.origin, post.id)
    try {
      if (navigator.share) await navigator.share({ title: "Tiros 帖子", url })
      else { await navigator.clipboard.writeText(url); setProblem("帖子链接已复制。") }
    } catch (error) {
      if ((error as DOMException).name !== "AbortError") setProblem("分享失败，请重试。")
    }
  }
  async function submitReport() {
    if (!reportTarget) return
    try {
      const body = { reason_code: reason, details: reportDetails.trim() }
      if (reportTarget.kind === "post")
        await ContentModerationService.moderationReportPost({ path: { post_id: reportTarget.id }, body })
      else
        await ContentModerationService.moderationReportComment({ path: { comment_id: reportTarget.id }, body })
      setReportTarget(null)
      setReportDetails("")
      setProblem("举报已提交，等待审核。")
    } catch { setProblem("举报提交失败，请稍后重试。") }
  }
  async function removePost(post: PostPublic) {
    if (!window.confirm("删除这条帖子？删除后其他人将无法再查看。")) return
    try {
      await ContentService.deletePost({ path: { post_id: post.id }, headers: { "If-Match": String(post.version) } })
      if (focusedPost === post.id) {
        if (initialPostId) go("discover", undefined, true)
        else { setFocusedPost(null); setOpenComments(null) }
      }
      await refresh()
      setProblem("")
    } catch { setProblem("删除失败，帖子可能已被修改，请刷新后重试。") }
  }
  function postActions(post: PostPublic) {
    return <div className="discover-actions">
      <button aria-label="点赞" aria-pressed={post.liked} onClick={() => void togglePost(post, "like")}><Heart size={18} /> {post.like_count}</button>
      <button aria-label="评论" onClick={() => {
        setOpenComments(openComments === post.id ? null : post.id)
        setComment(""); setCommentParent(null); setCommentDraftId(newMobileId())
      }}><MessageCircle size={18} /> {post.comment_count}</button>
      <button aria-label="收藏" aria-pressed={post.bookmarked} onClick={() => void togglePost(post, "bookmark")}><Bookmark size={18} /></button>
      <button aria-label="分享帖子" onClick={() => void sharePost(post)}><Share2 size={18} /></button>
      {post.author_id === owner
        ? <button aria-label="删除帖子" onClick={() => void removePost(post)}><Trash2 size={18} /></button>
        : <button aria-label="举报帖子" onClick={() => setReportTarget({ kind: "post", id: post.id })}><Flag size={18} /></button>}
    </div>
  }
  function discussion(post: PostPublic) {
    if (openComments !== post.id) return null
    return <div className="discover-comments">
      {orderCommentThreads(comments.data?.pages.flat() ?? []).map((item) => <p key={item.id} className={item.parent_id ? "discover-comment-reply" : undefined}>
        <b>{item.parent_id ? "↳ " : ""}{item.author_id.slice(0, 8)}：</b>{item.body}
        <button className="discover-comment-like" aria-label="喜欢评论" aria-pressed={item.liked} onClick={() => void toggleComment(item)}><Heart size={13} /> {item.like_count}</button>
        {!item.parent_id && <button className="discover-report-comment" onClick={() => { setCommentParent(item.id); setComment(""); setCommentDraftId(newMobileId()) }}>回复</button>}
        {item.author_id !== owner && <button className="discover-report-comment" onClick={() => setReportTarget({ kind: "comment", id: item.id })}>举报</button>}
      </p>)}
      {comments.isLoading && <small>正在加载评论…</small>}
      {comments.isError && <small>评论加载失败，请重试。</small>}
      {comments.data?.pages[0]?.length === 0 && <small>暂无评论</small>}
      {comments.hasNextPage && <button className="discover-comment-more" disabled={comments.isFetchingNextPage}
        onClick={() => void comments.fetchNextPage()}>{comments.isFetchingNextPage ? "加载中…" : "查看更多评论"}</button>}
      <form onSubmit={(e) => { e.preventDefault(); if (comment.trim()) reply.mutate() }}>
        <input aria-label={commentParent ? "写回复" : "写评论"} value={comment} onChange={(e) => { setComment(e.target.value); setCommentDraftId(newMobileId()) }}
          placeholder={commentParent ? "回复评论…" : "写评论…"} maxLength={3000} />
        {commentParent && <button type="button" aria-label="取消回复" onClick={() => { setCommentParent(null); setComment(""); setCommentDraftId(newMobileId()) }}>取消</button>}
        <button aria-label="发送评论" type="submit" disabled={!comment.trim() || reply.isPending}><Send size={18} /></button>
      </form>
    </div>
  }
  function reportForm() {
    if (!reportTarget) return null
    return <form className="discover-report-form" onSubmit={(e) => { e.preventDefault(); void submitReport() }}>
      <strong>举报{reportTarget.kind === "post" ? "帖子" : "评论"}</strong>
      <select aria-label="举报原因" value={reason} onChange={(e) => setReason(e.target.value as ContentReportCreate["reason_code"])}>
        <option value="SPAM">垃圾信息</option><option value="HARASSMENT">骚扰</option><option value="FRAUD">欺诈</option>
        <option value="ILLEGAL">违法内容</option><option value="OTHER">其他</option>
      </select>
      <textarea aria-label="举报说明" value={reportDetails} onChange={(e) => setReportDetails(e.target.value)} maxLength={2000} placeholder="补充说明（可选）" />
      <div><button type="button" onClick={() => setReportTarget(null)}>取消</button><button type="submit">提交举报</button></div>
    </form>
  }
  if (channelDirectoryOpen) {
    const visibleChannels = (channels.data ?? []).filter((item) =>
      (!joinedChannelsOnly || item.joined) &&
      `${item.name} ${item.description} ${item.category}`.toLocaleLowerCase().includes(channelSearch.trim().toLocaleLowerCase()))
    const categories = [...new Set(visibleChannels.map((item) => item.category))]
    return <section className="discover-view discover-directory">
      <header className="discover-head"><button onClick={() => setChannelDirectoryOpen(false)}>← 返回发现</button><strong>发现频道</strong><span /></header>
      <input aria-label="搜索频道" value={channelSearch} onChange={(e) => setChannelSearch(e.target.value)} placeholder="搜索频道名称或介绍" />
      <div className="discover-directory-tabs">
        <button aria-pressed={!joinedChannelsOnly} onClick={() => setJoinedChannelsOnly(false)}>全部频道</button>
        <button aria-pressed={joinedChannelsOnly} onClick={() => setJoinedChannelsOnly(true)}>已加入</button>
      </div>
      {channels.isLoading && <p className="discover-empty">正在加载频道…</p>}
      {channels.isError && <p className="discover-error">频道加载失败，请重试。</p>}
      {!channels.isLoading && !channels.isError && visibleChannels.length === 0 && <p className="discover-empty">没有符合条件的频道。</p>}
      {categories.map((category) => <section key={category} className="discover-directory-group">
        <h2>{category === "GENERAL" ? "综合" : category}</h2>
        {visibleChannels.filter((item) => item.category === category).map((item) => <article key={item.id} className="discover-directory-card">
          <div><strong>{item.name}</strong><p>{item.description}</p><small>{item.member_count} 人已加入</small></div>
          <div><button onClick={() => { setChannel(item.id); setTopic(null); setChannelDirectoryOpen(false) }}>查看</button>
            <button onClick={() => void toggleChannel(item.id, item.joined)}>{item.joined ? "退出" : "加入"}</button></div>
        </article>)}
      </section>)}
      {problem && <p className="discover-error" role="alert">{problem}</p>}
    </section>
  }
  if (notificationsOpen) return <section className="discover-view discover-notifications">
    <header className="discover-head"><button onClick={() => setNotificationsOpen(false)}>← 返回发现</button><strong>站内通知</strong><span /></header>
    {notifications.isLoading && <p>正在加载通知…</p>}
    {notifications.isError && <p className="discover-error">通知读取失败。</p>}
    {notifications.data?.filter((item) => item.event_type === "post.commented" || item.event_type === "post.replied").map((item) =>
      <button className="discover-notification" key={item.id} onClick={async () => {
        try {
          await NotificationsService.markRead({ path: { notification_id: item.id } })
          setFocusedPost(item.resource_id)
          setOpenComments(item.resource_id)
          setNotificationsOpen(false)
          await cache.invalidateQueries({ queryKey: ["discover-notifications", owner] })
        } catch { setProblem("通知操作失败，请稍后重试。") }
      }}>
        <b>{item.event_type === "post.replied" ? "有人回复了评论" : "有人评论了你的帖子"}</b>
        <small>{item.read_at ? "已读" : "未读"} · {new Date(item.created_at).toLocaleString("zh-CN")}</small>
      </button>)}
    {notifications.data?.filter((item) => item.event_type.startsWith("post.")).length === 0 && <p className="discover-empty">暂无内容通知</p>}
  </section>
  if (focusedPost) return <section className="discover-view">
    <header className="discover-head"><button onClick={() => {
      if (initialPostId) go("discover", undefined, true)
      else { setFocusedPost(null); setOpenComments(null) }
    }}>← 返回发现</button><strong>帖子</strong><span /></header>
    {problem && <p className="discover-error" role="alert">{problem}</p>}
    {focused.isLoading && <p className="discover-empty">正在加载帖子…</p>}
    {focused.isError && <p className="discover-error">帖子已不可访问。</p>}
    {focused.data && <article className="discover-post"><div className="discover-byline">{focused.data.author_name}</div><p>{focused.data.body}</p>
      <div className="discover-images">{focused.data.media.map((item) => <AuthorizedImage key={item.id} id={item.id} alt="帖子图片" />)}</div>
      {postActions(focused.data)}
      {discussion(focused.data)}
    </article>}
    {reportForm()}
  </section>
  if (profileHandle) return <section className="discover-view discover-profile">
    <header className="discover-head"><button onClick={() => initialProfileHandle ? go("discover") : setProfileHandle(null)}>← 返回发现</button><strong>个人主页</strong><span /></header>
    {publicProfile.isLoading && <p>正在加载主页…</p>}
    {publicProfile.isError && <p className="discover-error">主页不可访问。</p>}
    {publicProfile.data && <>
      {publicProfile.data.cover_media_id && <AuthorizedImage id={publicProfile.data.cover_media_id} alt="主页封面" />}
      {publicProfile.data.avatar_media_id && <AuthorizedImage id={publicProfile.data.avatar_media_id} alt="头像" />}
      <h1>{publicProfile.data.display_name}</h1>
      <small>@{publicProfile.data.handle}</small>
      {publicProfile.data.institution && <p>{publicProfile.data.institution} · 自填资料，未经认证</p>}
      <p>{publicProfile.data.bio}</p>
      <div className="public-profile-tags"><div>{publicProfile.data.tags.map((tag) => <span key={tag.id}>{tag.text}</span>)}</div></div>
      <button type="button" className="discover-more" onClick={() => go("person", publicProfile.data!.user_id)}>查看 ta 的三板块和画像</button>
      <h2>帖子</h2>
      {profilePosts.data?.map((post) => <article className="discover-post" key={post.id}><button className="discover-profile-content" onClick={() => { setFocusedPost(post.id); setOpenComments(post.id) }}><p>{post.body}</p><div className="discover-images">{post.media.map((item) => <AuthorizedImage key={item.id} id={item.id} alt="帖子图片" />)}</div><small>{new Date(post.created_at).toLocaleString("zh-CN")}</small></button></article>)}
      {profilePosts.data?.length === 0 && <p className="discover-empty">暂无可见帖子</p>}
      {publicProfile.data.reply_history_visible && <>
        <h2>回复</h2>
        {profileReplies.data?.map((item) => <article className="discover-post" key={item.id}><button className="discover-profile-content" onClick={() => { setFocusedPost(item.post_id); setOpenComments(item.post_id) }}><p>{item.body}</p><small>查看所属帖子与评论</small></button></article>)}
        {profileReplies.data?.length === 0 && <p className="discover-empty">暂无可见回复</p>}
      </>}
    </>}
  </section>
  return (
    <section className="discover-view">
      <header className="discover-head">
        <IconButton label="打开导航" onClick={openDrawer}><MessageCircle /></IconButton>
        <strong>发现</strong>
        <div className="discover-head-actions"><IconButton label="发现频道" onClick={() => setChannelDirectoryOpen(true)}><LayoutGrid /></IconButton><IconButton label="全局搜索" onClick={() => go("global-search")}><Search /></IconButton><IconButton label="内容通知" onClick={() => setNotificationsOpen(true)}><Bell /></IconButton>
        <IconButton label="发布帖子" onClick={() => setCompose(!compose)}><Plus /></IconButton></div>
      </header>
      <div className="discover-channels" aria-label="频道">
        <button className={!channel && !topic ? "selected" : ""} onClick={() => { setChannel(null); setTopic(null) }}>全部</button>
        {channels.data?.map((item) => <button key={item.id} className={channel === item.id ? "selected" : ""}
          onClick={() => { setChannel(item.id); setTopic(null) }}>{item.name}</button>)}
      </div>
      {topic && <div className="discover-channel-info"><span>话题 #{topic}</span><button onClick={() => setTopic(null)}>返回全部</button></div>}
      {channel && channels.data?.find((item) => item.id === channel) && <div className="discover-channel-info">
        <span>{channels.data.find((item) => item.id === channel)?.description}</span>
        <button onClick={() => toggleChannel(channel, !!channels.data?.find((item) => item.id === channel)?.joined)}>
          {channels.data.find((item) => item.id === channel)?.joined ? "退出频道" : "加入频道"}
        </button>
      </div>}
      {compose && <form className="discover-compose" onSubmit={(e) => { e.preventDefault(); if (body.trim()) publish.mutate() }}>
        <textarea value={body} onChange={(e) => setBody(e.target.value)} placeholder="分享想法或寻找伙伴…" maxLength={10000} />
        <label className="discover-file">添加图片（最多 4 张）
          <input type="file" accept="image/png,image/jpeg,image/webp" multiple disabled={publish.isPending}
            onChange={(e) => {
              const selected = Array.from(e.target.files ?? []).slice(0, 4)
              if (selected.some((file) => file.size > 10 * 1024 * 1024)) {
                setProblem("每张图片不得超过 10 MB。")
                return
              }
              setImages(selected); setPendingMediaIds([]); setProblem("")
            }} />
        </label>
        {!!images.length && <small>{images.map((file) => file.name).join("、")}</small>}
        <div><select aria-label="可见范围" value={visibility} onChange={(e) => setVisibility(e.target.value as "PUBLIC" | "CONTACTS")}>
          <option value="PUBLIC">所有人可见</option><option value="CONTACTS">仅联系人可见</option>
        </select><button type="submit" disabled={!body.trim() || publish.isPending}>发布</button></div>
      </form>}
      {problem && <p className="discover-error" role="alert">{problem}</p>}
      {posts.isLoading && <p className="discover-empty">正在加载帖子…</p>}
      {posts.isError && <p className="discover-error">帖子加载失败，请刷新重试。</p>}
      {posts.data?.pages.flat().length === 0 && <p className="discover-empty">这里还没有帖子，来发布第一条吧。</p>}
      <div className="discover-feed">{posts.data?.pages.flat().map((post) => <article className="discover-post" key={post.id}>
        <div className="discover-byline"><span>{post.author_handle
          ? <button onClick={() => setProfileHandle(post.author_handle)}>{post.author_name}</button>
          : post.author_name}</span><small>{new Date(post.created_at).toLocaleString("zh-CN")}</small></div>
        <p>{post.body}</p>
        <div className="discover-images">{post.media.map((item) => <AuthorizedImage key={item.id} id={item.id} alt="帖子图片" />)}</div>
        {!!post.topics.length && <div className="discover-topics">{post.topics.map((slug) =>
          <button key={slug} onClick={() => { setTopic(slug); setChannel(null); setOpenComments(null) }}>#{slug}</button>
        )}</div>}
        {postActions(post)}
        {discussion(post)}
      </article>)}</div>
      {reportForm()}
      {posts.hasNextPage && <button className="discover-more" disabled={posts.isFetchingNextPage} onClick={() => posts.fetchNextPage()}>
        {posts.isFetchingNextPage ? "加载中…" : "查看更多"}
      </button>}
    </section>
  )
}
