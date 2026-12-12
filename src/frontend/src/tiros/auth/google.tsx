/* 「使用 Google 账号登录」 with Google Identity Services: the standard white button on /login and /signup, and
   One Tap on /welcome and /login for people already signed in to Google in this browser.
   The script is loaded only on these pages. Where Google can't work the whole thing stays hidden, never a
   broken button: no client id from the server, WeChat's browser, the app shell, or the script not loaded within
   3 s (mainland without a VPN).
   A first Google sign-in with no account yet keeps the credential in sessionStorage and goes to /signup, which
   asks for the same consents as the email form before creating the account (SignupPage). */
import { useQueryClient } from "@tanstack/react-query"
import { useNavigate } from "@tanstack/react-router"
import { useCallback, useEffect, useRef, useState } from "react"
import { isWeChat } from "@/lib/platform"
import { loginWithGoogle } from "../api/authCalls"
import { usePublicConfig } from "../api/config"
import { errorText } from "../core/kit"

const GSI_SRC = "https://accounts.google.com/gsi/client"
const LOAD_MS = 3000
const PENDING = "tiros-google-pending"
/* Google ID tokens live an hour; leave room for the consent step's request */
const PENDING_MS = 50 * 60_000

type Credential = { credential?: string }
type GoogleId = {
  initialize(o: Record<string, unknown>): void
  renderButton(el: HTMLElement, o: Record<string, unknown>): void
  prompt(): void
  cancel(): void
}
type GoogleGlobal = { accounts?: { id?: GoogleId } }

function inAppShell(): boolean {
  const cap = (
    window as unknown as { Capacitor?: { isNativePlatform?: () => boolean } }
  ).Capacitor
  return (
    document.documentElement.dataset.shell === "app" ||
    !!cap?.isNativePlatform?.()
  )
}

/** Google sign-in can't work here at all (no point loading the script) */
export const googleBlocked = () =>
  typeof window === "undefined" || isWeChat || inAppShell()

let loading: Promise<GoogleId | null> | null = null

/** the GIS library, or null when it didn't arrive within 3 s (asked once per page load) */
function loadGsi(): Promise<GoogleId | null> {
  if (loading) return loading
  loading = new Promise((resolve) => {
    const ready = () =>
      (window as unknown as { google?: GoogleGlobal }).google?.accounts?.id ??
      null
    if (ready()) return resolve(ready())
    const timer = window.setTimeout(() => resolve(null), LOAD_MS)
    const s = document.createElement("script")
    s.src = GSI_SRC
    s.async = true
    s.onload = () => {
      window.clearTimeout(timer)
      resolve(ready())
    }
    s.onerror = () => {
      window.clearTimeout(timer)
      resolve(null)
    }
    document.head.appendChild(s)
  })
  return loading
}

/* one initialize per client id; the callback goes to whichever page is showing */
let initFor = ""
let onCredential: (credential: string) => void = () => {}

function init(id: GoogleId, clientId: string) {
  if (initFor === clientId) return
  initFor = clientId
  id.initialize({
    client_id: clientId,
    callback: (r: Credential) => {
      if (r.credential) onCredential(r.credential)
    },
    auto_select: false,
    cancel_on_tap_outside: true,
    context: "signin",
    ux_mode: "popup",
    itp_support: true,
    use_fedcm_for_prompt: true,
  })
}

/** the GIS library once it is usable here, else null (also while loading) */
function useGsi(): { id: GoogleId; clientId: string } | null {
  const clientId = usePublicConfig().data?.google_client_id ?? ""
  const [id, setId] = useState<GoogleId | null>(null)
  useEffect(() => {
    if (!clientId || googleBlocked()) return
    let live = true
    void loadGsi().then((g) => {
      if (!live || !g) return
      init(g, clientId)
      setId(g)
    })
    return () => {
      live = false
    }
  }, [clientId])
  return id && clientId ? { id, clientId } : null
}

export type GooglePending = {
  credential: string
  email: string
  name: string
  at: number
}

export function readGooglePending(): GooglePending | null {
  try {
    const p = JSON.parse(
      sessionStorage.getItem(PENDING) || "null",
    ) as GooglePending | null
    if (p?.credential && Date.now() - p.at < PENDING_MS) return p
  } catch {
    /* fall through */
  }
  clearGooglePending()
  return null
}

export function clearGooglePending() {
  try {
    sessionStorage.removeItem(PENDING)
  } catch {
    /* private mode */
  }
}

/** sends a Google credential to the server: signs in, or hands over to the consent step on /signup */
export function useGoogleCredential(onError: (text: string) => void) {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [busy, setBusy] = useState(false)
  const send = useCallback(
    async (
      credential: string,
      consent?: { terms_version: string; cross_border_consent: boolean },
    ) => {
      setBusy(true)
      onError("")
      try {
        const r = (await loginWithGoogle({ credential, ...consent })).data
        if (r.access_token) {
          clearGooglePending()
          localStorage.setItem("access_token", r.access_token)
          qc.clear()
          void navigate({ to: "/" })
          return
        }
        if (r.needs_consent) {
          try {
            sessionStorage.setItem(
              PENDING,
              JSON.stringify({
                credential,
                email: r.email ?? "",
                name: r.name ?? "",
                at: Date.now(),
              } satisfies GooglePending),
            )
          } catch {
            /* private mode: the consent step can't keep it */
          }
          void navigate({ to: "/signup" })
        }
      } catch (e) {
        onError(errorText(e))
      } finally {
        setBusy(false)
      }
    },
    [navigate, qc, onError],
  )
  return { send, busy }
}

/** the official Google button with an 「或」 line under it; renders nothing where Google can't work */
export function GoogleButton({
  text,
  onError,
}: {
  text: "signin_with" | "signup_with" | "continue_with"
  onError: (text: string) => void
}) {
  const gsi = useGsi()
  const box = useRef<HTMLDivElement>(null)
  const { send, busy } = useGoogleCredential(onError)
  const [shown, setShown] = useState(false)
  useEffect(() => {
    if (!gsi || !box.current) return
    onCredential = (c) => void send(c)
    const width = Math.min(400, Math.max(200, box.current.clientWidth))
    gsi.id.renderButton(box.current, {
      type: "standard",
      theme: "outline",
      size: "large",
      text,
      shape: "rectangular",
      logo_alignment: "center",
      width,
      locale: "zh_CN",
    })
    setShown(true)
  }, [gsi, text, send])
  if (!gsi) return null
  return (
    <div
      className={`lg-google${shown ? " in" : ""}${busy ? " wait" : ""}`}
      data-testid="google-signin"
    >
      <div ref={box} className="lg-gbtn" />
      <div className="lg-or">
        <span>或</span>
      </div>
    </div>
  )
}

/** Google One Tap for returning users (no auto sign-in; tapping outside closes it) */
export function GoogleOneTap({ onError }: { onError: (text: string) => void }) {
  const gsi = useGsi()
  const { send } = useGoogleCredential(onError)
  useEffect(() => {
    if (!gsi) return
    onCredential = (c) => void send(c)
    gsi.id.prompt()
    return () => gsi.id.cancel()
  }, [gsi, send])
  return null
}
