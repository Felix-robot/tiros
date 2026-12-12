/* QR codes: drawn as SVG on the page and as a PNG to save; read with BarcodeDetector where the browser has it,
   otherwise with jsQR on a downscaled frame. */
import jsQR from "jsqr"
import qrcode from "qrcode-generator"
import { useMemo } from "react"
import { toast } from "../../core/layers"

function matrix(text: string) {
  const q = qrcode(0, "M")
  q.addData(text)
  q.make()
  return q
}

/** V9 qrSVG: black cells on a white rounded square, four cells of quiet zone */
export function QrSvg({ text, size = 232 }: { text: string; size?: number }) {
  const { d, c } = useMemo(() => {
    const q = matrix(text)
    const n = q.getModuleCount()
    const cell = size / (n + 8)
    const parts: string[] = []
    for (let r = 0; r < n; r++)
      for (let k = 0; k < n; k++)
        if (q.isDark(r, k))
          parts.push(
            `M${((k + 4) * cell).toFixed(2)} ${((r + 4) * cell).toFixed(2)}h${cell.toFixed(2)}v${cell.toFixed(2)}h-${cell.toFixed(2)}z`,
          )
    return { d: parts.join(""), c: cell }
  }, [text, size])
  return (
    <svg
      className="qr"
      viewBox={`0 0 ${size} ${size}`}
      width={size}
      height={size}
      role="img"
      aria-label="二维码"
    >
      <rect width={size} height={size} rx={c * 3} fill="#fff" />
      <path d={d} fill="#111" />
    </svg>
  )
}

/** a PNG with the code and a caption under it */
export function qrPng(text: string, label: string): string {
  const q = matrix(text)
  const n = q.getModuleCount()
  const cell = 10
  const pad = 40
  const size = n * cell + pad * 2
  const c = document.createElement("canvas")
  c.width = size
  c.height = size + 60
  const x = c.getContext("2d")
  if (!x) return ""
  x.fillStyle = "#fff"
  x.fillRect(0, 0, c.width, c.height)
  x.fillStyle = "#111"
  for (let r = 0; r < n; r++)
    for (let k = 0; k < n; k++)
      if (q.isDark(r, k)) x.fillRect(pad + k * cell, pad + r * cell, cell, cell)
  x.font = "bold 22px sans-serif"
  x.textAlign = "center"
  x.fillText(label.slice(0, 24), size / 2, size + 30)
  return c.toDataURL("image/png")
}

export function saveQr(text: string, file: string, label: string) {
  const url = qrPng(text, label)
  if (!url) {
    toast("无法生成图片")
    return
  }
  const a = document.createElement("a")
  a.href = url
  a.download = file
  document.body.append(a)
  a.click()
  a.remove()
  toast("已保存二维码图片", "check")
}

type Source = HTMLVideoElement | HTMLImageElement
type Detector = { detect(s: Source): Promise<{ rawValue: string }[]> }
type DetectorCtor = new (o: { formats: string[] }) => Detector

export async function decodeQr(src: Source): Promise<string | null> {
  const BD = (window as unknown as { BarcodeDetector?: DetectorCtor })
    .BarcodeDetector
  if (BD) {
    try {
      const r = await new BD({ formats: ["qr_code"] }).detect(src)
      if (r[0]?.rawValue) return r[0].rawValue
    } catch {
      /* not supported for this source: fall back to jsQR */
    }
  }
  const w = src instanceof HTMLVideoElement ? src.videoWidth : src.naturalWidth
  const h =
    src instanceof HTMLVideoElement ? src.videoHeight : src.naturalHeight
  if (!w || !h) return null
  const k = Math.min(1, 800 / Math.max(w, h))
  const c = document.createElement("canvas")
  c.width = Math.round(w * k)
  c.height = Math.round(h * k)
  const x = c.getContext("2d", { willReadFrequently: true })
  if (!x) return null
  x.drawImage(src, 0, 0, c.width, c.height)
  const img = x.getImageData(0, 0, c.width, c.height)
  return jsQR(img.data, c.width, c.height)?.data ?? null
}

/** pick one file with the system chooser */
export function pickFile(
  accept: string,
  capture?: string,
): Promise<File | null> {
  return new Promise((res) => {
    const i = document.createElement("input")
    i.type = "file"
    i.accept = accept
    if (capture) i.setAttribute("capture", capture)
    i.style.display = "none"
    i.addEventListener("change", () => {
      res(i.files?.[0] ?? null)
      i.remove()
    })
    i.addEventListener("cancel", () => {
      res(null)
      i.remove()
    })
    document.body.append(i)
    i.click()
  })
}
