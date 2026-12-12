import { useMutation } from "@tanstack/react-query"
import { Copy, Download, Share2 } from "lucide-react"
import qrcode from "qrcode-generator"
import { useMemo, useRef, useState } from "react"
import { PaSharesService } from "@/client"
import { IconButton, Sheet } from "./Controls"

function drawCard(name: string, url: string) {
  const qr = qrcode(0, "M")
  qr.addData(url)
  qr.make()
  const canvas = document.createElement("canvas")
  canvas.width = 640
  canvas.height = 740
  const ctx = canvas.getContext("2d")
  if (!ctx) throw Error("Unable to draw PA card")
  ctx.fillStyle = "#10151e"
  ctx.fillRect(0, 0, 640, 740)
  const light = ctx.createLinearGradient(0, 0, 640, 450)
  light.addColorStop(0, "#1d3863")
  light.addColorStop(1, "#10151e")
  ctx.fillStyle = light
  ctx.fillRect(0, 0, 640, 420)
  ctx.textAlign = "center"
  ctx.fillStyle = "#a9c6ee"
  ctx.font = "500 27px sans-serif"
  ctx.fillText("Tiros · PA 名片", 320, 112)
  ctx.fillStyle = "#ffffff"
  ctx.font = "600 48px sans-serif"
  ctx.fillText(name, 320, 192, 530)

  const modules = qr.getModuleCount()
  const pixel = Math.floor(360 / (modules + 8))
  const size = (modules + 8) * pixel
  const left = Math.floor((640 - size) / 2)
  const top = 246
  ctx.fillStyle = "#ffffff"
  ctx.fillRect(left, top, size, size)
  ctx.fillStyle = "#080b10"
  for (let row = 0; row < modules; row++) {
    for (let col = 0; col < modules; col++) {
      if (qr.isDark(row, col))
        ctx.fillRect(
          left + (col + 4) * pixel,
          top + (row + 4) * pixel,
          pixel,
          pixel,
        )
    }
  }
  ctx.textAlign = "center"
  ctx.fillStyle = "#e4edfc"
  ctx.font = "400 27px sans-serif"
  ctx.fillText("扫码和我的 PA 聊天", 320, 674)
  return canvas.toDataURL("image/png")
}

function cardFile(dataUrl: string) {
  const bytes = Uint8Array.from(atob(dataUrl.split(",")[1]), (char) =>
    char.charCodeAt(0),
  )
  return new File([bytes], "Tiros-PA-名片.png", { type: "image/png" })
}

export function PaShare({
  displayName,
  tone,
  requestId,
}: {
  displayName: string
  tone: number
  requestId: string
}) {
  const [open, setOpen] = useState(false)
  const [feedback, setFeedback] = useState("")
  const input = useRef<HTMLInputElement>(null)
  const share = useMutation({
    mutationFn: async () =>
      (
        await PaSharesService.enablePaShare({
          body: {
            display_name: displayName.slice(0, 60),
            tone,
            request_id: requestId,
          },
        })
      ).data,
  })
  const disable = useMutation({
    mutationFn: () =>
      PaSharesService.disablePaShare({
        query: { share_id: share.data?.id },
      }),
    onSuccess: () => {
      share.reset()
      setFeedback("旧的名片链接已停用。")
    },
  })
  const url = share.data
    ? new URL("/pa/" + share.data.id, window.location.origin).href
    : ""
  const name = share.data?.display_name
  const png = useMemo(
    () => (url && name ? drawCard(name, url) : ""),
    [url, name],
  )
  const file = useMemo(() => (png ? cardFile(png) : undefined), [png])
  const nativeFileShare = !!file && !!navigator.canShare?.({ files: [file] })

  async function copy() {
    try {
      await navigator.clipboard.writeText(url)
      setFeedback("链接已复制。")
    } catch {
      input.current?.focus()
      input.current?.select()
      setFeedback(
        document.execCommand("copy")
          ? "链接已复制。"
          : "长按选中的链接即可复制。",
      )
    }
  }
  async function shareFile() {
    if (!file) return
    try {
      await navigator.share({
        files: [file],
        url,
        title: "Tiros · " + name + "的 PA",
      })
    } catch (error) {
      if (!(error instanceof DOMException) || error.name !== "AbortError") {
        setFeedback("系统分享未打开，可以保存名片或复制链接。")
      }
    }
  }
  function create() {
    setFeedback("")
    share.mutate()
  }

  return (
    <>
      <IconButton
        label="分享需求 PA"
        onClick={() => {
          setOpen(true)
          create()
        }}
      >
        <Share2 size={18} />
      </IconButton>
      <Sheet title="分享需求 PA" open={open} close={() => setOpen(false)}>
        <div className="pa-share-panel">
          {share.isPending && <p role="status">正在生成名片…</p>}
          {share.isError && (
            <button className="primary" onClick={create}>
              名片生成失败，重试
            </button>
          )}
          {png && share.isSuccess && (
            <>
              <img
                src={png}
                className="pa-share-card"
                alt={name + "的 PA 名片二维码"}
              />
              <input
                ref={input}
                className="share-link"
                aria-label="名片链接"
                readOnly
                value={url}
                onFocus={(e) => e.currentTarget.select()}
              />
              <div className="pa-share-actions">
                <button onClick={() => void copy()}>
                  <Copy size={17} />
                  复制链接
                </button>
                {nativeFileShare && (
                  <button onClick={() => void shareFile()}>
                    <Share2 size={17} />
                    分享名片
                  </button>
                )}
                <a href={png} download="Tiros-PA-名片.png">
                  <Download size={17} />
                  保存名片
                </a>
              </div>
              <button
                className="share-disable"
                disabled={disable.isPending}
                onClick={() => disable.mutate()}
              >
                停用名片
              </button>
            </>
          )}
          {!share.isPending && !share.isError && !share.data && (
            <button className="primary" onClick={create}>
              生成新名片
            </button>
          )}
          {(feedback || disable.isError) && (
            <p role="status">
              {disable.isError ? "停用失败，请重试。" : feedback}
            </p>
          )}
        </div>
      </Sheet>
    </>
  )
}
