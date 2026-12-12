import { CandidatePaChat } from "./CandidatePaChat"
import { CommunityChatPage, CommunityCreatePage, CommunityList } from "./CommunityChat"
import { CommunitySettingsPage } from "./CommunitySettings"
import { CommunityInvitePage, InviteCodePage } from "./CommunityInvite"
import { CommunityMembersPage } from "./CommunityMembers"
import { ContactChatPage, ContactList, ContactSearchPage } from "./Contacts"
import { PublicProfileEditor } from "./PublicProfileEditor"
import { ConnectionChat, ConnectionList } from "./ConnectionChat"
import { flushSync } from "react-dom"
import { PersonalPage } from "./PersonalPage"
import { PersonaCardPage } from "./Persona"
import { PersonPage } from "./PersonPage"
import { ChatHistory } from "./ChatHistory"
import {
  UserRound,
  Check,
  CornerDownRight,
  Paperclip,
  ChevronDown,
  ChevronRight,
  File,
  Image,
  KeyRound,
  MapPin,
  MoreHorizontal,
  Palette,
  Pencil,
  Phone,
  Plus,
  ScanLine,
  Search,
  Trash2,
  UserRoundPlus,
  UsersRound,
  Video,
  X,
} from "lucide-react"
import { useEffect, useRef, useState } from "react"
import {
  PaBadge,
  Avatar,
  Cat,
  Composer,
  IconButton,
  Sheet,
  Top,
} from "./Controls"
import {
  newMobileId,
  storeMedia,
  type Note,
  type Person,
  type Pocket,
} from "./model"
import { inviteCodeFromInput, inviteTokenFromInput } from "./inviteLink"

export type Page = { name: string; id?: string }
export type Nav = (
  name: string,
  id?: string,
  replace?: boolean,
  instant?: boolean,
) => void

export async function readCode(file: File) {
  const bitmap = await createImageBitmap(file)
  const size = Math.min(1, 1400 / Math.max(bitmap.width, bitmap.height))
  const canvas = document.createElement("canvas")
  canvas.width = Math.max(1, Math.round(bitmap.width * size))
  canvas.height = Math.max(1, Math.round(bitmap.height * size))
  const ctx = canvas.getContext("2d")!
  ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
  bitmap.close()
  const data = ctx.getImageData(0, 0, canvas.width, canvas.height)
  const { default: jsQR } = await import("jsqr")
  return jsQR(data.data, data.width, data.height)?.data
}

export function Social({
  owner,
  pocket,
  update,
  page,
  go,
  back,
  account,
  communityDraftName,
  notify,
  voice,
}: {
  owner: string
  pocket: Pocket
  update: (v: Partial<Pocket>) => void
  page: Page
  go: Nav
  back: () => void
  account: string
  communityDraftName: string
  notify: (s: string) => void
  voice: (put: (s: string) => void) => void
}) {
  const [sheet, setSheet] = useState("")
  const [name, setName] = useState("")
  const [draft, setDraft] = useState("")
  const [expanded, setExpanded] = useState("")
  const [attachment, setAttachment] = useState(0)
  const [wall, setWall] = useState(false)
  const [scannedInvite, setScannedInvite] = useState(() =>
    new URLSearchParams(window.location.search).get("invite")
    ?? sessionStorage.getItem("tiros.pendingInvite") ?? "",
  )
  const find = pocket.people.find((p) => p.id === page.id)
  const child = page.name === "pa-thread"
  const threadKey = (child ? "pa:" : "") + (page.id ?? "")
  const fileRef = useRef<HTMLInputElement>(null)
  const mode = useRef<"image" | "file" | "scan">("image")
  const latest = useRef(pocket.people)
  latest.current = pocket.people
  const drafts = useRef<Record<string, string>>({})
  useEffect(() => {
    setDraft(drafts.current[threadKey] ?? "")
    setSheet("")
    setWall(false)
  }, [page.name, threadKey])
  function changeDraft(s: string) {
    setDraft(s)
    if (page.id) drafts.current[threadKey] = s
  }
  function modify(id: string, fn: (p: Person) => Person) {
    const people = latest.current.map((p) => (p.id === id ? fn(p) : p))
    latest.current = people
    update({ people })
  }
  function append(id: string, body: string, extra: Partial<Note> = {}) {
    const key = child ? "paNotes" : "notes"
    modify(id, (p) => ({
      ...p,
      [key]: [
        ...(p[key] ?? []),
        {
          id: newMobileId(),
          time: Date.now(),
          mine: true,
          body,
          ...extra,
        },
      ],
    }))
  }
  function dialog(s: string) {
    setName("")
    setExpanded("")
    setAttachment(0)
    setSheet(s)
  }
  function pick(type: "image" | "file" | "scan") {
    mode.current = type
    const f = fileRef.current
    if (f) {
      f.value = ""
      f.accept = type === "file" ? "*/*" : "image/*"
      f.click()
    }
  }
  async function fileChosen(file: File) {
    const type = mode.current
    if (type === "scan") {
      try {
        const code = await readCode(file)
        if (!code) {
          notify("没有识别到二维码，请换一张清晰图片。")
          return
        }
        const joinCode = inviteCodeFromInput(code)
        if (joinCode) {
          go("invite-code", joinCode)
          return
        }
        const token = inviteTokenFromInput(code)
        if (token) {
          setScannedInvite(token)
          go("social")
        } else {
          notify("二维码不是可识别的群邀请，请输入邀请码。")
        }
      } catch {
        notify("无法读取这张图片。")
      }
      return
    }
    if (!find) return
    if (file.size > 20 * 1024 * 1024) {
      notify("请选择 20 MB 以内的附件。")
      return
    }
    const id = find.id
    try {
      const blob = await storeMedia(file)
      append(id, file.name, { media: type, blob })
      setSheet("")
    } catch {
      notify("本机存储空间不足，附件未保存。")
    }
  }
  function location() {
    if (!find) return
    const id = find.id
    if (!navigator.geolocation) {
      notify("浏览器不支持定位。")
      return
    }
    navigator.geolocation.getCurrentPosition(
      (p) => {
        append(
          id,
          "位置 · " +
            p.coords.latitude.toFixed(5) +
            ", " +
            p.coords.longitude.toFixed(5),
        )
        setSheet("")
      },
      () => notify("无法获取位置，请检查定位权限。"),
      { timeout: 10000 },
    )
  }
  if (page.name === "community-create") {
    return <CommunityCreatePage key={communityDraftName} owner={owner} go={go} back={back} initialName={communityDraftName} />
  }
  if (page.name === "public-profile-edit") {
    return <><Top title="编辑公开主页" back={back} /><section className="ti-scroll profile"><PublicProfileEditor owner={owner} /></section></>
  }
  if (page.name === "community-chat" && page.id) {
    return <CommunityChatPage owner={owner} id={page.id} back={back} go={go} />
  }
  if (page.name === "community-settings" && page.id) {
    return <CommunitySettingsPage owner={owner} id={page.id} back={back} go={go} />
  }
  if (page.name === "community-invite" && page.id) {
    return <CommunityInvitePage owner={owner} id={page.id} back={back} notify={notify} />
  }
  if (page.name === "invite-code") {
    return <InviteCodePage key={page.id ?? ""} owner={owner} code={page.id} go={go} back={back} />
  }
  if (page.name === "person" && page.id) {
    return <PersonPage key={page.id} owner={owner} id={page.id} back={back} go={go} />
  }
  if (page.name === "me-card" && page.id) {
    return <PersonaCardPage key={page.id} owner={owner} board={page.id} back={back} />
  }
  if (page.name === "community-members" && page.id) {
    return <CommunityMembersPage owner={owner} id={page.id} back={back} go={go} />
  }
  if (page.name === "contact-search") {
    return <ContactSearchPage owner={owner} back={back} />
  }
  if (page.name === "contact-chat" && page.id) {
    return <ContactChatPage owner={owner} id={page.id} back={back} go={go} />
  }
  if (page.id && page.name === "candidate-pa-chat") {
    const candidateId = page.id
    return (
      <CandidatePaChat
        key={candidateId}
        owner={owner}
        id={candidateId}
        back={() => go("social", undefined, true)}
        openPerson={() => go("candidate-chat", candidateId, true)}
      />
    )
  }
  if (
    page.id &&
    (page.name === "candidate-chat" || page.name === "connection-chat")
  ) {
    return (
      <ConnectionChat
        key={page.name + page.id}
        owner={owner}
        id={page.id}
        newChat={page.name === "candidate-chat"}
        tone={pocket.tone}
        go={go}
        back={() => go("social", undefined, true)}
        voice={voice}
      />
    )
  }
  const mediaInput = (
    <input
      hidden
      ref={fileRef}
      type="file"
      onChange={(e) => {
        const f = e.target.files?.[0]
        if (f) void fileChosen(f)
      }}
    />
  )
  const options = (
    <Sheet title={sheet || "社交"} open={!!sheet} close={() => setSheet("")}>
      {sheet === "添加附件" && (
        <div className="attach-panel">
          <div className="attach-body" key={attachment}>
            {attachment === 0 ? (
              <>
                <Image />
                <button className="primary" onClick={() => pick("image")}>
                  从相册选择照片
                </button>
              </>
            ) : attachment === 1 ? (
              <>
                <File />
                <button className="primary" onClick={() => pick("file")}>
                  选择文件
                </button>
              </>
            ) : (
              <>
                <MapPin />
                <button className="primary" onClick={location}>
                  使用当前位置
                </button>
              </>
            )}
          </div>
          <div
            className="profile-tabs"
            role="tablist"
            style={{ "--index": attachment } as React.CSSProperties}
          >
            {[
              { label: "相册", Icon: Image },
              { label: "文件", Icon: File },
              { label: "位置", Icon: MapPin },
            ].map(({ label, Icon }, i) => (
              <button
                key={label}
                role="tab"
                aria-selected={i === attachment}
                onClick={() => setAttachment(i)}
              >
                <Icon size={17} />
                {label}
              </button>
            ))}
          </div>
        </div>
      )}
      {sheet === "更多" && find && (
        <div className="sheet-list">
          <button
            onClick={() => {
              setSheet("")
              setWall(true)
            }}
          >
            <Palette />
            更换壁纸
            <ChevronRight />
          </button>
          <button onClick={() => {
            if (!window.confirm(`仅清空这台设备上与「${find.name}」的旧版演示聊天记录？`)) return
            modify(find.id, (person) => ({ ...person, notes: [] }))
            setSheet("")
            notify("本机旧版演示聊天记录已清空")
          }}>
            <Trash2 />
            清空本机旧版聊天记录
            <ChevronRight />
          </button>
          <button
            className="danger"
            onClick={() => {
              if (!window.confirm(`仅从这台设备的旧版演示联系人中移除「${find.name}」？`)) return
              update({ people: latest.current.filter((person) => person.id !== find.id) })
              setSheet("")
              go("social", undefined, true)
              notify("本机旧版演示联系人已移除")
            }}
          >
            <X />
            移除本机旧版联系人
            <ChevronRight />
          </button>
        </div>
      )}
    </Sheet>
  )
  if (page.name === "me")
    return (
      <PersonalPage
        owner={owner}
        pocket={pocket}
        account={account}
        update={update}
        back={back}
        profile={() => go("profile")}
        editPublic={() => go("public-profile-edit")}
        openCard={(board) => go("me-card", board)}
        notify={notify}
      />
    )
  if (page.name === "edit-contact" && find)
    return (
      <>
        <Top
          title="编辑联系人"
          back={back}
          right={
            <IconButton
              label="保存备注"
              onClick={() => {
                if (name.trim()) {
                  modify(find.id, (p) => ({ ...p, name: name.trim() }))
                  back()
                }
              }}
            >
              <Check />
            </IconButton>
          }
        />
        <section className="ti-scroll contact-edit">
          <div className="shared-avatar" data-person={find.id}>
            <Avatar name={find.name} color={find.color} large />
          </div>
          <label className="field-label">
            备注名
            <input
              autoFocus
              value={name}
              maxLength={100}
              onChange={(e) => setName(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && name.trim()) {
                  modify(find.id, (p) => ({ ...p, name: name.trim() }))
                  back()
                }
              }}
            />
          </label>
        </section>
      </>
    )
  if (page.name === "social" || !find)
    return (
      <>
        <header className="ti-top pa-header">
          <IconButton label="我的主页" onClick={() => go("me")}>
            {pocket.avatar ? (
              <img className="mini-self" src={pocket.avatar} alt="" />
            ) : (
              <UserRound />
            )}
          </IconButton>
          <PaBadge
            tone={pocket.tone}
            label="进入 PA 对话"
            onClick={() => go("pa")}
          />
          <div className="top-end">
          <IconButton label="全局搜索" onClick={() => go("global-search")}><Search /></IconButton>
          <details
            className="add-menu"
            onBlur={(e) => {
              if (!e.currentTarget.contains(e.relatedTarget))
                e.currentTarget.open = false
            }}
          >
            <summary className="round-button" aria-label="添加联系人或群聊">
              <Plus />
            </summary>
            <div>
              <button onClick={() => go("contact-search")}>
                <UserRoundPlus />
                加人
              </button>
              <button onClick={() => go("community-create")}>
                <UsersRound />
                创建群聊
              </button>
              <button onClick={() => pick("scan")}>
                <ScanLine />
                扫码
              </button>
              <button type="button" onClick={() => go("invite-code")}>
                <KeyRound />
                输入邀请码
              </button>
            </div>
          </details>
          </div>
        </header>
        <section className="ti-scroll social-list">
          <CommunityList owner={owner} go={go} initialToken={scannedInvite}
            onConsumed={() => setScannedInvite("")} />
          <ContactList owner={owner} go={go} />
          <ConnectionList
            owner={owner}
            open={(id) => go("connection-chat", id)}
          />
          {pocket.people.length > 0 && <p className="local-contacts-label">本机演示联系人 · 不会同步给其他用户</p>}
          {pocket.people.map((p) => (
            <div className="contact-entry" key={p.id}>
              <button
                className="contact-row"
                onClick={() => go("thread", p.id)}
              >
                <Avatar name={p.name} color={p.color} />
                <span>
                  <b>{p.name}</b>
                  <small>
                    {p.notes[p.notes.length - 1]?.body ?? "开始对话"}
                  </small>
                </span>
                <time>
                  {p.notes.length
                    ? new Date(
                        p.notes[p.notes.length - 1]!.time,
                      ).toLocaleTimeString("zh-CN", {
                        hour: "2-digit",
                        minute: "2-digit",
                      })
                    : ""}
                </time>
              </button>
              {!p.group && (
                <>
                  <button
                    className="child-toggle"
                    aria-label={p.name + "的 PA 选项"}
                    aria-expanded={expanded === p.id}
                    aria-controls={"child-" + p.id}
                    onClick={() => setExpanded(expanded === p.id ? "" : p.id)}
                  >
                    <ChevronDown size={17} />
                  </button>
                  <div
                    className="child-track"
                    data-open={expanded === p.id}
                    id={"child-" + p.id}
                    aria-hidden={expanded !== p.id}
                    inert={expanded !== p.id}
                  >
                    <div>
                      <button
                        className="child-contact"
                        aria-label={p.name + "的 PA"}
                        onClick={() => go("pa-thread", p.id)}
                      >
                        <CornerDownRight size={17} />
                        <span className="child-art">
                          <Cat />
                        </span>
                        <span>
                          <b>{p.name}的 PA</b>
                          {p.paNotes?.length ? (
                            <small>
                              {p.paNotes[p.paNotes.length - 1].body}
                            </small>
                          ) : null}
                        </span>
                        <ChevronRight size={15} />
                      </button>
                    </div>
                  </div>
                </>
              )}
            </div>
          ))}
        </section>
        {mediaInput}
        {options}
      </>
    )
  if (page.name === "contact") {
    return (
      <>
        <Top
          title="联系人资料"
          back={back}
          right={
            <IconButton
              label="编辑联系人"
              onClick={() => {
                setName(find.name)
                go("edit-contact", find.id)
              }}
            >
              <Pencil size={17} />
            </IconButton>
          }
        />
        <section className="ti-scroll contact-profile">
          <div className="shared-avatar" data-person={find.id}>
            <Avatar name={find.name} color={find.color} large />
          </div>
          <h1>{find.name}</h1>
          <p>
            {find.group
              ? "群聊 · " + (find.group.length + 1) + " 人"
              : "本机联系人"}
          </p>
          {!find.group && (
            <button
              className="person-pa-link"
              onClick={() => go("other-pa", find.id)}
            >
              <Cat />
              <span>{find.name}的 PA</span>
              <ChevronRight />
            </button>
          )}
          <div className="contact-actions">
            {[
              [Phone, "语音", () => notify("本机预览尚未接通语音通话服务。")],
              [Video, "视频", () => notify("本机预览尚未接通视频通话服务。")],
              [
                Search,
                "查找",
                () => flushSync(() => go("thread-search", find.id, true, true)),
              ],
              [MoreHorizontal, "更多", () => dialog("更多")],
            ].map(([Icon, label, fn]) => {
              const I = Icon as typeof Phone
              return (
                <button
                  key={String(label)}
                  title={String(label)}
                  aria-label={String(label)}
                  onClick={fn as () => void}
                >
                  <I />
                </button>
              )
            })}
          </div>
          {wall && (
            <div className="tones">
              {["夜色", "莓紫", "海蓝"].map((n, i) => (
                <button
                  key={n}
                  onClick={() => {
                    modify(find.id, (p) => ({ ...p, wall: i }))
                    setWall(false)
                    notify("聊天壁纸已更新")
                  }}
                >
                  {n}
                  {i === (find.wall ?? 0) && <Check size={14} />}
                </button>
              ))}
            </div>
          )}
        </section>
        {options}
      </>
    )
  }
  return (
    <>
      <ChatHistory
        child={child}
        key={threadKey}
        person={
          child
            ? { ...find, name: find.name + "的 PA", notes: find.paNotes ?? [] }
            : find
        }
        people={pocket.people}
        searching={page.name === "thread-search"}
        tone={pocket.tone}
        back={back}
        openPa={() => go("pa")}
        openContact={() => go(child ? "other-pa" : "contact", find.id)}
        closeSearch={() =>
          history.state?.tiroPushed ? back() : go("thread", find.id, true)
        }
      />
      {page.name !== "thread-search" && (
        <div className="thread-compose">
          <Composer
            value={draft}
            change={changeDraft}
            send={() => {
              if (draft.trim()) {
                append(find.id, draft.trim())
                changeDraft("")
              }
            }}
            placeholder="写消息…"
            onVoice={() => voice(changeDraft)}
            extra={
              <IconButton label="添加附件" onClick={() => dialog("添加附件")}>
                <Paperclip />
              </IconButton>
            }
          />
        </div>
      )}
      {mediaInput}
      {options}
    </>
  )
}
