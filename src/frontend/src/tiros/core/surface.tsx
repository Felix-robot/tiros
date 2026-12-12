/* The phone surface every Tiros page sits in (framed on a desktop, full screen on a phone), and the styles
   it needs. Kept apart from App.tsx so the signed-out pages (welcome, sign-in, legal) load without the app. */
import "../styles/glisse-base.css"
import "../styles/tiros.css"
import "../styles/app.css"
import { type ReactNode, useEffect, useLayoutEffect, useRef } from "react"
import { installGlass } from "./glass"
import { LayerHost, ToastHost } from "./layers"
import { reduce } from "./motion"
import { usePrefs } from "./prefs"
import { applyTheme } from "./theme"

/** the device draws Chinese with a font of its own: true unless two different characters render the same
    (both as the missing-glyph box) or not at all */
function hasCjkFont() {
  try {
    const c = document.createElement("canvas")
    c.width = c.height = 24
    const g = c.getContext("2d", { willReadFrequently: true })
    if (!g) return true
    g.font = "20px sans-serif"
    g.textBaseline = "top"
    const ink = (ch: string) => {
      g.clearRect(0, 0, 24, 24)
      g.fillText(ch, 2, 2)
      return g.getImageData(0, 0, 24, 24).data
    }
    const a = ink("汉")
    const b = ink("说")
    let on = 0
    let diff = 0
    for (let i = 3; i < a.length; i += 4) {
      if (a[i]) on++
      if (a[i] !== b[i]) diff++
    }
    return on > 10 && diff > 10
  } catch {
    return true
  }
}

/* Tiros Sans (styles/fonts.css, ~1.2 MB in 14 parts) is only a fallback: phones and computers that already
   have a Chinese font (PingFang, YaHei, Noto CJK, HarmonyOS Sans, MiSans …) never download it. */
let fontsChecked = false
export function loadFallbackFonts() {
  if (fontsChecked) return
  fontsChecked = true
  if (!hasCjkFont()) void import("../styles/fonts.css")
}

/** fit the 402×874 phone into a desktop window; on a phone it is the whole screen */
export function fitPhone(phone: HTMLElement) {
  const fr = phone.parentElement
  const st = fr?.parentElement
  if (!fr || !st) return
  if (window.matchMedia("(max-width:760px)").matches) {
    fr.style.cssText = ""
    phone.style.removeProperty("--fs")
    return
  }
  const k = Math.min(
    1,
    (st.clientWidth - 60) / 402,
    (st.clientHeight - 60) / 874,
  )
  fr.style.setProperty("--fw", `${402 * k}px`)
  fr.style.setProperty("--fh", `${874 * k}px`)
  phone.style.setProperty("--fs", String(k))
}

/** pages outside the signed-in app (sign-in, join links, shared agents) use the same surface, without tabs;
    children go straight into the phone (wrap a normal page in <div id="stage"><section className="screen">) */
export function TirosSurface({ children }: { children: ReactNode }) {
  const prefs = usePrefs()
  const phoneRef = useRef<HTMLDivElement>(null)
  loadFallbackFonts()
  useLayoutEffect(() => {
    const ph = phoneRef.current
    if (ph) applyTheme(ph, prefs, reduce())
  }, [prefs])
  useEffect(() => {
    const ph = phoneRef.current
    if (!ph) return
    const off = installGlass(ph)
    const fit = () => fitPhone(ph)
    fit()
    window.addEventListener("resize", fit)
    return () => {
      off()
      window.removeEventListener("resize", fit)
    }
  }, [])
  return (
    <main className="app-stage">
      <div className="phone-frame">
        <div className="phone" ref={phoneRef}>
          {children}
          <LayerHost />
          <ToastHost />
        </div>
      </div>
    </main>
  )
}
