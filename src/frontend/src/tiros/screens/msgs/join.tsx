/* Joining a group: 输入邀请码 (a small form), 扫一扫 (camera, a picked photo or a pasted link) and the
   confirm page for a code (preview → join → the group's chat). */
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { type FormEvent, useEffect, useRef, useState } from "react"
import { CommunitiesService } from "@/client"
import { useMe } from "../../api/me"
import { Ico } from "../../core/icons"
import { Av, Blank, Loading, NavBar } from "../../core/kit"
import {
  closeLayer,
  Modal,
  openLayer,
  openPrompt,
  openSheet,
  toast,
} from "../../core/layers"
import { type Nav, type Route, useNav } from "../../core/nav"
import { clientId } from "../../core/util"
import { Coach, guideDone } from "../tiros/coach"
import { BriefPreview } from "./brief"
import {
  CODE_CHARS,
  codeFrom,
  deviceId,
  handleOfLink,
  isCode,
  joinCodeOfLink,
  K,
  msgErr,
  postOfLink,
} from "./data"
import { decodeQr, pickFile } from "./qr"

/* ---------------- 输入邀请码 ---------------- */
function CodeForm({ onDone }: { onDone: (code: string) => void }) {
  const [v, setV] = useState("")
  const ref = useRef<HTMLInputElement>(null)
  useEffect(() => {
    const t = window.setTimeout(() => ref.current?.focus(), 80)
    return () => window.clearTimeout(t)
  }, [])
  const ok = isCode(v)
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!ok) return
    void closeLayer()
    onDone(v)
  }
  return (
    <form style={{ display: "contents" }} onSubmit={submit}>
      <header className="md-h">
        <h3>输入邀请码</h3>
        <p>群成员可以在「群聊信息 › 邀请」里看到 6 位邀请码</p>
      </header>
      <div className="md-b">
        <input
          ref={ref}
          className="input mono-s"
          name="code"
          value={v}
          placeholder="请输入群聊邀请码"
          aria-label="邀请码"
          autoComplete="off"
          autoCapitalize="characters"
          spellCheck={false}
          style={{
            textAlign: "center",
            letterSpacing: v ? ".24em" : undefined,
            fontSize: v ? 22 : undefined,
            fontWeight: v ? 700 : undefined,
          }}
          onChange={(e) => {
            const raw = e.target.value
            setV(
              joinCodeOfLink(raw) ??
                raw.toUpperCase().replace(CODE_CHARS, "").slice(0, 6),
            )
          }}
        />
      </div>
      <footer className="md-f">
        <button
          type="button"
          className="btn gray"
          onClick={() => void closeLayer()}
        >
          取消
        </button>
        <button type="submit" className="btn primary" disabled={!ok}>
          下一步
        </button>
      </footer>
    </form>
  )
}

export function openCodePrompt(nav: Nav) {
  openLayer(
    <Modal label="输入邀请码">
      <CodeForm onDone={(code) => void nav.push({ n: "joincode", id: code })} />
    </Modal>,
    "alert",
  )
}

/* ---------------- 扫一扫 ---------------- */
/** a scanned or pasted text: a group invitation, someone's page, a post; false when it is not a Tiros code */
export function openScanned(nav: Nav, text: string): boolean {
  const code =
    joinCodeOfLink(text) ??
    (isCode(text.trim().toUpperCase()) ? text.trim().toUpperCase() : null)
  const handle = handleOfLink(text)
  const post = postOfLink(text)
  const r = code
    ? { n: "joincode", id: code }
    : handle
      ? { n: "person", id: handle }
      : post
        ? { n: "post", id: post }
        : null
  if (!r) return false
  void closeLayer(true)
  void nav.push(r)
  return true
}

function Scanner() {
  const nav = useNav()
  const video = useRef<HTMLVideoElement>(null)
  const [st, setSt] = useState("正在打开相机…")
  const [off, setOff] = useState(false)
  const pauseUntil = useRef(0)
  const handle = (text: string) => {
    if (openScanned(nav, text)) return true
    setSt("不是 Tiros 的二维码")
    toast("无法识别这个二维码")
    pauseUntil.current = performance.now() + 2000
    return false
  }
  const handleRef = useRef(handle)
  handleRef.current = handle
  useEffect(() => {
    const v = video.current
    let stream: MediaStream | null = null
    let raf = 0
    let alive = true
    const stop = () => {
      alive = false
      cancelAnimationFrame(raf)
      for (const t of stream?.getTracks() ?? []) t.stop()
      if (v) v.srcObject = null
    }
    const start = async () => {
      try {
        if (!navigator.mediaDevices?.getUserMedia) throw new Error("no camera")
        stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: "environment" },
        })
        if (!alive || !v) {
          stop()
          return
        }
        v.srcObject = stream
        await v.play()
        setSt("将二维码放入框内")
        let last = 0
        let busy = false
        const loop = (t: number) => {
          if (!alive) return
          if (
            !busy &&
            t - last > 280 &&
            t > pauseUntil.current &&
            v.readyState >= 2
          ) {
            last = t
            busy = true
            void decodeQr(v).then((r) => {
              busy = false
              if (r && alive && handleRef.current(r)) stop()
            })
          }
          raf = requestAnimationFrame(loop)
        }
        raf = requestAnimationFrame(loop)
      } catch (e) {
        if (!alive) return
        setSt(
          e instanceof DOMException && e.name === "NotAllowedError"
            ? "没有相机权限。可以从相册选择二维码图片"
            : "无法使用相机。可以从相册选择二维码图片",
        )
        setOff(true)
      }
    }
    void start()
    return stop
  }, [])
  const fromPhoto = async () => {
    const f = await pickFile("image/*")
    if (!f) return
    const url = URL.createObjectURL(f)
    try {
      const img = new Image()
      img.src = url
      await img.decode()
      const t = await decodeQr(img)
      if (t) handle(t)
      else setSt("这张图片里没有找到二维码")
    } catch {
      toast("无法读取这张图片")
    } finally {
      URL.revokeObjectURL(url)
    }
  }
  const fromPaste = async () => {
    let text = ""
    try {
      text = (await navigator.clipboard?.readText?.()) ?? ""
    } catch {
      text = ""
    }
    if (text.trim() && handle(text)) return
    const typed = await openPrompt({
      title: "粘贴链接",
      placeholder: "群邀请链接、邀请码或个人主页链接",
      max: 300,
      ok: "打开",
    })
    if (typed && !openScanned(nav, typed)) toast("无法识别这个链接")
  }
  return (
    <>
      <div className={`scan-view ${off ? "off" : ""}`}>
        <video ref={video} playsInline muted />
        <span className="scan-frame" aria-hidden="true" />
        <p aria-live="polite">{st}</p>
      </div>
      <div className="row2" style={{ marginTop: 14 }}>
        <button
          type="button"
          className="btn gray"
          onClick={() => void fromPhoto()}
        >
          <Ico n="image" />
          从相册选择
        </button>
        <button
          type="button"
          className="btn gray"
          onClick={() => void fromPaste()}
        >
          <Ico n="link" />
          粘贴链接
        </button>
      </div>
      <p className="foot center">可以扫个人二维码和群邀请二维码</p>
    </>
  )
}

export function openScanner() {
  openSheet({
    title: "扫一扫",
    left: null,
    right: { label: "完成", onClick: () => void closeLayer() },
    snaps: [0.86],
    children: <Scanner />,
  })
}

/* ---------------- confirm page for a code ---------------- */
const attemptKey = (code: string) => `tiros.inviteJoin.${code}`

export function JoinCodeScreen({ r }: { r: Route }) {
  const raw = String(r.id ?? "")
  const code = codeFrom(raw) ?? raw.toUpperCase()
  const nav = useNav()
  const qc = useQueryClient()
  const me = useMe()
  const [busy, setBusy] = useState(false)
  const q = useQuery({
    queryKey: ["tiros", "msgs", "code-preview", code],
    enabled: isCode(code),
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
    queryFn: async () =>
      (
        await CommunitiesService.getInviteCodePreview({
          path: { code },
          headers: { "X-Device-Id": deviceId() },
        })
      ).data,
  })
  const join = async () => {
    if (busy) return
    setBusy(true)
    /* the same key for every retry of this code, so a lost response does not join twice */
    const key = sessionStorage.getItem(attemptKey(code)) ?? clientId()
    sessionStorage.setItem(attemptKey(code), key)
    try {
      const res = (
        await CommunitiesService.postJoinWithInviteCode({
          path: { code },
          headers: { "Idempotency-Key": key, "X-Device-Id": deviceId() },
        })
      ).data
      sessionStorage.removeItem(attemptKey(code))
      void qc.invalidateQueries({ queryKey: K.groups })
      const room: Route = {
        n: "chat",
        id: res.room_id,
        p: {
          kind: "group",
          communityId: res.community_id,
          ...(res.status === "JOINED"
            ? { joinMsg: res.message, joinAt: Date.now() }
            : {}),
        },
      }
      /* a new account that just scanned a group QR: the first-run guide right away, then the group */
      const firstRun =
        res.status === "JOINED" &&
        !!me.id &&
        !guideDone(me.id) &&
        qc.getQueryData(["guide-done", me.id]) === false
      if (firstRun) {
        Coach.afterGuide(nav, room)
        nav.switchTab("tiros")
      } else nav.replace(room)
      if (res.status === "JOINED")
        toast(`已加入「${res.community_name}」`, "check")
    } catch (e) {
      toast(msgErr(e))
    } finally {
      setBusy(false)
    }
  }
  const p = q.data
  const ext = p as
    | (typeof p & { max_members?: number | null; is_full?: boolean })
    | undefined
  const maxMembers = ext?.max_members ?? null
  const isFull = Boolean(ext && !ext.already_member && ext.is_full)
  return (
    <>
      <div className="scroll info-scroll">
        {!isCode(code) ? (
          <Blank title="请输入 6 位邀请码">
            <div style={{ marginTop: 14 }}>
              <button
                type="button"
                className="btn gray sm"
                onClick={() => openCodePrompt(nav)}
              >
                重新输入
              </button>
            </div>
          </Blank>
        ) : q.isLoading ? (
          <Loading />
        ) : q.isError || !p ? (
          <Blank title={msgErr(q.error)}>
            <div style={{ marginTop: 14 }}>
              <button
                type="button"
                className="btn gray sm"
                onClick={() => openCodePrompt(nav)}
              >
                重新输入
              </button>
            </div>
          </Blank>
        ) : (
          <>
            <div className="p-hero">
              <Av name={p.community_name} id={p.community_id} cls="lg" />
              <h1>{p.community_name}</h1>
              <p className="sub">
                {p.already_member
                  ? "你已在该群聊中"
                  : isFull
                    ? `该群聊人数已满（${p.member_count}${maxMembers ? ` / ${maxMembers}` : ""} 人）`
                    : `群聊 · ${p.member_count}${maxMembers ? ` / ${maxMembers}` : ""} 位成员`}
              </p>
              <div className="p-acts">
                <button
                  type="button"
                  className="btn primary block"
                  disabled={busy || isFull}
                  onClick={() => void join()}
                >
                  {p.already_member
                    ? "进入群聊"
                    : isFull
                      ? "该群聊人数已满"
                      : busy
                        ? "正在加入…"
                        : "加入群聊"}
                </button>
              </div>
            </div>
            <div className="p-body">
              <div className="card">
                <div className="sec-h">
                  <h3>群简介</h3>
                </div>
                {p.community_description ? (
                  <p className="body-t">{p.community_description}</p>
                ) : (
                  <p className="empty">暂无</p>
                )}
              </div>
              <BriefPreview goal={p.brief_goal} roles={p.brief_roles_needed} />
              <div className="glist">
                <div className="row">
                  <span className="tx">
                    <b>群主</b>
                  </span>
                  <span className="val">{p.owner_name || "未知"}</span>
                </div>
                <div className="row">
                  <span className="tx">
                    <b>成员</b>
                  </span>
                  <span className="val">
                    {p.member_count}
                    {maxMembers ? ` / ${maxMembers}` : ""} 人
                  </span>
                </div>
                <div className="row">
                  <span className="tx">
                    <b>邀请码</b>
                  </span>
                  <span className="val mono-s">{code}（长期有效）</span>
                </div>
              </div>
              <p className="foot center">
                入群只能用邀请码或二维码；加入后可以看到群成员的公开主页。
              </p>
            </div>
          </>
        )}
      </div>
      <NavBar t="加入群聊" />
    </>
  )
}
