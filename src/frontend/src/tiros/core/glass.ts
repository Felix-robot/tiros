/* Glisse material on every `.glass` element inside the phone, and press feedback on plain buttons
   (V9 mountGlass). React renders the class names; this attaches the material to whatever is in the DOM. */
import type { GlisseApi } from "../vendor/glisse"
import { reduce } from "./motion"

/* the renderer (~45 KB compressed) arrives after the first screen; until then `.glass` has its CSS look
   (tiros.css .glass:not(.lg-glass)) */
let Glisse: GlisseApi | null = null
let loading: Promise<GlisseApi> | null = null
const loadGlisse = () =>
  (loading ??= import("../vendor/glisse.js").then((m) => {
    Glisse = m.default
    return m.default
  }))

type GlassEl = HTMLElement & {
  _lg?: (() => void) | null
  _lgp?: (() => void) | null
}

const PRESSABLE =
  ".btn,.p-act,.pill-btn,.send,.ag-card,.xitem .ic,.d-btn,.pencil"

function mountAll(root: ParentNode) {
  if (!Glisse) return
  for (const node of root.querySelectorAll<GlassEl>(".glass")) {
    if (node._lg || !node.isConnected) continue
    const interactive = node.matches("button,a,[role=button]")
    try {
      node._lg = Glisse.glass(node, { interactive })
    } catch {
      node._lg = () => {}
    }
  }
}

function release(n: Node) {
  if (n.nodeType !== 1) return
  const el = n as GlassEl
  for (const x of [
    el,
    ...el.querySelectorAll<GlassEl>(".lg-glass,[style*='scale']"),
  ]) {
    if (x._lg) {
      x._lg()
      x._lg = null
    }
    if (x._lgp) {
      x._lgp()
      x._lgp = null
    }
  }
}

export function installGlass(phone: HTMLElement): () => void {
  const chromium = /Chrom(?:e|ium)\//.test(navigator.userAgent)
  phone.classList.toggle("refract", chromium)
  phone.classList.add("glisse")
  let queued = 0
  const mo = new MutationObserver((ms) => {
    for (const m of ms) {
      if (m.type === "attributes") {
        /* React rewrote a class list: keep the material's own class */
        const el = m.target as GlassEl
        if (
          el._lg &&
          !el.classList.contains("lg-glass") &&
          el.classList.contains("glass")
        )
          el.classList.add("lg-glass")
        continue
      }
      m.removedNodes.forEach(release)
      if (m.addedNodes.length && !queued)
        queued = requestAnimationFrame(() => {
          queued = 0
          mountAll(phone)
        })
    }
  })
  mo.observe(phone, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ["class"],
  })
  mountAll(phone)
  let alive = true
  void loadGlisse().then(() => alive && mountAll(phone))
  const onDown = (e: PointerEvent) => {
    const b = (e.target as Element | null)?.closest?.(
      PRESSABLE,
    ) as GlassEl | null
    if (!Glisse || !b || b._lgp || b.classList.contains("glass") || reduce())
      return
    try {
      b._lgp = Glisse.press(b)
    } catch {
      /* press feedback is decoration */
    }
  }
  phone.addEventListener("pointerdown", onDown, true)
  return () => {
    alive = false
    mo.disconnect()
    phone.removeEventListener("pointerdown", onDown, true)
    if (queued) cancelAnimationFrame(queued)
  }
}
