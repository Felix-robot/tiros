/* Sign-in, sign-up and password pages in the V9 look (wordmark, the cast of bots, the plain form).
   Accounts are email + password for this release; SMS and Apple sign-in come later. */
import "./auth.css"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Link, useNavigate } from "@tanstack/react-router"
import {
  type FormEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useMemo,
  useState,
} from "react"
import type { EmailCodeRequest, UserRegister } from "@/client"
import { LoginService, UsersService } from "../api/authCalls"
import { usePublicConfig } from "../api/config"
import { BotPic, type BotPicId } from "../core/botpic"
import { Ico } from "../core/icons"
import { errorText } from "../core/kit"
import { closeLayer, openLayer } from "../core/layers"
import { reduce } from "../core/motion"
import { TirosSurface } from "../core/surface"
import {
  clearGooglePending,
  GoogleButton,
  GoogleOneTap,
  type GooglePending,
  readGooglePending,
  useGoogleCredential,
} from "./google"
import { CONTACT, LEGAL_VERSION } from "./legalMeta"

const WORD = [
  "M12 21C30 15 52 15 72 18",
  "M42 19C41 40 41 60 43 80",
  "M93 43V80",
  "M118 43V80",
  "M118 59C120 47 131 41 145 43",
  "M196 61A19 19 0 1 1 158 61A19 19 0 1 1 196 61",
  "M246 47C240 40 223 40 219 49C215 58 245 60 244 71C243 82 221 84 212 75",
]

/** the wordmark: each letter one or two strokes, drawn in writing order once per install */
export function Wordmark({ cls = "" }: { cls?: string }) {
  const id = useMemo(() => `wm${Math.random().toString(36).slice(2, 8)}`, [])
  const [mode] = useState(() => {
    let seen = false
    try {
      seen =
        JSON.parse(localStorage.getItem("tiros-fx") || "{}").wordmark === true
      if (!seen)
        localStorage.setItem("tiros-fx", JSON.stringify({ wordmark: true }))
    } catch {
      seen = true
    }
    return seen || reduce() ? "done" : "write"
  })
  const [glint, setGlint] = useState(false)
  useEffect(() => {
    if (mode !== "write") return
    const t = window.setTimeout(() => setGlint(true), 1500)
    return () => window.clearTimeout(t)
  }, [mode])
  return (
    <svg
      className={`wordmark ${cls} ${mode}${glint ? " glint" : ""}`}
      viewBox="0 0 258 96"
      role="img"
      aria-label="Tiros"
    >
      <defs>
        <mask id={`${id}m`} maskUnits="userSpaceOnUse">
          <g
            fill="none"
            stroke="#fff"
            strokeWidth={15}
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            {WORD.map((d) => (
              <path key={d} d={d} />
            ))}
          </g>
          <circle cx={93} cy={23} r={8.6} fill="#fff" />
        </mask>
        <linearGradient id={`${id}g`} x1="0" x2="1" y1="0" y2="0">
          <stop offset="0" stopColor="#fff" stopOpacity="0" />
          <stop offset=".5" stopColor="#fff" stopOpacity=".9" />
          <stop offset="1" stopColor="#fff" stopOpacity="0" />
        </linearGradient>
      </defs>
      <g
        className="wm-ink"
        fill="none"
        stroke="currentColor"
        strokeWidth={15}
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        {WORD.map((d, i) => (
          <path
            key={d}
            className="wm-s"
            style={{ ["--i" as string]: i }}
            pathLength={1}
            d={d}
          />
        ))}
      </g>
      <circle className="wm-dot" cx={93} cy={23} r={8.6} fill="currentColor" />
      <g mask={`url(#${id}m)`}>
        <rect
          className="wm-glint"
          x={-120}
          y={0}
          width={90}
          height={96}
          fill={`url(#${id}g)`}
        />
      </g>
    </svg>
  )
}

/* the cast: pictures rendered from these looks (core/botpic.tsx) */
const CAST: {
  pic: BotPicId
  size: number
  x: number
  y: number
  rot: number
  brand?: boolean
}[] = [
  {
    pic: "blob",
    size: 132,
    x: -148,
    y: 138,
    rot: -10,
  },
  {
    pic: "clover",
    size: 118,
    x: 150,
    y: 116,
    rot: 12,
  },
  {
    pic: "cat",
    size: 70,
    x: -34,
    y: 54,
    rot: -6,
  },
  {
    pic: "pebble",
    size: 100,
    x: -104,
    y: 288,
    rot: -5,
  },
  {
    pic: "ghost",
    size: 90,
    x: 118,
    y: 282,
    rot: 7,
  },
  { pic: "brand", size: 156, x: 8, y: 196, rot: 0, brand: true },
]

function Cast() {
  return (
    <div className="lg-cast" aria-hidden="true">
      {CAST.map((c, i) => (
        <span
          key={c.pic}
          className="lg-bot in"
          style={{
            ["--x" as string]: `${c.x}px`,
            ["--y" as string]: `${c.y}px`,
            ["--r" as string]: `${c.rot}deg`,
            ["--bs" as string]: `${c.size}px`,
            zIndex: c.brand ? 5 : i,
          }}
        >
          <span className="lg-sq">
            <BotPic id={c.pic} size={c.size} phase={(i * 0.37) % 1} />
          </span>
        </span>
      ))}
    </div>
  )
}

function Check({
  on,
  set,
  label,
  children,
}: {
  on: boolean
  set: (v: boolean) => void
  label: string
  children: ReactNode
}) {
  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents lint/a11y/noStaticElementInteractions: tapping the sentence also ticks the box (the button itself is the keyboard target)
    <div
      className="lg-agree"
      onClick={(e) => {
        const t = e.target as HTMLElement
        if (!t.closest("button")) set(!on)
      }}
    >
      {/* biome-ignore lint/a11y/useSemanticElements: V9 draws its own check mark */}
      <button
        type="button"
        className={`lg-check${on ? " on" : ""}`}
        role="checkbox"
        aria-checked={on}
        aria-label={label}
        onClick={() => set(!on)}
      >
        <Ico n="check" />
      </button>
      <span>{children}</span>
    </div>
  )
}

/* the texts are fetched when first opened (they are most of the sign-in pages' weight otherwise) */
const openLegal = (kind: "terms" | "privacy") =>
  void import("./legal").then(({ LegalSheet }) =>
    openLayer(<LegalSheet kind={kind} />, "sheet"),
  )

export function LegalLinks() {
  return (
    <>
      <button
        type="button"
        className="lg-link"
        onClick={() => openLegal("terms")}
      >
        用户协议
      </button>{" "}
      和{" "}
      <button
        type="button"
        className="lg-link"
        onClick={() => openLegal("privacy")}
      >
        隐私政策
      </button>
    </>
  )
}

function Agree({ on, set }: { on: boolean; set: (v: boolean) => void }) {
  return (
    <Check on={on} set={set} label="同意用户协议和隐私政策">
      我已阅读并同意 <LegalLinks />
    </Check>
  )
}

function LgField({ children }: { children: ReactNode }) {
  return <div className="lg-field">{children}</div>
}

function AuthFrame({
  children,
  cast = true,
  label,
}: {
  children: ReactNode
  cast?: boolean
  label: string
}) {
  return (
    <TirosSurface>
      <section className="login" aria-label={label}>
        <div className="lg-top">
          <Wordmark cls="lg-wm" />
        </div>
        {cast ? <Cast /> : <div className="lg-cast" />}
        {children}
      </section>
    </TirosSurface>
  )
}

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/
const CODE = /^\d{6}$/

type ApiError = {
  response?: {
    status?: number
    data?: { code?: string }
    headers?: Record<string, string | undefined>
  }
}

/** asks the server to email a 6-digit code; counts down until it may be asked again */
function useEmailCode(purpose: EmailCodeRequest["purpose"]) {
  const [until, setUntil] = useState(0)
  const [now, setNow] = useState(() => Date.now())
  const [sent, setSent] = useState(false)
  useEffect(() => {
    if (until <= now) return
    const t = window.setTimeout(() => setNow(Date.now()), 250)
    return () => window.clearTimeout(t)
  }, [until, now])
  const m = useMutation({
    mutationFn: (email: string) =>
      LoginService.requestEmailCode({
        body: { email, purpose },
        throwOnError: true,
      }),
  })
  const wait = useCallback((seconds: number) => {
    const t = Date.now()
    setNow(t)
    setUntil(t + seconds * 1000)
  }, [])
  const send = (email: string, onError: (text: string) => void) =>
    m.mutate(email, {
      onSuccess: (r) => {
        setSent(true)
        wait(r.data.resend_after || 60)
      },
      onError: (e) => {
        const res = (e as ApiError).response
        if (res?.data?.code === "EMAIL_CODE_COOLDOWN") {
          setSent(true)
          wait(Number(res.headers?.["retry-after"]) || 60)
        }
        onError(errorText(e))
      },
    })
  const left = Math.max(0, Math.ceil((until - now) / 1000))
  return { send, left, sent, pending: m.isPending }
}

function SendCode({
  code,
  email,
  onError,
}: {
  code: ReturnType<typeof useEmailCode>
  email: string
  onError: (text: string) => void
}) {
  const ready = EMAIL.test(email.trim())
  return (
    <button
      type="button"
      className={`lg-send${code.pending ? " wait" : ""}`}
      disabled={!ready || code.left > 0 || code.pending}
      onClick={() => {
        onError("")
        code.send(email.trim(), onError)
      }}
    >
      {code.left > 0
        ? `${code.left} 秒后重发`
        : code.sent
          ? "重新发送"
          : "发送验证码"}
    </button>
  )
}

function CodeField({
  value,
  set,
}: {
  value: string
  set: (v: string) => void
}) {
  return (
    <LgField>
      <input
        inputMode="numeric"
        autoComplete="one-time-code"
        placeholder="验证码（6 位数字）"
        aria-label="邮箱验证码"
        maxLength={6}
        value={value}
        onChange={(e) => set(e.target.value.replace(/\D/g, "").slice(0, 6))}
      />
    </LgField>
  )
}

async function signIn(email: string, password: string) {
  const r = await LoginService.loginAccessToken({
    body: { username: email, password },
    throwOnError: true,
  })
  localStorage.setItem("access_token", r.data.access_token)
}

export function LoginPage() {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [email, setEmail] = useState("")
  const [pw, setPw] = useState("")
  const [agreed, setAgreed] = useState(false)
  const [err, setErr] = useState("")
  const m = useMutation({
    mutationFn: () => signIn(email.trim(), pw),
    onSuccess: () => {
      qc.clear()
      void navigate({ to: "/" })
    },
    onError: (e) => {
      const any = e as { response?: { status?: number } }
      setErr(any.response?.status === 400 ? "邮箱或密码不对" : errorText(e))
    },
  })
  const ok = EMAIL.test(email.trim()) && pw.length >= 8
  const submit = (e: FormEvent) => {
    e.preventDefault()
    setErr("")
    if (!agreed) {
      setErr("请先阅读并同意用户协议和隐私政策")
      return
    }
    if (ok) m.mutate()
  }
  return (
    <AuthFrame label="登录 Tiros">
      <GoogleOneTap onError={setErr} />
      <form className="lg-form" onSubmit={submit}>
        <GoogleButton text="signin_with" onError={setErr} />
        <LgField>
          <input
            type="email"
            autoComplete="email"
            placeholder="邮箱"
            aria-label="邮箱"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </LgField>
        <div style={{ height: 10 }} />
        <LgField>
          <input
            type="password"
            autoComplete="current-password"
            placeholder="密码"
            aria-label="密码"
            value={pw}
            onChange={(e) => setPw(e.target.value)}
          />
        </LgField>
        <p className="lg-err" role="alert">
          {err}
        </p>
        <Agree on={agreed} set={setAgreed} />
        <button
          type="submit"
          className={`lg-btn ink press${m.isPending ? " wait" : ""}`}
          disabled={!ok}
          style={{ marginTop: 16 }}
        >
          {m.isPending ? "正在登录…" : "登录"}
        </button>
        <div className="lg-or">
          <span>还没有账号</span>
        </div>
        <Link to="/signup" className="lg-btn apple press">
          注册新账号
        </Link>
        <Link to="/recover-password" className="lg-local">
          忘记密码
        </Link>
      </form>
    </AuthFrame>
  )
}

/** the consent step of a first Google sign-in: same consents as the email form, then the account is created */
function GoogleConsent({
  pending,
  onCancel,
}: {
  pending: GooglePending
  onCancel: () => void
}) {
  const [agreed, setAgreed] = useState(false)
  const [abroad, setAbroad] = useState(false)
  const [err, setErr] = useState("")
  const { send, busy } = useGoogleCredential(setErr)
  const submit = (e: FormEvent) => {
    e.preventDefault()
    setErr("")
    if (!agreed) {
      setErr("请先确认年满 18 周岁，并阅读同意用户协议和隐私政策")
      return
    }
    if (!abroad) {
      setErr("Tiros 的服务器在中国香港，需要你单独同意后才能注册")
      return
    }
    void send(pending.credential, {
      terms_version: LEGAL_VERSION,
      cross_border_consent: true,
    })
  }
  return (
    <form className="lg-form" onSubmit={submit}>
      <div className="lg-gwho">
        <span className="lg-gwho-k">用 Google 账号注册</span>
        {pending.name ? <b>{pending.name}</b> : null}
        <span className="lg-gwho-e">{pending.email}</span>
      </div>
      <p className="lg-err" role="alert">
        {err}
      </p>
      <Check
        on={agreed}
        set={setAgreed}
        label="确认年满 18 周岁并同意用户协议和隐私政策"
      >
        我已年满 18 周岁，已阅读并同意 <LegalLinks />
      </Check>
      <Check on={abroad} set={setAbroad} label="单独同意个人信息存储在中国香港">
        单独同意：我的个人信息存储在位于中国香港的服务器上（见隐私政策「存储地点和跨境」）
      </Check>
      <button
        type="submit"
        className={`lg-btn ink press${busy ? " wait" : ""}`}
        style={{ marginTop: 16 }}
      >
        {busy ? "正在注册…" : "同意并进入"}
      </button>
      <button type="button" className="lg-local" onClick={onCancel}>
        改用邮箱注册
      </button>
    </form>
  )
}

export function SignupPage() {
  const [pending, setPending] = useState(readGooglePending)
  if (pending)
    return (
      <AuthFrame label="注册 Tiros">
        <GoogleConsent
          pending={pending}
          onCancel={() => {
            clearGooglePending()
            setPending(null)
          }}
        />
      </AuthFrame>
    )
  return <EmailSignup />
}

function EmailSignup() {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const needCode = usePublicConfig().data?.email_code_required === true
  const sender = useEmailCode("signup")
  const [name, setName] = useState("")
  const [email, setEmail] = useState("")
  const [code, setCode] = useState("")
  const [pw, setPw] = useState("")
  const [agreed, setAgreed] = useState(false)
  const [abroad, setAbroad] = useState(false)
  const [err, setErr] = useState("")
  const m = useMutation({
    mutationFn: async () => {
      const body: UserRegister = {
        email: email.trim(),
        password: pw,
        full_name: name.trim() || null,
        terms_version: LEGAL_VERSION,
        cross_border_consent: true,
        ...(needCode ? { email_code: code } : {}),
      }
      await UsersService.registerUser({ body, throwOnError: true })
      await signIn(email.trim(), pw)
    },
    onSuccess: () => {
      qc.clear()
      void navigate({ to: "/" })
    },
    onError: (e) => {
      const res = (e as ApiError).response
      /* a plain 400 is the taken address; the code errors carry their own sentence */
      setErr(
        res?.status === 400 && !res.data?.code?.startsWith("EMAIL_")
          ? "这个邮箱已经注册过了，可以直接登录"
          : errorText(e),
      )
    },
  })
  const ok =
    name.trim().length >= 1 &&
    EMAIL.test(email.trim()) &&
    pw.length >= 8 &&
    (!needCode || CODE.test(code))
  const submit = (e: FormEvent) => {
    e.preventDefault()
    setErr("")
    if (!agreed) {
      setErr("请先确认年满 18 周岁，并阅读同意用户协议和隐私政策")
      return
    }
    if (!abroad) {
      setErr("Tiros 的服务器在中国香港，需要你单独同意后才能注册")
      return
    }
    if (ok) m.mutate()
  }
  return (
    <AuthFrame label="注册 Tiros">
      <form className="lg-form" onSubmit={submit}>
        <GoogleButton text="signup_with" onError={setErr} />
        <LgField>
          <input
            autoComplete="nickname"
            placeholder="名字（别人看到的称呼）"
            aria-label="名字"
            maxLength={40}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </LgField>
        <div style={{ height: 10 }} />
        <LgField>
          <input
            type="email"
            autoComplete="email"
            placeholder="邮箱"
            aria-label="邮箱"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
          {needCode ? (
            <SendCode code={sender} email={email} onError={setErr} />
          ) : null}
        </LgField>
        {needCode ? (
          <>
            <div style={{ height: 10 }} />
            <CodeField value={code} set={setCode} />
          </>
        ) : null}
        <div style={{ height: 10 }} />
        <LgField>
          <input
            type="password"
            autoComplete="new-password"
            placeholder="密码（至少 8 位）"
            aria-label="密码"
            value={pw}
            onChange={(e) => setPw(e.target.value)}
          />
        </LgField>
        {needCode && sender.sent && !err ? (
          <p className="lg-note">
            验证码已发到邮箱（发件人 Tiros），30 分钟内有效。没收到请先查「垃圾箱 /
            广告邮件」；60 秒后点「重新发送」会自动切换备用发件通道。
          </p>
        ) : null}
        <p className="lg-err" role="alert">
          {err}
        </p>
        <Check
          on={agreed}
          set={setAgreed}
          label="确认年满 18 周岁并同意用户协议和隐私政策"
        >
          我已年满 18 周岁，已阅读并同意 <LegalLinks />
        </Check>
        <Check
          on={abroad}
          set={setAbroad}
          label="单独同意个人信息存储在中国香港"
        >
          单独同意：我的个人信息存储在位于中国香港的服务器上（见隐私政策「存储地点和跨境」）
        </Check>
        <button
          type="submit"
          className={`lg-btn ink press${m.isPending ? " wait" : ""}`}
          disabled={!ok}
          style={{ marginTop: 16 }}
        >
          {m.isPending ? "正在注册…" : "注册并进入"}
        </button>
        <Link to="/login" className="lg-local">
          已有账号，去登录
        </Link>
      </form>
    </AuthFrame>
  )
}

export function RecoverPage() {
  const navigate = useNavigate()
  const cfg = usePublicConfig().data
  const sender = useEmailCode("reset")
  const [email, setEmail] = useState("")
  const [code, setCode] = useState("")
  const [pw, setPw] = useState("")
  const [done, setDone] = useState(false)
  const [err, setErr] = useState("")
  const m = useMutation({
    mutationFn: () =>
      LoginService.resetPasswordWithCode({
        body: { email: email.trim(), code, new_password: pw },
        throwOnError: true,
      }),
    onSuccess: () => setDone(true),
    onError: (e) => setErr(errorText(e)),
  })
  const ok = EMAIL.test(email.trim()) && CODE.test(code) && pw.length >= 8
  const plain = {
    height: "auto",
    marginBottom: 16,
    fontSize: "var(--t-body)",
    color: "var(--ink-2)",
  } as const
  return (
    <AuthFrame label="找回密码">
      <form
        className="lg-form"
        onSubmit={(e) => {
          e.preventDefault()
          setErr("")
          if (ok) m.mutate()
        }}
      >
        {cfg && cfg.emails_enabled === false ? (
          <p className="lg-carrier" style={plain}>
            找回密码邮件还没有开通。请用注册时的邮箱写信到 {CONTACT}，说明你的
            Tiros 名字，我们核实后帮你重置密码。
          </p>
        ) : done ? (
          <>
            <p className="lg-carrier" style={plain}>
              密码已重置，请用新密码登录。
            </p>
            <button
              type="button"
              className="lg-btn ink press"
              onClick={() => void navigate({ to: "/login" })}
            >
              去登录
            </button>
          </>
        ) : (
          <>
            <LgField>
              <input
                type="email"
                autoComplete="email"
                placeholder="注册时用的邮箱"
                aria-label="邮箱"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
              <SendCode code={sender} email={email} onError={setErr} />
            </LgField>
            <div style={{ height: 10 }} />
            <CodeField value={code} set={setCode} />
            <div style={{ height: 10 }} />
            <LgField>
              <input
                type="password"
                autoComplete="new-password"
                placeholder="新密码（至少 8 位）"
                aria-label="新密码"
                value={pw}
                onChange={(e) => setPw(e.target.value)}
              />
            </LgField>
            {sender.sent && !err ? (
              <p className="lg-note">
                如果这个邮箱注册过 Tiros，验证码已发出，30
                分钟内有效。没收到请看看垃圾箱
              </p>
            ) : null}
            <p className="lg-err" role="alert">
              {err}
            </p>
            <button
              type="submit"
              className={`lg-btn ink press${m.isPending ? " wait" : ""}`}
              disabled={!ok}
              style={{ marginTop: 16 }}
            >
              {m.isPending ? "正在重置…" : "重置密码"}
            </button>
          </>
        )}
        {done ? null : (
          <Link to="/login" className="lg-local">
            返回登录
          </Link>
        )}
      </form>
    </AuthFrame>
  )
}

export function ResetPage() {
  const navigate = useNavigate()
  const token = useMemo(
    () => new URLSearchParams(window.location.search).get("token") ?? "",
    [],
  )
  const [pw, setPw] = useState("")
  const [pw2, setPw2] = useState("")
  const [err, setErr] = useState("")
  const m = useMutation({
    mutationFn: () =>
      LoginService.resetPassword({
        body: { token, new_password: pw },
        throwOnError: true,
      }),
    onSuccess: () => void navigate({ to: "/login" }),
    onError: (e) => setErr(errorText(e)),
  })
  const ok = pw.length >= 8 && pw === pw2 && !!token
  return (
    <AuthFrame label="设置新密码">
      <form
        className="lg-form"
        onSubmit={(e) => {
          e.preventDefault()
          setErr(pw !== pw2 ? "两次输入的密码不一样" : "")
          if (ok) m.mutate()
        }}
      >
        {!token ? (
          <p className="lg-err">链接不完整，请从邮件里重新打开。</p>
        ) : null}
        <LgField>
          <input
            type="password"
            autoComplete="new-password"
            placeholder="新密码（至少 8 位）"
            aria-label="新密码"
            value={pw}
            onChange={(e) => setPw(e.target.value)}
          />
        </LgField>
        <div style={{ height: 10 }} />
        <LgField>
          <input
            type="password"
            autoComplete="new-password"
            placeholder="再输入一次"
            aria-label="确认新密码"
            value={pw2}
            onChange={(e) => setPw2(e.target.value)}
          />
        </LgField>
        <p className="lg-err" role="alert">
          {err}
        </p>
        <button
          type="submit"
          className={`lg-btn ink press${m.isPending ? " wait" : ""}`}
          disabled={!ok}
          style={{ marginTop: 10 }}
        >
          设置新密码
        </button>
        <Link
          to="/login"
          className="lg-local"
          onClick={() => void closeLayer(true)}
        >
          返回登录
        </Link>
      </form>
    </AuthFrame>
  )
}
