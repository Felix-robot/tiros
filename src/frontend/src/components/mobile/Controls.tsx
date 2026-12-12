import * as Dialog from "@radix-ui/react-dialog"
import { ArrowUp, ChevronLeft, FileText, Mic, X } from "lucide-react"
import { useEffect, useRef, useState, type ReactNode, type Ref } from "react"
import { readMedia, type Note } from "./model"

export function IconButton({
  label,
  children,
  onClick,
  accent = false,
}: {
  label: string
  children: ReactNode
  onClick: () => void
  accent?: boolean
}) {
  return (
    <button
      type="button"
      className={"round-button" + (accent ? " accent" : "")}
      aria-label={label}
      onClick={onClick}
    >
      {children}
    </button>
  )
}

export function Top({
  title,
  back,
  right,
}: {
  title: string
  back: () => void
  right?: ReactNode
}) {
  return (
    <header className="ti-top">
      <IconButton label="返回" onClick={back}>
        <ChevronLeft />
      </IconButton>
      <strong>{title}</strong>
      <div className="top-end">{right}</div>
    </header>
  )
}

export function Cat({
  tone = 0,
  large = false,
}: {
  tone?: number
  large?: boolean
}) {
  return (
    <img
      className={large ? "cat large" : "cat"}
      style={{
        filter: [
          "none",
          "sepia(.25) saturate(1.1)",
          "saturate(.65) hue-rotate(14deg)",
        ][tone],
      }}
      src="/assets/images/tiro-traveler.webp"
      alt="Tiros"
    />
  )
}

export function PaBadge({
  tone,
  label,
  onClick,
}: {
  tone: number
  label: string
  onClick: () => void
}) {
  return (
    <button className="pa-badge" aria-label={label} onClick={onClick}>
      <span className="badge-art">
        <Cat tone={tone} />
      </span>
      <span className="badge-name">Tiros</span>
    </button>
  )
}

export function Avatar({
  name,
  color,
  large = false,
}: {
  name: string
  color: number
  large?: boolean
}) {
  return (
    <span
      aria-hidden="true"
      className={"person-avatar tint-" + (color % 4) + (large ? " large" : "")}
    >
      {Array.from(name)[0] || "·"}
    </span>
  )
}

export function Sheet({
  title,
  open,
  close,
  children,
  side = false,
}: {
  title: string
  open: boolean
  close: () => void
  children: ReactNode
  side?: boolean
}) {
  const start = useRef<{ pos: number; time: number } | null>(null)
  const lastOpen = useRef({ title, children })
  if (open) lastOpen.current = { title, children }
  const panel = lastOpen.current
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(v) => {
        if (!v) close()
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="ti-overlay" />
        <Dialog.Content
          data-attachment={panel.title === "添加附件" || undefined}
          ref={(el) => {
            if (!el || panel.title !== "添加附件" || !open) return
            const anchor = document
              .querySelector('.thread-compose [aria-label="添加附件"]')
              ?.getBoundingClientRect()
            if (!anchor) return
            const left =
              (document.documentElement.clientWidth - el.offsetWidth) / 2
            el.style.transformOrigin =
              anchor.x +
              anchor.width / 2 -
              left +
              "px " +
              (el.offsetHeight +
                anchor.y +
                anchor.height / 2 -
                document.documentElement.clientHeight) +
              "px"
          }}
          className={side ? "ti-drawer" : "ti-sheet"}
          aria-describedby={undefined}
          onCloseAutoFocus={(e) => e.preventDefault()}
        >
          {!side && (
            <div
              className="sheet-grip"
              aria-hidden="true"
              onPointerDown={(e) => {
                e.currentTarget.setPointerCapture(e.pointerId)
                start.current = { pos: e.clientY, time: performance.now() }
              }}
              onPointerMove={(e) => {
                if (start.current)
                  e.currentTarget.parentElement?.style.setProperty(
                    "--drag",
                    Math.max(0, e.clientY - start.current.pos) + "px",
                  )
              }}
              onPointerUp={(e) => {
                if (!start.current) return
                const dy = e.clientY - start.current.pos
                const speed =
                  dy / Math.max(1, performance.now() - start.current.time)
                start.current = null
                e.currentTarget.parentElement?.style.removeProperty("--drag")
                if (dy > 65 || (dy > 14 && speed > 0.5)) close()
              }}
              onPointerCancel={(e) => {
                start.current = null
                e.currentTarget.parentElement?.style.removeProperty("--drag")
              }}
            >
              <i />
            </div>
          )}
          <div className="sheet-heading">
            <Dialog.Title>{panel.title}</Dialog.Title>
            {!side && (
              <Dialog.Close className="round-button" aria-label="关闭">
                <X size={18} />
              </Dialog.Close>
            )}
          </div>
          {panel.children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}

export function Composer({
  value,
  change,
  send,
  busy = false,
  placeholder,
  inputRef,
  leading,
  disabled = false,
  maxLength = 6000,
  extra,
  onVoice,
}: {
  value: string
  change: (v: string) => void
  send: () => void
  busy?: boolean
  placeholder: string
  inputRef?: Ref<HTMLInputElement>
  leading?: ReactNode
  disabled?: boolean
  maxLength?: number
  extra?: ReactNode
  onVoice?: () => void
}) {
  return (
    <form
      className="ti-compose"
      onSubmit={(e) => {
        e.preventDefault()
        if (value.trim() && !busy && !disabled) send()
      }}
    >
      <div className="ti-input">
        {leading}
        <input
          ref={inputRef}
          aria-label={placeholder}
          placeholder={placeholder}
          value={value}
          maxLength={maxLength}
          onChange={(e) => change(e.target.value)}
          enterKeyHint="send"
        />
        {value.trim() ? (
          <button
            type="submit"
            className="send"
            aria-label="发送"
            disabled={busy || disabled}
          >
            <ArrowUp size={20} />
          </button>
        ) : onVoice ? (
          <button
            type="button"
            className="voice"
            aria-label="语音输入"
            onClick={onVoice}
          >
            <Mic size={19} />
          </button>
        ) : null}
      </div>
      {extra}
    </form>
  )
}

export function MediaNote({ note }: { note: Note }) {
  const [url, setUrl] = useState("")
  useEffect(() => {
    let active = true
    let src = ""
    if (note.blob)
      readMedia(note.blob)
        .then((blob) => {
          if (active && blob) {
            src = URL.createObjectURL(blob)
            setUrl(src)
          }
        })
        .catch(() => {})
    return () => {
      active = false
      if (src) URL.revokeObjectURL(src)
    }
  }, [note.blob])
  if (!note.media) return <>{note.body}</>
  if (!url) return <>{note.body}</>
  if (note.media === "image")
    return (
      <a href={url} target="_blank" rel="noreferrer">
        <img src={url} alt={note.body} />
      </a>
    )
  if (note.media === "voice") return <audio controls src={url} />
  return (
    <a href={url} download={note.body}>
      <FileText size={18} /> {note.body}
    </a>
  )
}
