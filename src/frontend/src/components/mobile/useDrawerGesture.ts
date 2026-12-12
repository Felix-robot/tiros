import { useEffect } from "react"
import { flushSync } from "react-dom"

export function useDrawerGesture(
  enabled: boolean,
  setOpen: (v: boolean) => void,
) {
  // Attach to the document so the original touch stays tracked when the modal mounts.
  useEffect(() => {
    const root = document.documentElement
    let gesture: {
      x: number
      y: number
      closing: boolean
      active: boolean
      width: number
      start: number
    } | null = null
    function clear() {
      delete root.dataset.drawerPan
      root.style.removeProperty("--drawer-offset")
    }
    function start(e: TouchEvent) {
      const t = e.touches[0],
        el = e.target as Element
      if (e.touches.length !== 1 || el.closest(".drag-handle")) return
      const panel = document.querySelector<HTMLElement>(
        ".ti-drawer[data-state=open]",
      )
      const closing = !!panel?.contains(el)
      const app = document.querySelector(".ti-app")?.getBoundingClientRect()
      if (
        !closing &&
        (!enabled ||
          panel ||
          !app ||
          !el.closest(".ti-app") ||
          t.clientX - app.left > 30)
      )
        return
      gesture = {
        x: t.clientX,
        y: t.clientY,
        closing,
        active: false,
        width: panel?.offsetWidth ?? Math.min(innerWidth * 0.9, 420),
        start: performance.now(),
      }
    }
    function move(e: TouchEvent) {
      if (!gesture || e.touches.length !== 1) return
      const t = e.touches[0],
        dx = t.clientX - gesture.x,
        dy = t.clientY - gesture.y
      const distance = gesture.closing ? -dx : dx
      if (!gesture.active) {
        if (Math.abs(dy) > 9 && Math.abs(dy) > Math.abs(dx)) {
          gesture = null
          return
        }
        if (distance < 7) return
        gesture.active = true
        root.dataset.drawerPan = "drag"
        if (!gesture.closing) flushSync(() => setOpen(true))
      }
      if (e.cancelable) e.preventDefault()
      const offset = gesture.closing ? dx : dx - gesture.width
      root.style.setProperty(
        "--drawer-offset",
        Math.max(-gesture.width, Math.min(0, offset)) + "px",
      )
    }
    function finish(e: TouchEvent) {
      if (!gesture) return
      const g = gesture
      gesture = null
      if (!g.active) return
      const distance =
        (e.changedTouches[0].clientX - g.x) * (g.closing ? -1 : 1)
      const passed =
        e.type !== "touchcancel" &&
        (distance > g.width * 0.32 ||
          (distance > 30 &&
            distance / Math.max(1, performance.now() - g.start) > 0.28))
      const keep = g.closing ? !passed : passed
      const panel = document.querySelector<HTMLElement>(".ti-drawer")
      if (!panel) {
        clear()
        return
      }
      const x = getComputedStyle(panel).transform
      clear()
      if (!keep) {
        panel.style.setProperty("--release-x", x)
        flushSync(() => setOpen(false))
      } else if (
        !document.querySelector(".quiet") &&
        !matchMedia("(prefers-reduced-motion: reduce)").matches
      ) {
        panel.animate([{ transform: x }, { transform: "translateX(0)" }], {
          duration: 320,
          easing: "cubic-bezier(.18,1.14,.28,1)",
        })
      }
    }
    document.addEventListener("touchstart", start, { passive: true })
    document.addEventListener("touchmove", move, { passive: false })
    document.addEventListener("touchend", finish)
    document.addEventListener("touchcancel", finish)
    return () => {
      clear()
      document.removeEventListener("touchstart", start)
      document.removeEventListener("touchmove", move)
      document.removeEventListener("touchend", finish)
      document.removeEventListener("touchcancel", finish)
    }
  }, [enabled, setOpen])
}
