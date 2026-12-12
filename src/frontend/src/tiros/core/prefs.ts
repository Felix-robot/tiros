/* Device-local display preferences (look, accent, motion). Server data never lives here. */
import { useSyncExternalStore } from "react"

export type ThemeMode = "light" | "dark" | "system"
export interface Prefs {
  theme: ThemeMode
  accent: string
  motion: boolean
  /** chat text size step: 0 standard, 1 large */
  textSize: 0 | 1
}

const KEY = "tiros-ui"
const DEFAULTS: Prefs = {
  theme: "light",
  accent: "indigo",
  motion: true,
  textSize: 0,
}

function load(): Prefs {
  try {
    const raw = localStorage.getItem(KEY)
    if (raw) return { ...DEFAULTS, ...JSON.parse(raw) }
  } catch {
    /* private mode or bad JSON: defaults */
  }
  return { ...DEFAULTS }
}

let current = load()
const subs = new Set<() => void>()

export function getPrefs(): Prefs {
  return current
}

export function setPrefs(patch: Partial<Prefs>) {
  current = { ...current, ...patch }
  try {
    localStorage.setItem(KEY, JSON.stringify(current))
  } catch {
    /* storage full or blocked: keep in memory */
  }
  for (const f of subs) f()
}

export function usePrefs(): Prefs {
  return useSyncExternalStore(
    (f) => {
      subs.add(f)
      return () => subs.delete(f)
    },
    () => current,
  )
}
