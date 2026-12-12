/* 账号与安全 (V9 account): Tiros 号, page link and QR; email and password; sign out here or on every device;
   注销账号 with a typed confirmation. The page name matches the privacy policy (设置 → 账号与安全 → 注销账号). */
import { useQueryClient } from "@tanstack/react-query"
import { useNavigate } from "@tanstack/react-router"
import {
  type FormEvent,
  type ReactNode,
  type RefObject,
  useEffect,
  useRef,
  useState,
} from "react"
import { UsersService } from "@/client"
import { qk, useAccount, useMe, useMyProfile } from "../../api/me"
import { Ico } from "../../core/icons"
import { NavBar, NRow } from "../../core/kit"
import {
  closeLayer,
  confirmDialog,
  Modal,
  openLayer,
  toast,
} from "../../core/layers"
import { useNav } from "../../core/nav"
import { errText, profileLink } from "../contacts/people"
import {
  changeEmail,
  changePassword,
  revokeSessions,
  signOutHere,
  useSignOut,
} from "./accountApi"
import "./settings.css"

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

const copy = (text: string, done = "已复制") =>
  void navigator.clipboard?.writeText(text).then(
    () => toast(done, "check"),
    () => toast("复制失败，请手动复制"),
  )

function useFocusFirst() {
  const ref = useRef<HTMLFormElement>(null)
  useEffect(() => {
    const t = window.setTimeout(
      () => ref.current?.querySelector<HTMLInputElement>("input")?.focus(),
      80,
    )
    return () => window.clearTimeout(t)
  }, [])
  return ref
}

function FormShell({
  title,
  hint,
  err,
  ok,
  busy,
  danger,
  disabled,
  onSubmit,
  formRef,
  children,
}: {
  title: string
  hint?: string
  err: string
  ok: string
  busy: boolean
  danger?: boolean
  disabled?: boolean
  onSubmit: () => void
  formRef: RefObject<HTMLFormElement | null>
  children: ReactNode
}) {
  return (
    <form
      ref={formRef}
      className="st-form"
      style={{ display: "contents" }}
      onSubmit={(e: FormEvent) => {
        e.preventDefault()
        if (!busy && !disabled) onSubmit()
      }}
    >
      <header className="md-h">
        <h3>{title}</h3>
        {hint ? <p>{hint}</p> : null}
      </header>
      <div className="md-b">
        {children}
        {err ? (
          <p className="hintline err" role="alert">
            {err}
          </p>
        ) : null}
      </div>
      <footer className="md-f">
        <button
          type="button"
          className="btn gray"
          onClick={() => void closeLayer()}
        >
          取消
        </button>
        <button
          type="submit"
          className={`btn ${danger ? "st-danger-btn" : "primary"}`}
          disabled={busy || disabled}
        >
          {busy ? "请稍候" : ok}
        </button>
      </footer>
    </form>
  )
}

function PasswordForm() {
  const ref = useFocusFirst()
  const [cur, setCur] = useState("")
  const [next, setNext] = useState("")
  const [again, setAgain] = useState("")
  const [err, setErr] = useState("")
  const [busy, setBusy] = useState(false)
  const submit = async () => {
    if (next.length < 8) return setErr("新密码至少 8 位。")
    if (next !== again) return setErr("两次输入的新密码不一样。")
    if (next === cur) return setErr("新密码不能和当前密码一样。")
    setBusy(true)
    setErr("")
    try {
      await changePassword(cur, next)
      void closeLayer()
      toast("密码已修改，其他设备已退出登录", "check")
    } catch (e) {
      setErr(errText(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <FormShell
      title="修改密码"
      hint="改好后，其他设备会退出登录，这台设备保持登录。"
      err={err}
      ok="修改"
      busy={busy}
      onSubmit={() => void submit()}
      formRef={ref}
    >
      <input
        className="input"
        type="password"
        autoComplete="current-password"
        placeholder="当前密码"
        aria-label="当前密码"
        maxLength={128}
        value={cur}
        onChange={(e) => setCur(e.target.value)}
      />
      <input
        className="input"
        type="password"
        autoComplete="new-password"
        placeholder="新密码（至少 8 位）"
        aria-label="新密码"
        maxLength={128}
        value={next}
        onChange={(e) => setNext(e.target.value)}
      />
      <input
        className="input"
        type="password"
        autoComplete="new-password"
        placeholder="再输一次新密码"
        aria-label="再输一次新密码"
        maxLength={128}
        value={again}
        onChange={(e) => setAgain(e.target.value)}
      />
    </FormShell>
  )
}

function EmailForm({
  current,
  onDone,
}: {
  current: string
  onDone: () => void
}) {
  const ref = useFocusFirst()
  const [email, setEmail] = useState("")
  const [pw, setPw] = useState("")
  const [err, setErr] = useState("")
  const [busy, setBusy] = useState(false)
  const submit = async () => {
    const v = email.trim()
    if (!EMAIL.test(v)) return setErr("邮箱格式不对。")
    if (v.toLowerCase() === current.toLowerCase())
      return setErr("这就是你现在的邮箱。")
    if (!pw) return setErr("请输入当前密码。")
    setBusy(true)
    setErr("")
    try {
      await changeEmail(v, pw)
      void closeLayer()
      onDone()
      toast("邮箱已修改，其他设备已退出登录", "check")
    } catch (e) {
      setErr(errText(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <FormShell
      title="修改邮箱"
      hint={`现在是 ${current}。以后用新邮箱登录；其他设备会退出登录。`}
      err={err}
      ok="修改"
      busy={busy}
      onSubmit={() => void submit()}
      formRef={ref}
    >
      <input
        className="input"
        type="email"
        autoComplete="email"
        placeholder="新邮箱"
        aria-label="新邮箱"
        maxLength={255}
        value={email}
        onChange={(e) => setEmail(e.target.value)}
      />
      <input
        className="input"
        type="password"
        autoComplete="current-password"
        placeholder="当前密码"
        aria-label="当前密码"
        maxLength={128}
        value={pw}
        onChange={(e) => setPw(e.target.value)}
      />
    </FormShell>
  )
}

const DELETE_WORD = "注销账号"

function DeleteForm({ onDeleted }: { onDeleted: () => void }) {
  const ref = useFocusFirst()
  const [v, setV] = useState("")
  const [err, setErr] = useState("")
  const [busy, setBusy] = useState(false)
  const submit = async () => {
    setBusy(true)
    setErr("")
    try {
      await UsersService.deleteUserMe({ throwOnError: true })
      await closeLayer(true)
      onDeleted()
    } catch (e) {
      setErr(errText(e))
      setBusy(false)
    }
  }
  return (
    <FormShell
      title="注销账号"
      hint="注销后无法恢复。主页资料、标签、记忆和「Tiro 眼中的你」立即清除，帖子和评论立即隐藏，其余个人信息在 15 天内删除或匿名化。你在群聊和私信里发过的消息仍对对方可见，显示为「已注销用户」；你创建的群会交给其他成员，组队卡删除，绑定的手机号和 Google 登录解除，会员权益随之终止。"
      err={err}
      ok="注销"
      busy={busy}
      danger
      disabled={v.trim() !== DELETE_WORD}
      onSubmit={() => void submit()}
      formRef={ref}
    >
      <input
        className="input"
        placeholder={`输入「${DELETE_WORD}」确认`}
        aria-label={`输入「${DELETE_WORD}」确认`}
        autoComplete="off"
        value={v}
        onChange={(e) => {
          setV(e.target.value)
          setErr("")
        }}
      />
    </FormShell>
  )
}

export function AccountScreen() {
  const me = useMe()
  const nav = useNav()
  const qc = useQueryClient()
  const navigate = useNavigate()
  const account = useAccount()
  const prof = useMyProfile()
  const signOut = useSignOut()
  const handle = prof.data?.handle ?? ""
  const link = handle ? profileLink(handle) : ""
  const email = account.data?.email || me.email

  const out = async () => {
    if (
      await confirmDialog({
        title: "退出登录？",
        msg: "这台设备上的缓存会一起清除。你的账号和内容都在服务器上，重新登录就能继续使用。",
        ok: "退出",
        danger: true,
      })
    )
      signOut()
  }
  const outEverywhere = async () => {
    if (
      !(await confirmDialog({
        title: "退出所有设备？",
        msg: "所有设备上的登录都会失效，包括这台设备。之后需要用邮箱和密码重新登录。",
        ok: "全部退出",
        danger: true,
      }))
    )
      return
    try {
      await revokeSessions()
      signOut()
    } catch (e) {
      toast(errText(e))
    }
  }
  const deleted = () => {
    signOutHere(qc)
    void navigate({ to: "/login" }).then(() => toast("账号已注销"))
  }

  return (
    <>
      <NavBar t="账号与安全" />
      <div className="scroll set-scroll">
        <div className="glist set">
          {handle ? (
            <>
              <div className="row">
                <span className="gi">
                  <Ico n="at" />
                </span>
                <span className="tx">
                  <b>Tiros 号</b>
                  <small>{handle}</small>
                </span>
                <button
                  type="button"
                  className="copy-btn"
                  onClick={() => copy(handle, "Tiros 号已复制")}
                >
                  复制
                </button>
              </div>
              <div className="row">
                <span className="gi">
                  <Ico n="link" />
                </span>
                <span className="tx">
                  <b>主页链接</b>
                  <small className="mono-s">
                    {link.replace(/^https?:\/\//, "")}
                  </small>
                </span>
                <button
                  type="button"
                  className="copy-btn"
                  onClick={() => copy(link, "链接已复制")}
                >
                  复制
                </button>
              </div>
              <NRow
                icon="qr"
                t="我的二维码"
                onClick={() => void nav.push({ n: "qr" })}
              />
            </>
          ) : (
            <NRow
              icon="at"
              t="Tiros 号"
              val={prof.isPending ? "" : "未设置"}
              sub="设置后别人才能找到和打开你的主页"
              onClick={() => void nav.push({ n: "editme" })}
            />
          )}
        </div>
        <div className="glist set">
          <NRow
            icon="idcard"
            t="邮箱"
            val={email}
            onClick={() =>
              openLayer(
                <Modal label="修改邮箱">
                  <EmailForm
                    current={email}
                    onDone={() =>
                      void qc.invalidateQueries({ queryKey: qk.me })
                    }
                  />
                </Modal>,
                "alert",
              )
            }
          />
          <NRow
            icon="key"
            t="修改密码"
            onClick={() =>
              openLayer(
                <Modal label="修改密码">
                  <PasswordForm />
                </Modal>,
                "alert",
              )
            }
          />
          <NRow
            icon="logout"
            t="退出所有设备"
            sub="丢了手机或在别人的电脑上登录过时使用"
            onClick={() => void outEverywhere()}
          />
        </div>
        <div className="glist set">
          <div className="row">
            <span className="gi">
              <Ico n="phone" />
            </span>
            <span className="tx">
              <b>已登录</b>
              <small>{email ? `这台设备 · ${email}` : "这台设备"}</small>
            </span>
            <button
              type="button"
              className="copy-btn"
              onClick={() => void out()}
            >
              退出
            </button>
          </div>
        </div>
        <div className="glist set">
          <button
            type="button"
            className="row center press danger"
            onClick={() =>
              openLayer(
                <Modal label="注销账号">
                  <DeleteForm onDeleted={deleted} />
                </Modal>,
                "alert",
              )
            }
          >
            <span className="tx" style={{ flex: "none" }}>
              <b>注销账号</b>
            </span>
          </button>
        </div>
        <p className="foot">注销不设其他条件，注销后无法恢复。</p>
      </div>
    </>
  )
}
