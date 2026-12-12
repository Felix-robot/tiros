/* A one-line 「添加到主屏幕」 hint for people who use Tiros in Safari or Chrome: shown from the third visit
   (a visit = a browser session), on a root tab, a few seconds in; never in WeChat or other in-app browsers
   (they can't add to the home screen) and never when already opened from the home screen. Closing it is
   remembered for good; adding (Android's install prompt accepted, or opening standalone) ends it too.
   Android Chrome: if the browser offered its install prompt, the hint's 「安装」 opens it directly. */
import { useEffect, useState } from "react"
import { installPlatform, isStandalone } from "@/lib/platform"
import { Ico } from "./icons"
import { useNavState } from "./nav"

const VISITS = "tiros-visits"
const DISMISSED = "tiros-install-hint-off"
const SHOW_FROM_VISIT = 3
const DELAY = 4000

type InstallPrompt = Event & {
  prompt: () => Promise<void>
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>
}

let deferred: InstallPrompt | null = null
const listeners = new Set<() => void>()
if (typeof window !== "undefined") {
  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault()
    deferred = e as InstallPrompt
    for (const f of listeners) f()
  })
  window.addEventListener("appinstalled", () => {
    try {
      localStorage.setItem(DISMISSED, "installed")
    } catch {}
  })
}

/** counts this browser session as one visit (once per session); returns the visit number */
function countVisit(): number {
  try {
    let n = Number(localStorage.getItem(VISITS) || 0)
    if (!sessionStorage.getItem(VISITS)) {
      n += 1
      localStorage.setItem(VISITS, String(n))
      sessionStorage.setItem(VISITS, "1")
    }
    return n
  } catch {
    return 0
  }
}

function eligible(): "ios" | "android" | null {
  try {
    if (isStandalone()) {
      localStorage.setItem(DISMISSED, "standalone")
      return null
    }
    if (localStorage.getItem(DISMISSED)) return null
  } catch {
    return null
  }
  const p = installPlatform()
  if (!p) return null
  return countVisit() >= SHOW_FROM_VISIT ? p : null
}

export function InstallHint() {
  const nav = useNavState()
  const [platform] = useState(eligible)
  const [ready, setReady] = useState(false)
  const [gone, setGone] = useState(false)
  const [, rerender] = useState(0)

  useEffect(() => {
    if (!platform) return
    const t = window.setTimeout(() => setReady(true), DELAY)
    const f = () => rerender((n) => n + 1)
    listeners.add(f)
    return () => {
      window.clearTimeout(t)
      listeners.delete(f)
    }
  }, [platform])

  if (!platform || !ready || gone || nav.stack.length) return null

  const close = () => {
    setGone(true)
    try {
      localStorage.setItem(DISMISSED, "closed")
    } catch {}
  }
  const install = async () => {
    const p = deferred
    if (!p) return
    deferred = null
    await p.prompt()
    const r = await p.userChoice.catch(() => null)
    if (r?.outcome === "accepted") close()
  }

  const text =
    platform === "ios" ? (
      <>
        点底部 <b>分享</b> → <b>添加到主屏幕</b>
      </>
    ) : (
      <>
        点右上角 <b>⋮</b> → <b>添加到主屏幕</b>
      </>
    )

  return (
    <div
      className="install-hint"
      role="note"
      style={{
        position: "absolute",
        left: 12,
        right: 12,
        /* below the top bar and the Tiro mascot; the bottom has the composer and the tab bar */
        top: "calc(var(--ti) + 98px)",
        zIndex: 39,
        display: "flex",
        alignItems: "center",
        gap: 8,
        padding: "9px 8px 9px 14px",
        borderRadius: 14,
        background: "var(--surface)",
        color: "var(--ink-2)",
        boxShadow: "var(--sh-float)",
        fontSize: 13,
        lineHeight: "18px",
      }}
    >
      <span style={{ flex: 1, minWidth: 0 }}>
        <b style={{ color: "var(--ink)" }}>装到桌面</b>：{text}
      </span>
      {deferred && (
        <button
          type="button"
          className="press"
          onClick={() => void install()}
          style={{
            flex: "none",
            border: 0,
            borderRadius: 999,
            padding: "5px 12px",
            background: "var(--acc)",
            color: "var(--on-acc)",
            font: "inherit",
            fontWeight: 600,
          }}
        >
          安装
        </button>
      )}
      <button
        type="button"
        aria-label="不再提示"
        onClick={close}
        style={{
          flex: "none",
          display: "flex",
          border: 0,
          background: "none",
          color: "var(--muted)",
          padding: 4,
        }}
      >
        <Ico n="close" style={{ width: 16, height: 16 }} />
      </button>
    </div>
  )
}
