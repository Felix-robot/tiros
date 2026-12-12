import type { Prefs } from "./prefs"
import { THEMES } from "./themes"

export function isDark(p: Prefs): boolean {
  return (
    p.theme === "dark" ||
    (p.theme === "system" &&
      window.matchMedia("(prefers-color-scheme: dark)").matches)
  )
}

/** Writes the accent variables on the phone element and the page chrome colours (V9 applyTheme). */
export function applyTheme(phone: HTMLElement, p: Prefs, reduced: boolean) {
  const dark = isDark(p)
  phone.classList.toggle("dark", dark)
  const th = THEMES[p.accent] ?? THEMES.indigo
  const t = dark ? th.dark : th.light
  const map: Record<string, string> = {
    "--acc": t.acc,
    "--acc-text": t.text,
    "--acc-soft": t.soft,
    "--acc-tint": t.tint,
    "--acc-line": t.line,
    "--on-acc": t.on,
    "--acc-press": t.press,
  }
  for (const [k, v] of Object.entries(map)) phone.style.setProperty(k, v)
  phone.classList.toggle("rm", reduced)
  phone.classList.toggle("big-text", p.textSize === 1)
  phone.dataset.theme = dark ? "dark" : "light"
  /* index.html has one per system scheme; the app's own setting wins, so both get the same colour */
  const metas = [
    ...document.querySelectorAll<HTMLMetaElement>("meta[name=theme-color]"),
  ]
  if (!metas.length) {
    const meta = document.createElement("meta")
    meta.name = "theme-color"
    document.head.append(meta)
    metas.push(meta)
  }
  for (const meta of metas) meta.content = dark ? "#0E0E10" : "#F7F7F5"
  /* phones: the page behind the app (rubber-band overscroll, the strip under WeChat's title bar) is the app's
     own background; wider screens show the phone frame on a darker backdrop */
  const phoneSized = window.matchMedia("(max-width: 760px)").matches
  document.body.style.background = phoneSized
    ? dark
      ? "#0E0E10"
      : "#F7F7F5"
    : dark
      ? "#050506"
      : "#E2E2DF"
}
