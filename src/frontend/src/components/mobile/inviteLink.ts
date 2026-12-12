const TOKEN = /^[A-Za-z0-9_-]{30,200}$/

export function inviteTokenFromInput(input: string): string | null {
  const value = input.trim()
  if (TOKEN.test(value)) return value
  try {
    const url = new URL(value, "https://tiros.local")
    const token = url.pathname === "/"
      ? url.searchParams.get("invite")
      : url.pathname.match(/^\/community-invites\/([A-Za-z0-9_-]{30,200})\/?$/)?.[1]
    return token && TOKEN.test(token) ? token : null
  } catch {
    return null
  }
}

export function inviteShareUrl(origin: string, token: string): string {
  if (!TOKEN.test(token)) throw Error("Invalid invite token")
  const url = new URL("/", origin)
  url.searchParams.set("invite", token)
  return url.toString()
}

// 6-character community codes (no 0/O/1/I), typed by hand or scanned from FRONTEND_HOST/join/<code>.
const CODE = /^[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{6}$/

export function inviteCodeFromInput(input: string): string | null {
  const value = input.trim()
  const typed = value.replace(/[\s-]/g, "").toUpperCase()
  if (CODE.test(typed)) return typed
  try {
    const url = new URL(value, "https://tiros.local")
    const code = (url.pathname === "/"
      ? url.searchParams.get("join")
      : url.pathname.match(/^\/join\/([A-Za-z0-9]{6})\/?$/)?.[1])?.toUpperCase()
    return code && CODE.test(code) ? code : null
  } catch {
    return null
  }
}

export function inviteCodeFromSearch(search: string): string | null {
  const value = new URLSearchParams(search).get("join")?.toUpperCase() ?? ""
  return CODE.test(value) ? value : null
}

export function inviteDaysLeft(expiresAt: string, now = Date.now()): number {
  const expiry = /Z$|[+-]\d\d:\d\d$/.test(expiresAt) ? expiresAt : `${expiresAt}Z`
  return Math.max(0, Math.ceil((Date.parse(expiry) - now) / 86400000))
}
