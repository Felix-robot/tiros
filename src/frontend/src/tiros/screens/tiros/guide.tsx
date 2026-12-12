/* The first-run guide and the 「完善资料」 entry on the Tiros page. The guide itself is in coach.ts. */
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useEffect, useState } from "react"
import type { AgentSessionPublic } from "@/client"
import { authFetch } from "../../api/base"
import { useMe, useMyProfile } from "../../api/me"
import { Ico } from "../../core/icons"
import { openPrompt } from "../../core/layers"
import { useNav, useNavState } from "../../core/nav"
import { Coach, guideDone, markGuideDone, profileIncomplete } from "./coach"
import { send } from "./runs"

/** whether my own profile still needs filling in; null while it loads */
export function useProfileIncomplete(): boolean | null {
  const prof = useMyProfile()
  if (prof.isPending || prof.isError) return null
  return profileIncomplete(prof.data)
}

/** start the guide once per account on this device, after the page and the profile have loaded */
export function useFirstRunGuide() {
  const nav = useNav()
  const me = useMe()
  const incomplete = useProfileIncomplete()
  /* wait until no page is on top (e.g. the group a QR code opened); starts once the user is back on the root */
  const onRoot = useNavState().stack.length === 0
  const local = !!me.id && guideDone(me.id)
  /* the account remembers it too, so a new device or a browser without storage doesn't replay it */
  const server = useQuery({
    queryKey: ["guide-done", me.id],
    enabled: !!me.id && !local,
    staleTime: Number.POSITIVE_INFINITY,
    queryFn: async () => {
      const res = await authFetch("/privacy/me")
      if (!res.ok) throw new Error(String(res.status))
      return !!((await res.json()) as { guide_done?: boolean }).guide_done
    },
  })
  useEffect(() => {
    if (
      !me.id ||
      incomplete === null ||
      local ||
      server.data === undefined ||
      !onRoot
    )
      return
    if (server.data) return void markGuideDone(me.id)
    Coach.start(nav, me.id, incomplete)
  }, [nav, me.id, incomplete, local, server.data, onRoot])
}

/** 重新查看新手引导 (设置, 帮助中心) */
export function useReplayGuide() {
  const nav = useNav()
  const me = useMe()
  const incomplete = useProfileIncomplete()
  return () => Coach.replay(nav, me.id, !!incomplete)
}

const nudgeKey = (uid: string) => `tiros.profileNudge.off.${uid}`

export async function promptAiCard(
  qc: ReturnType<typeof useQueryClient>,
  session: AgentSessionPublic | null,
) {
  const paragraph = await openPrompt({
    title: "一句话生成 AI 供需名片",
    placeholder:
      "用一段话随便聊聊：\n1. 你在做什么 / 擅长什么？\n2. 最近在找什么人或资源？\n3. 你能给大家提供什么帮助？",
    max: 600,
    multiline: true,
    ok: "AI 生成名片",
    hint: "Tiro 会自动提炼一句话介绍、标签和供需三板块，确认后即刻生效。",
    validate: (v) =>
      v.trim().length >= 6 ? null : "多写几个字，Tiro 才能帮你总结名片",
  })
  if (!paragraph?.trim()) return
  void send(qc, {
    session,
    text: `【生成我的名片】${paragraph.trim()}`,
  })
}

/** AI-Native onboarding card shown in empty Tiro chat when the user's profile is still empty */
export function AiCardStarter({
  agentName,
  session,
  disabled,
}: {
  agentName: string
  session: AgentSessionPublic | null
  disabled?: boolean
}) {
  const qc = useQueryClient()
  const nav = useNav()
  const [draft, setDraft] = useState("")
  const submit = () => {
    const t = draft.trim()
    if (t.length < 4 || disabled) return
    setDraft("")
    void send(qc, { session, text: `【生成我的名片】${t}` })
  }
  return (
    <div className="pa-onboard">
      <div className="pa-ob-hd">
        <span className="pa-ob-badge">
          <Ico n="spark" /> AI 供需名片
        </span>
        <b>和 {agentName} 聊几句，自动生成你的名片</b>
        <p>不用填复杂的表格，围绕下面 3 个问题随便写一段话就行：</p>
      </div>
      <ol className="pa-ob-qs">
        <li>你现在在做什么、擅长什么方向或技能？</li>
        <li>最近在找什么合作伙伴、队友或资源（需求）？</li>
        <li>你能给社群里的大家提供什么帮助（供给）？</li>
      </ol>
      <textarea
        className="pa-ob-ta"
        rows={3}
        maxLength={600}
        value={draft}
        disabled={disabled}
        placeholder="例：我是做独立开发的，擅长微信小程序和全栈开发，最近在找懂财务合规和校园推广的伙伴，可以帮大家看技术架构或做 MVP…"
        onChange={(e) => setDraft(e.target.value)}
      />
      <div className="pa-ob-acts">
        <button
          type="button"
          className="btn gray sm press"
          onClick={() => void nav.push({ n: "editme" })}
        >
          手动填表
        </button>
        <button
          type="button"
          className="btn primary sm press"
          disabled={disabled || draft.trim().length < 4}
          onClick={submit}
        >
          AI 总结生成名片
        </button>
      </div>
    </div>
  )
}

/** a chip above the composer while my profile is empty: opens AI card prompt or 编辑资料; × hides it on this device */
export function ProfileNudge({
  session = null,
}: {
  session?: AgentSessionPublic | null
}) {
  const qc = useQueryClient()
  const me = useMe()
  const incomplete = useProfileIncomplete()
  const [off, setOff] = useState(() => {
    try {
      return !!me.id && !!localStorage.getItem(nudgeKey(me.id))
    } catch {
      return false
    }
  })
  useEffect(() => {
    try {
      setOff(!!me.id && !!localStorage.getItem(nudgeKey(me.id)))
    } catch {
      /* private mode */
    }
  }, [me.id])
  if (!me.id || !incomplete || off) return null
  return (
    <span className="chip glass pa-nudge">
      <button
        type="button"
        className="pa-nudge-go"
        onClick={() => void promptAiCard(qc, session)}
      >
        <Ico n="spark" />
        一段话生成 AI 供需名片，方便群友对接
      </button>
      <button
        type="button"
        className="pa-nudge-x"
        aria-label="不再提示完善资料"
        onClick={() => {
          try {
            localStorage.setItem(nudgeKey(me.id), "1")
          } catch {
            /* private mode: hidden until the page reloads */
          }
          setOff(true)
        }}
      >
        <Ico n="close" />
      </button>
    </span>
  )
}
