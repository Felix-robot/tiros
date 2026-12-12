/* The agent's name and look (形象: shape, colour, material, hat), stored on the server in
   /agent/preferences/me (agent_name, agent_look). The last values seen are also kept on this device, so the bot
   does not flash the default look while the preference loads. Screens read them only through
   useAgentIdentity() and write only through saveAgentName() / saveAgentLook(). */
import type { QueryClient } from "@tanstack/react-query"
import { useEffect, useMemo } from "react"
import type { AgentLook } from "@/client"
import { type BotLook, parseLook } from "../../core/bot"
import { savePreference, usePreference } from "./data"

const KEY = "tiros-agent-look"
export const DEFAULT_NAME = "Tiro"
/** the default name before 12-12; Tiros is now the product's name, so a saved or cached "Tiros" shows as the default */
const OLD_DEFAULT = "Tiros"
export const NAME_MAX = 12

export interface AgentIdentity {
  name: string
  look: BotLook
}

function cached(): { name?: unknown; look?: unknown } | null {
  try {
    return JSON.parse(localStorage.getItem(KEY) ?? "null")
  } catch {
    return null
  }
}

function cleanName(raw: unknown): string {
  const v = typeof raw === "string" ? raw.trim().slice(0, NAME_MAX) : ""
  return v === OLD_DEFAULT ? "" : v
}

export function useAgentIdentity(): AgentIdentity {
  const pref = usePreference()
  const data = pref.data
  const fallback = data ? null : cached()
  const name =
    cleanName(data ? data.agent_name : fallback?.name) || DEFAULT_NAME
  const lookKey = JSON.stringify(
    parseLook(data ? data.agent_look : fallback?.look),
  )
  useEffect(() => {
    if (!data) return
    try {
      localStorage.setItem(
        KEY,
        JSON.stringify({ name, look: JSON.parse(lookKey) }),
      )
    } catch {
      /* storage full or blocked: the server copy still holds */
    }
  }, [data, name, lookKey])
  return useMemo(
    () => ({ name, look: JSON.parse(lookKey) as BotLook }),
    [name, lookKey],
  )
}

/** throws an Error with a readable message when the name is empty */
export async function saveAgentName(qc: QueryClient, name: string) {
  const v = name.trim().slice(0, NAME_MAX)
  if (!v) throw new Error("名称不能为空")
  await savePreference(qc, { agent_name: v })
}

export async function saveAgentLook(qc: QueryClient, look: BotLook) {
  await savePreference(qc, { agent_look: parseLook(look) as AgentLook })
}
