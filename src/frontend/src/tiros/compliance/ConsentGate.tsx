/* 隐私同意框: shown on first open to signed-out visitors, and to signed-in users whose accepted terms
   version is older than LEGAL_VERSION. 同意并继续 records the consent on the server (version + time);
   不同意 explains Tiros can't be used without it and leaves only the welcome page and the legal texts.
   Not shown on /terms, /privacy and shared public pages (/pa/...), so share links still open. */
import { useEffect, useState } from "react"
import { isLoggedIn } from "@/hooks/session"
import { LEGAL_VERSION } from "../auth/legalMeta"
import "./consent.css"

const KEY = "tiros.consent.v"
const DEV = "tiros.device"
const API = `${import.meta.env.VITE_API_URL ?? ""}/api/v1`

function deviceId() {
  let id = localStorage.getItem(DEV)
  if (!id) {
    id = crypto.randomUUID?.() ?? `${Date.now()}-${Math.random()}`
    localStorage.setItem(DEV, id)
  }
  return id
}

function skipPath(p: string) {
  return p === "/terms" || p === "/privacy" || p.startsWith("/pa/")
}

async function post(path: string, body: object, auth: boolean) {
  const headers: Record<string, string> = { "Content-Type": "application/json" }
  const token = localStorage.getItem("access_token")
  if (auth && token) headers.Authorization = `Bearer ${token}`
  return fetch(`${API}${path}`, {
    method: "POST",
    headers,
    body: JSON.stringify(body),
  })
}

export default function ConsentGate() {
  const [open, setOpen] = useState(false)
  const [refused, setRefused] = useState(false)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (skipPath(window.location.pathname)) return
    if ((localStorage.getItem(KEY) ?? "") >= LEGAL_VERSION && !isLoggedIn())
      return
    if (!isLoggedIn()) {
      setOpen(true)
      return
    }
    const token = localStorage.getItem("access_token")
    fetch(`${API}/compliance/me`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((me) => {
        if (me?.needs_consent) setOpen(true)
        else if (me) localStorage.setItem(KEY, LEGAL_VERSION)
      })
      .catch(() => {})
  }, [])

  if (!open) return null

  const agree = async () => {
    setBusy(true)
    const body = {
      version: LEGAL_VERSION,
      cross_border: true,
      device_id: deviceId(),
    }
    try {
      if (isLoggedIn()) await post("/compliance/consent", body, true)
      else await post("/compliance/consent/anonymous", body, false)
    } catch {
      /* offline: remembered here, asked again by the server next time */
    }
    localStorage.setItem(KEY, LEGAL_VERSION)
    setBusy(false)
    setOpen(false)
  }

  return (
    <div
      className="cg-back"
      role="dialog"
      aria-modal="true"
      aria-label="隐私保护提示"
    >
      <div className="cg-sheet">
        {refused ? (
          <>
            <h2>需要你的同意才能使用</h2>
            <p>
              不同意的话，Tiros 没法为你保存账号、发送消息，也没法让 Tiro
              记住你。你可以先看看介绍页，想好了再回来。
            </p>
            <div className="cg-btns">
              <button
                type="button"
                className="lg-btn ink press cg-pri"
                onClick={() => setRefused(false)}
              >
                再看看
              </button>
              <button
                type="button"
                className="lg-btn press cg-sec"
                onClick={() => {
                  setOpen(false)
                  localStorage.removeItem("access_token")
                  window.location.replace("/welcome")
                }}
              >
                {isLoggedIn() ? "退出登录，只看介绍页" : "只浏览介绍页"}
              </button>
            </div>
          </>
        ) : (
          <>
            <h2>使用 Tiros 前，请看一下</h2>
            <ul>
              <li>只存功能必需的数据，服务器在中国香港</li>
              <li>全程加密传输，随时可删除或注销</li>
            </ul>
            <p className="cg-links">
              详见 <a href="/terms">《用户协议》</a> 和{" "}
              <a href="/privacy">《隐私政策》</a>
            </p>
            <div className="cg-btns">
              <button
                type="button"
                className="lg-btn ink press cg-pri"
                disabled={busy}
                onClick={agree}
              >
                同意并继续
              </button>
              <button
                type="button"
                className="lg-btn press cg-sec"
                onClick={() => setRefused(true)}
              >
                不同意
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
