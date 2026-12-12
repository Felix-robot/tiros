/* The composer's sticker panel (😊): Tiro / 表情 / 我的收藏. Stickers send on tap; emoji go into the text field. */
import { type CSSProperties, useLayoutEffect, useRef, useState } from "react"
import { MEDIA_PX, useMediaUrl } from "../api/base"
import { Ico } from "../core/icons"
import { Seg } from "../core/kit"
import { toast } from "../core/layers"
import { pickFile } from "../screens/msgs/qr"
import { holdProps, justHeld } from "../screens/msgs/ui"
import {
  deleteSticker,
  type MySticker,
  STICKER_ACCEPT,
  uploadSticker,
  useMyStickers,
  useStickerCache,
} from "./api"
import {
  builtinStickerMessage,
  PACKS,
  type StickerMessage,
  userStickerMessage,
} from "./catalog"
import "./stickers.css"

type Tab = "tiro" | "emoji" | "mine"
const TABS: [Tab, string][] = [
  ["tiro", "Tiro"],
  ["emoji", "表情"],
  ["mine", "我的收藏"],
]
let lastTab: Tab = "tiro"

const TIRO =
  PACKS.find((p) => p.id === "tiro")?.items.filter((s) => s.url) ?? []
const EMOJI = PACKS.find((p) => p.id === "emoji")?.items ?? []

export function StickerPanel({
  onSend,
  onEmoji,
}: {
  onSend: (m: StickerMessage) => void
  onEmoji: (char: string) => void
}) {
  const [tab, setTab] = useState<Tab>(lastTab)
  const ref = useRef<HTMLDivElement>(null)
  /* the message list just got shorter: keep the newest messages in sight */
  useLayoutEffect(() => {
    const list = ref.current?.closest(".screen")?.querySelector(".chat-scroll")
    if (list) list.scrollTop = list.scrollHeight
  }, [])
  return (
    <div className="stk-panel glass" role="dialog" aria-label="表情" ref={ref}>
      <Seg
        items={TABS}
        active={tab}
        onChange={(t) => {
          lastTab = t
          setTab(t)
        }}
      />
      <div className="stk-body" role="tabpanel">
        {tab === "tiro" ? (
          <div className="stk-grid">
            {TIRO.map((s) => (
              <button
                type="button"
                key={s.id}
                className="stk-cell named"
                aria-label={`发送 ${s.label}`}
                onClick={() => onSend(builtinStickerMessage(s))}
              >
                <img src={s.url} alt="" loading="lazy" draggable={false} />
                <small aria-hidden="true">{s.label}</small>
              </button>
            ))}
          </div>
        ) : tab === "emoji" ? (
          <div className="stk-emoji">
            {EMOJI.map((s) => (
              <button
                type="button"
                key={s.id}
                aria-label={s.label}
                title={s.label}
                /* keep the keyboard / caret where it is */
                onPointerDown={(e) => e.preventDefault()}
                onClick={() => onEmoji(s.char ?? "")}
              >
                {s.url ? (
                  <img src={s.url} alt="" loading="lazy" draggable={false} />
                ) : (
                  s.char
                )}
              </button>
            ))}
          </div>
        ) : (
          <Mine onSend={onSend} />
        )}
      </div>
    </div>
  )
}

function Mine({ onSend }: { onSend: (m: StickerMessage) => void }) {
  const q = useMyStickers()
  const cache = useStickerCache()
  const [prog, setProg] = useState<number | null>(null)
  const items = q.data?.items ?? []
  const limit = q.data?.limit
  const upload = async () => {
    const f = await pickFile(STICKER_ACCEPT)
    if (!f) return
    setProg(0)
    try {
      const r = await uploadSticker(f, (x) => setProg(x))
      cache.add(r.sticker)
      toast(r.notice ?? "已添加到收藏")
    } catch (e) {
      toast(e instanceof Error ? e.message : "上传失败")
    } finally {
      setProg(null)
    }
  }
  return (
    <>
      <div className="stk-grid">
        <button
          type="button"
          className="stk-cell stk-add"
          aria-label="上传 GIF、图片或 3 秒内的视频"
          disabled={prog != null}
          onClick={() => void upload()}
        >
          {prog != null ? (
            <span
              className="msg-prog"
              role="progressbar"
              aria-label="上传进度"
              aria-valuenow={Math.round(prog * 100)}
              style={{ "--p": Math.max(0.02, prog) } as CSSProperties}
            >
              <svg viewBox="0 0 36 36" aria-hidden="true">
                <circle cx="18" cy="18" r="15.5" />
                <circle cx="18" cy="18" r="15.5" pathLength="1" />
              </svg>
              <b>{prog >= 1 ? "处理中" : `${Math.round(prog * 100)}%`}</b>
            </span>
          ) : (
            <>
              <Ico n="plus" />
              <small>上传</small>
            </>
          )}
        </button>
        {items.map((s) => (
          <MineCell
            key={s.id}
            s={s}
            onSend={() => onSend(userStickerMessage(s.media_id))}
            onDelete={() =>
              void deleteSticker(s.id).then(
                () => cache.remove(s.id),
                (e: Error) => toast(e.message),
              )
            }
          />
        ))}
      </div>
      <p className="stk-note">
        {q.isLoading
          ? "正在加载…"
          : q.error
            ? "收藏没有加载出来"
            : `${items.length}${limit ? ` / ${limit}` : ""} · 支持 GIF、图片和 3 秒内的视频，长按可删除`}
      </p>
    </>
  )
}

function MineCell({
  s,
  onSend,
  onDelete,
}: {
  s: MySticker
  onSend: () => void
  onDelete: () => void
}) {
  const url = useMediaUrl(s.media_id)
  const hold = holdProps(
    () => [
      { icon: "trash", label: "从收藏删除", danger: true, onClick: onDelete },
    ],
    { label: "表情" },
  )
  return (
    <button
      type="button"
      className="stk-cell"
      aria-label="发送收藏的表情"
      {...hold}
      onClick={() => {
        if (!justHeld()) onSend()
      }}
    >
      {url ? (
        <img src={url} alt="" draggable={false} width={MEDIA_PX.avatar} />
      ) : (
        <span className="stk-ph" />
      )}
    </button>
  )
}
