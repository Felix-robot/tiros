import { useDrawerGesture } from "./useDrawerGesture"
import { morphContact, stopContactMotion } from "./contactMotion"
import { Dock, DrawerNav } from "./Navigation"
import { spaceIntent, spaceNameFromPrompt } from "./conversation"
import {
  ArrowUpRight,
  Bell,
  CircleUserRound,
  History,
  Plus,
  SlidersHorizontal,
  Trash2,
  X,
} from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { flushSync } from "react-dom"
import useAuth from "@/hooks/useAuth"
import { useTheme, type Theme } from "@/components/theme-provider"
import { PaBadge, Composer, IconButton, Sheet, Top } from "./Controls"
import { clearLocalPreview, initialPocket, loadPocket, localPreviewBytes, type Pocket } from "./model"
import { MatchResults } from "./MatchResults"
import { PendingRun } from "./PendingRun"
import { Marketplace } from "./Marketplace"
import { Discover } from "./Discover"
import { GlobalSearch } from "./GlobalSearch"
import { NotificationCenter } from "./NotificationCenter"
import { AgentDataPermissions } from "./AgentDataPermissions"
import { Profile } from "./Profile"
import { postIdFromSearch } from "./postLink"
import { profileHandleFromSearch } from "./profileLink"
import { inviteCodeFromSearch } from "./inviteLink"
import { ResearchCard } from "./ResearchCard"
import { retryPrompt } from "./researchReport"
import type { WebResearchCard } from "@/client"
import { PrivacySettings } from "./PrivacySettings"
import { Social, type Page } from "./Social"
import { usePersonalAgent } from "./usePersonalAgent"
import { needsRunStatus } from "./agentRunView"
import { accentKey, accents, readAccent, type Accent } from "./appearance"
import "./mobile.css"
import { ChatText } from "./ChatText"

type Dictation = {
  lang: string
  start: () => void
  abort: () => void
  onresult:
    | ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void)
    | null
  onerror: (() => void) | null
  onend: (() => void) | null
}
function initialPage(): Page {
  const joinCode = inviteCodeFromSearch(window.location.search)
    ?? inviteCodeFromSearch(`?join=${sessionStorage.getItem("tiros.pendingInviteCode") ?? ""}`)
  if (joinCode) {
    if (!inviteCodeFromSearch(window.location.search)) {
      const url = new URL(window.location.href)
      url.searchParams.set("join", joinCode)
      history.replaceState(history.state, "", url)
    }
    sessionStorage.removeItem("tiros.pendingInviteCode")
    return { name: "invite-code", id: joinCode }
  }
  if (new URLSearchParams(window.location.search).has("invite") || sessionStorage.getItem("tiros.pendingInvite"))
    return { name: "social" }
  const postId = postIdFromSearch(window.location.search) ?? postIdFromSearch(`?post=${sessionStorage.getItem("tiros.pendingPost") ?? ""}`)
  if (postId) {
    if (!postIdFromSearch(window.location.search)) {
      const url = new URL(window.location.href)
      url.searchParams.set("post", postId)
      history.replaceState(history.state, "", url)
    }
    sessionStorage.removeItem("tiros.pendingPost")
    return { name: "discover-post", id: postId }
  }
  const profileHandle = profileHandleFromSearch(window.location.search)
    ?? profileHandleFromSearch(`?profile=${sessionStorage.getItem("tiros.pendingProfile") ?? ""}`)
  if (profileHandle) {
    if (!profileHandleFromSearch(window.location.search)) {
      const url = new URL(window.location.href)
      url.searchParams.set("profile", profileHandle)
      history.replaceState(history.state, "", url)
    }
    sessionStorage.removeItem("tiros.pendingProfile")
    return { name: "discover-profile", id: profileHandle }
  }
  const saved = window.history.state?.tiroPage
  return !saved || saved.name === "spaces" ? { name: "pa" } : saved
}

// Plain HTTP on a phone can lack View Transitions. Animate the same portrait
// between its two measured positions while React switches the screen.
function changePage(commit: () => void, animate: boolean, target: string) {
  stopContactMotion()
  if (!animate || matchMedia("(prefers-reduced-motion: reduce)").matches) {
    commit()
    return
  }
  if (morphContact(commit, target)) return
  if (document.startViewTransition) {
    document.startViewTransition(() => flushSync(commit))
    return
  }
  const selector = ".badge-art,.profile-portrait"
  const from = document.querySelector<HTMLElement>(selector)
  const rect = from?.getBoundingClientRect()
  const ghost = from?.cloneNode(true) as HTMLElement | undefined
  flushSync(commit)
  const to = document.querySelector<HTMLElement>(selector)
  if (!rect || !to || !ghost || !to.animate) return
  const dest = to.getBoundingClientRect()
  if (Math.abs(rect.width - dest.width) < 1 && Math.abs(rect.x - dest.x) < 1)
    return
  Object.assign(ghost.style, {
    position: "fixed",
    left: rect.x + "px",
    top: rect.y + "px",
    width: rect.width + "px",
    height: rect.height + "px",
    margin: "0",
    transformOrigin: "top left",
    pointerEvents: "none",
    zIndex: "20",
  })
  ghost.setAttribute("aria-hidden", "true")
  document.body.append(ghost)
  const reveal = to.animate(
    [{ opacity: 0, offset: 0 }, { opacity: 0, offset: 0.82 }, { opacity: 1 }],
    { duration: 320 },
  )
  const motion = ghost.animate(
    [
      { transform: "none" },
      {
        transform:
          "translate(" +
          (dest.x - rect.x) +
          "px," +
          (dest.y - rect.y) +
          "px) scale(" +
          dest.width / rect.width +
          "," +
          dest.height / rect.height +
          ")",
      },
    ],
    { duration: 320, easing: "cubic-bezier(.22,.8,.22,1)" },
  )
  motion.finished
    .finally(() => {
      ghost.remove()
      reveal.cancel()
    })
    .catch(() => {})
}

export function MobileApp() {
  const { user } = useAuth()
  if (!user) return <main className="ti-app ti-loading">正在连接 Tiros…</main>
  return (
    <PocketApp
      key={user.id}
      owner={user.id}
      account={user.full_name || user.email}
    />
  )
}
function PocketApp({ owner, account }: { owner: string; account: string }) {
  const { theme, setTheme } = useTheme()
  const [pocket, setPocket] = useState(() => loadPocket(owner))
  const [accent, setAccent] = useState<Accent>(() => readAccent(owner, localStorage))
  const [route, setPage] = useState<Page>(initialPage)
  const page =
    route.name === "space" &&
    !pocket.spaces.some((space) => space.id === route.id)
      ? { name: "pa" }
      : route
  const [drawer, setDrawer] = useState(false)
  const [draft, setDraft] = useState("")
  const [communityDraftName, setCommunityDraftName] = useState("")
  const [deleteSpaceId, setDeleteSpaceId] = useState("")
  const paInput = useRef<HTMLInputElement>(null)
  const [notice, setNotice] = useState("")
  const [listening, setListening] = useState(false)
  const rec = useRef<Dictation | null>(null)
  const [storageError, setStorageError] = useState(false)
  const [clearingLocal, setClearingLocal] = useState(false)
  const localBytes = (() => {
    try { return localPreviewBytes(localStorage) } catch { return null }
  })()
  const [sessionsOpen, setSessionsOpen] = useState(false)
  const feed = usePersonalAgent(owner)
  const end = useRef<HTMLDivElement>(null)
  const time = new Date()
  const greeting =
    time.getHours() < 6
      ? "夜深了"
      : time.getHours() < 12
        ? "早上好"
        : time.getHours() < 18
          ? "下午好"
          : "晚上好"
  const socialChat =
    page.name === "candidate-chat" ||
    page.name === "candidate-pa-chat" ||
    page.name === "connection-chat"
  const active = socialChat
    ? "social"
    : page.name === "discover-post" || page.name === "discover-channel" || page.name === "discover-profile"
      ? "discover"
    : page.name === "space"
      ? (page.id ?? "")
      : page.name
  const isRoot = ["pa", "discover", "market", "social", "space"].includes(page.name)
  useDrawerGesture(isRoot, setDrawer)
  useEffect(() => {
    document.documentElement.style.setProperty("--tiros-accent", accents[accent].color)
    try { localStorage.setItem(accentKey(owner), accent) } catch { /* Keep the current session setting. */ }
    return () => { document.documentElement.style.removeProperty("--tiros-accent") }
  }, [accent, owner])
  useEffect(() => {
    try {
      localStorage.setItem("tiro.mobile.1." + owner, JSON.stringify(pocket))
      setStorageError(false)
    } catch {
      setStorageError(true)
    }
  }, [owner, pocket])
  useEffect(() => {
    const pop = () => {
      const next = initialPage()
      changePage(
        () => setPage(next),
        !document.querySelector(".ti-stage.quiet"),
        next.name,
      )
      setDrawer(false)
      setDeleteSpaceId("")
    }
    window.addEventListener("popstate", pop)
    return () => window.removeEventListener("popstate", pop)
  }, [])
  useEffect(() => {
    if (!notice) return
    const timer = setTimeout(() => setNotice(""), 3200)
    return () => clearTimeout(timer)
  }, [notice])
  useEffect(() => {
    if (
      page.name === "pa" &&
      (feed.messages.length || feed.optimistic || pocket.turns.length)
    )
      end.current?.scrollIntoView({ block: "nearest" })
  }, [page.name, feed.messages.length, feed.optimistic, pocket.turns.length])
  useEffect(() => () => rec.current?.abort(), [page.name])
  function update(v: Partial<Pocket>) {
    setPocket((p) => ({ ...p, ...v }))
  }
  function go(name: string, id?: string, replace = false, instant = false) {
    if (name === "community-create") setCommunityDraftName("")
    const next = { name, id }
    const commit = () => {
      setPage(next)
      setDrawer(false)
      setDeleteSpaceId("")
    }
    if (name === page.name && id === page.id) {
      setDrawer(false)
      return
    }
    if (name !== "discover-post" && new URLSearchParams(window.location.search).has("post")) {
      const url = new URL(window.location.href)
      url.searchParams.delete("post")
      history.replaceState(history.state, "", url)
      sessionStorage.removeItem("tiros.pendingPost")
    }
    if (name !== "discover-profile" && new URLSearchParams(window.location.search).has("profile")) {
      const url = new URL(window.location.href)
      url.searchParams.delete("profile")
      history.replaceState(history.state, "", url)
      sessionStorage.removeItem("tiros.pendingProfile")
    }
    if (name !== "invite-code" && new URLSearchParams(window.location.search).has("join")) {
      const url = new URL(window.location.href)
      url.searchParams.delete("join")
      history.replaceState(history.state, "", url)
      sessionStorage.removeItem("tiros.pendingInviteCode")
    }
    if (replace) history.replaceState({ ...history.state, tiroPage: next }, "")
    else
      history.pushState(
        { ...history.state, tiroPage: next, tiroPushed: true },
        "",
      )
    changePage(commit, pocket.motion && !drawer && !instant, name)
  }
  function back() {
    if (history.state?.tiroPushed) history.back()
    else go("pa", undefined, true)
  }
  function voice(put: (s: string) => void) {
    if (rec.current) {
      rec.current.abort()
      return
    }
    const host = window as Window & {
      SpeechRecognition?: new () => Dictation
      webkitSpeechRecognition?: new () => Dictation
    }
    const Speech = host.SpeechRecognition ?? host.webkitSpeechRecognition
    if (!Speech) {
      setNotice("此浏览器可使用手机键盘的语音输入。")
      return
    }
    const speech = new Speech()
    rec.current = speech
    speech.lang = "zh-CN"
    speech.onresult = (e) => put(e.results[0][0].transcript)
    speech.onerror = () => setNotice("语音输入未完成，可以使用键盘继续。")
    speech.onend = () => {
      rec.current = null
      setListening(false)
    }
    try {
      speech.start()
      setListening(true)
    } catch {
      rec.current = null
      setNotice("无法启动语音输入。")
    }
  }
  const space = pocket.spaces.find((s) => s.id === page.id)
  const peer = pocket.people.find((p) => p.id === page.id)
  function openTab(id: string) {
    if (id === "pa" || id === "discover" || id === "market" || id === "social")
      go(id, undefined, true)
    else go("space", id, true)
  }
  function createSpace() {
    go("community-create")
  }
  function deleteSpace(id: string) {
    setPocket((current) => ({
      ...current,
      spaces: current.spaces.filter((item) => item.id !== id),
      dock: current.dock.filter((item) => item !== id),
    }))
    go("pa", undefined, true)
    setNotice("本机旧空间已删除")
  }
  const controls = (
    <header className="ti-top pa-header">
      <IconButton label="打开侧栏" onClick={() => setDrawer(true)}>
        <span className="menu-lines" />
      </IconButton>
      <PaBadge
        tone={pocket.tone}
        label="查看 Tiros 资料"
        onClick={() => go("profile")}
      />
      <IconButton label="对话记录" onClick={() => setSessionsOpen(true)}>
        <History size={19} />
      </IconButton>
    </header>
  )
  const timeline = [
    ...feed.messages
      .filter((m) => m.role === "user" || m.role === "assistant")
      .map((m) => ({
        time: Date.parse(
          /Z$|[+-]\d\d:\d\d$/.test(m.created_at)
            ? m.created_at
            : m.created_at + "Z",
        ),
        item: m,
        local: false as const,
      })),
    ...pocket.turns.map((m) => ({
      time: m.time,
      item: m,
      local: true as const,
    })),
  ].sort((a, b) => a.time - b.time)
  const empty = !timeline.length && !feed.optimistic
  return (
    <main className={"ti-stage" + (!pocket.motion ? " quiet" : "")}>
      <div className={"ti-app" + (drawer ? " drawer-visible" : "")}>
        <div
          className="ti-surface"
          key={page.name === "other-pa" ? "other-pa" : undefined}
        >
          {page.name === "pa" && (
            <>
              {controls}
              {sessionsOpen && (
                <section className="pa-sessions" role="dialog" aria-label="对话记录">
                  <header>
                    <strong>对话记录</strong>
                    <div>
                      <IconButton label="新对话" onClick={() => {
                        void feed.newSession().then(() => setSessionsOpen(false)).catch(() => setNotice("新对话创建失败"))
                      }}><Plus size={18} /></IconButton>
                      <IconButton label="关闭对话记录" onClick={() => setSessionsOpen(false)}><X size={18} /></IconButton>
                    </div>
                  </header>
                  <div className="ti-scroll">
                    {feed.sessions.map((item) => (
                      <div className="pa-session-row" key={item.id}>
                        <button className={item.id === feed.sessionId ? "selected" : ""} onClick={() => {
                          feed.selectSession(item.id)
                          setSessionsOpen(false)
                        }}>{item.title || "未命名对话"}</button>
                        <button aria-label={`重命名${item.title || "对话"}`} onClick={() => {
                          const title = window.prompt("对话名称", item.title || "")?.trim()
                          if (title) void feed.renameSession(item, title).catch(() => setNotice("重命名失败，请刷新后重试"))
                        }}>改名</button>
                        <button aria-label={`删除${item.title || "对话"}`} onClick={() => {
                          if (window.confirm("从对话记录中移除？记忆和找人记录会保留。"))
                            void feed.archiveSession(item).catch(() => setNotice("暂时无法删除，请检查是否有未完成的运行"))
                        }}>删除</button>
                      </div>
                    ))}
                    {!feed.sessions.length && <p>还没有对话</p>}
                  </div>
                </section>
              )}
              <div className={"ti-scroll pa-feed" + (empty ? " fresh" : "")}>
                <div className="chat-log">
                  <p className="date-rule">
                    <span />
                    {time.toLocaleDateString("zh-CN", {
                      month: "long",
                      day: "numeric",
                      weekday: "long",
                    })}
                    <span />
                  </p>
                  {empty && (
                    <div className="intro-message">
                      <div className="hello-bubble">
                        {greeting}，我在。
                        <br />
                        今天想聊些什么？
                      </div>
                    </div>
                  )}
                  {timeline.map((entry) => {
                    const m = entry.item
                    const link = entry.local ? entry.item.link : undefined
                    const linkAvailable =
                      link &&
                      (link.name !== "space" ||
                        pocket.spaces.some((item) => item.id === link.id))
                    const research =
                      "content_json" in m &&
                      m.role === "assistant" &&
                      m.content_json.type === "web_research"
                        ? (m.content_json as unknown as WebResearchCard)
                        : undefined
                    const reminder =
                      "content_json" in m && m.role === "assistant"
                        ? (m.content_json.insight_reminder as
                            | { badge?: string; action?: { label?: string } }
                            | undefined)
                        : undefined
                    return (
                      <div key={m.id}>
                        {research ? (
                          <ResearchCard
                            owner={owner}
                            messageId={m.id}
                            card={research}
                            retry={(question) => void feed.send(retryPrompt(question))}
                            openPerson={(id) => go("person", id)}
                          />
                        ) : (
                        <div
                          className={
                            "note " + (m.role === "user" ? "mine" : "")
                          }
                        >
                          <div>
                            {m.role === "assistant" ? <ChatText text={m.content} /> : m.content}
                            {entry.local && <small>本机旧版演示记录</small>}
                            {linkAvailable && (
                              <button
                                className="chat-result"
                                onClick={() => go(link.name, link.id)}
                              >
                                {link.name === "space"
                                  ? "打开空间"
                                  : "打开会话"}
                                <ArrowUpRight size={16} />
                              </button>
                            )}
                            {reminder?.badge && (
                              <button type="button"
                                className="chat-result"
                                onClick={() => go("me")}
                              >
                                {reminder.badge}，{reminder.action?.label ?? "去看看"}
                                <ArrowUpRight size={16} />
                              </button>
                            )}
                          </div>
                        </div>
                        )}
                        {"content_json" in m &&
                          m.role === "assistant" &&
                          (typeof m.content_json.match_run_id === "string" ||
                            typeof m.content_json.match_request_id ===
                              "string") && (
                            <MatchResults
                              owner={owner}
                              message={m}
                              openChat={(id) => go("candidate-chat", id)}
                              openPa={(id) => go("candidate-pa-chat", id)}
                            />
                          )}
                        {"run_id" in m &&
                          m.role === "user" &&
                          m.run_id &&
                          needsRunStatus(m.run_id, feed.messages) && (
                            <PendingRun
                              owner={owner}
                              runId={m.run_id}
                              sessionId={m.session_id}
                            />
                          )}
                      </div>
                    )
                  })}
                  {feed.optimistic && (
                    <>
                      <div className="note mine">
                        <div>{feed.optimistic}</div>
                      </div>
                      <p className="speaker">Tiros 正在思考…</p>
                    </>
                  )}
                  {(feed.problem || feed.loadError) && (
                    <p className="problem" role="status">
                      {feed.problem || "对话暂时无法读取。"}{" "}
                      <button onClick={() => void feed.reload()}>刷新</button>
                    </p>
                  )}
                  <div ref={end} />
                </div>
              </div>
              <div className="pa-compose">
                <Composer
                  value={draft}
                  change={setDraft}
                  inputRef={paInput}
                  busy={feed.sending}
                  send={async () => {
                    const sent = draft.trim()
                    if (spaceIntent.test(sent)) {
                      setDraft("")
                      go("community-create")
                      setCommunityDraftName(spaceNameFromPrompt(sent))
                      setNotice("请填写名称并确认创建，群聊会保存在服务端。")
                      return
                    }
                    if (await feed.send(sent)) {
                      setDraft((current) =>
                        current.trim() === sent ? "" : current,
                      )
                    }
                  }}
                  placeholder="发消息或描述你正在寻找的人与资源"
                  onVoice={() => voice(setDraft)}
                />
              </div>
            </>
          )}
          {page.name === "market" && (
            <Marketplace
              owner={owner}
              openDrawer={() => setDrawer(true)}
              createWithAgent={() => {
                setDraft("我想找")
                go("pa", undefined, false, true)
                requestAnimationFrame(() =>
                  document
                    .querySelector<HTMLInputElement>(".pa-compose input")
                    ?.focus(),
                )
              }}
            />
          )}
          {["discover", "discover-post", "discover-channel", "discover-profile"].includes(page.name) &&
            <Discover key={`${page.name}-${page.id ?? ""}`} owner={owner} openDrawer={() => setDrawer(true)} go={go}
              initialPostId={page.name === "discover-post" ? page.id : undefined}
              initialChannelId={page.name === "discover-channel" ? page.id : undefined}
              initialProfileHandle={page.name === "discover-profile" ? page.id : undefined} />}
          {page.name === "global-search" && <GlobalSearch owner={owner} back={back} go={go} />}
          {[
            "social",
            "community-create",
            "public-profile-edit",
            "community-chat",
            "community-settings",
            "community-members",
            "community-invite",
            "invite-code",
            "person",
            "me-card",
            "contact-search",
            "contact-chat",
            "candidate-chat",
            "candidate-pa-chat",
            "connection-chat",
            "thread",
            "pa-thread",
            "thread-search",
            "contact",
            "edit-contact",
            "me",
          ].includes(page.name) && (
            <Social
              owner={owner}
              pocket={pocket}
              update={update}
              page={page}
              go={go}
              back={back}
              account={account}
              communityDraftName={communityDraftName}
              notify={setNotice}
              voice={voice}
            />
          )}
          {["profile", "other-pa"].includes(page.name) && (
            <Profile
              pocket={pocket}
              owner={owner}
              messages={feed.messages}
              update={update}
              back={back}
              contact={page.name === "other-pa" ? peer?.name : undefined}
            />
          )}
          {page.name === "space" && space && (
            <>
              <header className="ti-top">
                <IconButton label="打开侧栏" onClick={() => setDrawer(true)}>
                  <span className="menu-lines" />
                </IconButton>
                <strong>{space.name}</strong>
                <IconButton
                  label="删除空间"
                  onClick={() => setDeleteSpaceId(space.id)}
                >
                  <Trash2 size={18} />
                </IconButton>
              </header>
              <section className="ti-scroll space-detail">
                <h1>{space.name}</h1>
                <p className="empty-note">本机旧空间，仅这台设备可见。</p>
                {deleteSpaceId === space.id && (
                  <div
                    className="space-delete"
                    role="group"
                    aria-label="确认删除空间"
                  >
                    <span>删除「{space.name}」？</span>
                    <button onClick={() => setDeleteSpaceId("")}>取消</button>
                    <button
                      className="danger"
                      onClick={() => deleteSpace(space.id)}
                    >
                      删除
                    </button>
                  </div>
                )}
                {space?.description && <p>{space.description}</p>}
                {space?.sections?.map((section) => (
                  <div key={section} className="list-line">
                    {section}
                  </div>
                ))}
              </section>
            </>
          )}
          {page.name === "settings" && (
            <>
              <Top title="设置" back={back} />
              <section className="ti-scroll settings">
                <h1>设置</h1>
                <div className="setting-row">
                  <CircleUserRound />
                  <div>
                    当前账号<small>{account}</small>
                  </div>
                  <button type="button" className="logout-button" onClick={() => {
                    if (!window.confirm("退出当前账号？")) return
                    localStorage.removeItem("access_token")
                    sessionStorage.clear()
                    window.location.href = "/login"
                  }}>退出登录</button>
                </div>
                <label className="setting-row">
                  <SlidersHorizontal />
                  <span>界面动效</span>
                  <input
                    type="checkbox"
                    role="switch"
                    checked={pocket.motion}
                    onChange={(e) => update({ motion: e.target.checked })}
                  />
                </label>
                <fieldset className="appearance-modes">
                  <legend>显示模式</legend>
                  {([ ["light", "浅色"], ["dark", "深色"], ["system", "跟随系统"] ] as const).map(([value, label]) => <label key={value}>
                    <input type="radio" name="tiros-theme" checked={theme === value}
                      onChange={() => setTheme(value as Theme)} />{label}
                  </label>)}
                </fieldset>
                <fieldset className="appearance-accents">
                  <legend>强调色</legend>
                  {Object.entries(accents).map(([key, value]) => <label key={key}>
                    <input type="radio" name="tiros-accent" value={key} checked={accent === key}
                      onChange={() => setAccent(key as Accent)} />
                    <span className="appearance-swatch" style={{ background: value.color }} />{value.name}
                  </label>)}
                </fieldset>
                <PrivacySettings owner={owner} />
                <AgentDataPermissions owner={owner} />
                <button className="setting-row" onClick={() => go("notifications")}>
                  <Bell />
                  <span>站内通知与偏好</span>
                </button>
                <h2>存储与数据</h2>
                <p className="empty-note">旧版演示记录约 {localBytes === null ? "未知" : `${Math.ceil(localBytes / 1024)} KB`}；附件单独存于此浏览器。</p>
                <button className="setting-row" disabled={clearingLocal} onClick={async () => {
                  if (!window.confirm("清除这台设备上所有账号的旧版演示联系人、空间、草稿与本机附件？服务端资料、群聊和消息仍会保留。")) return
                  setClearingLocal(true)
                  try {
                    await clearLocalPreview()
                    setPocket(initialPocket())
                    go("pa", undefined, true)
                    setNotice("本机演示数据已清除")
                  } catch {
                    setNotice("清除失败，请关闭其他标签页后重试")
                  } finally {
                    setClearingLocal(false)
                  }
                }}>
                  <Trash2 />
                  <span>{clearingLocal ? "正在清除…" : "清除本机演示数据"}</span>
                </button>
              </section>
            </>
          )}
          {page.name === "notifications" && <NotificationCenter owner={owner} back={back} go={go} />}
          {(isRoot || socialChat) && (
            <Dock pocket={pocket} active={active} open={openTab} />
          )}
        </div>
        <Sheet title="Tiros" open={drawer} close={() => setDrawer(false)} side>
          <DrawerNav
            pocket={pocket}
            active={active}
            open={openTab}
            change={(dock) => update({ dock })}
            create={createSpace}
            settings={() => go("settings")}
          />
        </Sheet>
        {(notice || listening || storageError) && (
          <div className="ti-toast" role="status">
            {notice ||
              (listening ? "正在听，请说话…" : "本机空间不足，更改暂未保存。")}
          </div>
        )}
      </div>
    </main>
  )
}
