/* 会员和群套餐（后端 /billing）。在线支付还没开：下单走 wechatpay 会收到 503 PAYMENT_NOT_CONFIGURED，
   页面据此提示「在线支付即将开通」，引导用兑换码或联系我们。 */
import { useQuery } from "@tanstack/react-query"
import { authFetch } from "./base"

export interface UserLimits {
  agent_runs_per_day: number
  agent_tokens_per_day: number
  group_tiro_replies_per_day: number
  open_needs: number
  stickers: number
  people_results: number
}
export interface Product {
  sku: string
  plan: string
  name: string
  price_fen: number
  days: number
  unit: string
}
export interface Plans {
  products: Product[]
  free: UserLimits
  plus: UserLimits
  free_group_max_members: number
  community_plans: {
    plan: string
    name: string
    max_members: number
    features: string[]
  }[]
  payment_enabled: boolean
  contact: string
}
export interface MyPlan {
  plan: string
  plan_name: string
  ends_at: string | null
  limits: UserLimits
  usage: { agent_runs: number; group_tiro_replies: number; open_needs: number }
}
export interface Ent {
  id: string
  plan: string
  plan_name: string
  starts_at: string
  ends_at: string
}
export interface GroupPlan {
  community_id: string
  plans: Ent[]
  max_members: number
  member_count: number
  features: string[]
  can_manage: boolean
}

export const bk = {
  plans: ["tiros", "billing", "plans"] as const,
  me: ["tiros", "billing", "me"] as const,
  group: (cid: string) => ["tiros", "billing", "group", cid] as const,
}

/** JSON call; failures throw in the shape errorText() reads ({response:{status,data}}) */
async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await authFetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  })
  const data = await res.json().catch(() => null)
  if (!res.ok) throw { response: { status: res.status, data } }
  return data as T
}

export const usePlans = () =>
  useQuery({
    queryKey: bk.plans,
    queryFn: () => call<Plans>("/billing/plans"),
    staleTime: 30 * 60_000,
  })
export const useMyPlan = () =>
  useQuery({
    queryKey: bk.me,
    queryFn: () => call<MyPlan>("/billing/me"),
    staleTime: 60_000,
  })
export const useGroupPlan = (cid: string | undefined) =>
  useQuery({
    queryKey: bk.group(cid ?? ""),
    queryFn: () => call<GroupPlan>(`/billing/communities/${cid}`),
    enabled: !!cid,
    staleTime: 60_000,
  })

export const redeem = (code: string, communityId?: string) =>
  call<Ent>("/billing/redeem", {
    method: "POST",
    body: JSON.stringify({ code, community_id: communityId ?? null }),
  })

/** online payment; resolves false while 微信支付/支付宝 are not switched on yet */
export async function checkout(sku: string, communityId?: string) {
  try {
    await call("/billing/orders", {
      method: "POST",
      body: JSON.stringify({
        sku,
        provider: "wechatpay",
        community_id: communityId ?? null,
      }),
    })
    return true
  } catch (e) {
    if ((e as { response?: { status?: number } }).response?.status === 503)
      return false
    throw e
  }
}

/** member list as a CSV download (社团版、赛事版) */
export async function exportMembers(cid: string, name: string) {
  const res = await authFetch(`/billing/communities/${cid}/members.csv`)
  if (!res.ok) {
    const data = await res.json().catch(() => null)
    throw { response: { status: res.status, data } }
  }
  const url = URL.createObjectURL(await res.blob())
  const a = document.createElement("a")
  a.href = url
  a.download = `${name || "群"}成员.csv`
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 5000)
}

export const yuan = (fen: number) =>
  fen % 100 ? (fen / 100).toFixed(2) : String(fen / 100)

export const fmtDay = (iso: string | null) => {
  if (!iso) return ""
  const d = new Date(iso)
  return `${d.getFullYear()}年${d.getMonth() + 1}月${d.getDate()}日`
}
