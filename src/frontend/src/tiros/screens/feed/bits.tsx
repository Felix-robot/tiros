/* Small pieces shared by the 发现 screens: search-term highlight, long press, a debounced value. */
import {
  type MouseEvent,
  type PointerEvent,
  useEffect,
  useRef,
  useState,
} from "react"
import { phonePoint, suppressNextClick } from "../../core/layers"

/** the first match of q in text, marked (V9 hlt) */
export function Hl({ text, q }: { text: string; q?: string }) {
  const k = (q ?? "").trim()
  const i = k ? text.toLowerCase().indexOf(k.toLowerCase()) : -1
  if (i < 0) return <>{text}</>
  return (
    <>
      {text.slice(0, i)}
      <mark>{text.slice(i, i + k.length)}</mark>
      {text.slice(i + k.length)}
    </>
  )
}

/** long press (touch) or right click (mouse): calls back with the point in phone coordinates */
export function useLongPress(fire: (pt: { x: number; y: number }) => void) {
  const st = useRef<{ t: number; x: number; y: number } | null>(null)
  const firedAt = useRef(0)
  const clear = () => {
    if (st.current) window.clearTimeout(st.current.t)
    st.current = null
  }
  useEffect(
    () => () => {
      if (st.current) window.clearTimeout(st.current.t)
    },
    [],
  )
  return {
    onPointerDown: (e: PointerEvent<HTMLElement>) => {
      /* a mouse held down works too (WeChat PC has no touch and may keep the right click for itself) */
      if (!e.isPrimary || (e.pointerType === "mouse" && e.button !== 0)) return
      clear()
      const x = e.clientX
      const y = e.clientY
      st.current = {
        x,
        y,
        t: window.setTimeout(() => {
          st.current = null
          firedAt.current = Date.now()
          suppressNextClick()
          fire(phonePoint({ clientX: x, clientY: y }))
        }, 480),
      }
    },
    onPointerMove: (e: PointerEvent<HTMLElement>) => {
      const s = st.current
      if (s && Math.hypot(e.clientX - s.x, e.clientY - s.y) > 8) clear()
    },
    onPointerUp: clear,
    onPointerCancel: clear,
    onContextMenu: (e: MouseEvent<HTMLElement>) => {
      e.preventDefault()
      clear()
      if (Date.now() - firedAt.current < 900) return
      fire(phonePoint(e))
    },
  }
}

export function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value)
  useEffect(() => {
    const t = window.setTimeout(() => setV(value), ms)
    return () => window.clearTimeout(t)
  }, [value, ms])
  return v
}

export const fmtN = (n: number) => Number(n).toLocaleString("en-US")
