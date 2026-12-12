/* Low-level access shared by every screen: the API base, an authorised fetch, media upload/download,
   and a reader for server-sent events (fetch-based, so the bearer token can be sent). */
import { sha256 } from "@noble/hashes/sha2.js"
import { useQuery } from "@tanstack/react-query"
import type { MediaReserve } from "@/client"
import { MediaService } from "@/client"

export const API_BASE = `${import.meta.env.VITE_API_URL ?? ""}/api/v1`
export const token = () => localStorage.getItem("access_token") ?? ""

export function authFetch(path: string, init: RequestInit = {}) {
  const headers = new Headers(init.headers)
  const t = token()
  if (t) headers.set("Authorization", `Bearer ${t}`)
  return fetch(path.startsWith("http") ? path : `${API_BASE}${path}`, {
    ...init,
    headers,
  })
}

/** the If-Match value for a record version */
export const ifMatch = (version: number | string) => ({
  "If-Match": `"${version}"`,
})

/* ---------------- media ---------------- */
export type MediaPurpose = MediaReserve["purpose"]
const IMAGE_TYPES = ["image/png", "image/jpeg", "image/webp"]
/** what an image <input> should offer: iPhone converts HEIC to JPEG for this list; a HEIC that still
    arrives is converted before upload */
export const IMAGE_ACCEPT = "image/png,image/jpeg,image/webp"
const ATTACH_TYPES = [
  ...IMAGE_TYPES,
  "application/pdf",
  "text/plain",
  "video/mp4",
  "video/webm",
]

async function hashFile(file: Blob) {
  return Array.from(sha256(new Uint8Array(await file.arrayBuffer())))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("")
}

/** how far a picture is shrunk before upload (long side, JPEG quality): uploads go to Hong Kong, often over
    slow mobile links, and a 24 MP phone photo is 5–10 MB as it comes */
const IMAGE_FIT: Partial<Record<NonNullable<MediaPurpose>, [number, number]>> =
  {
    PROFILE_AVATAR: [800, 0.82],
    PROFILE_COVER: [1600, 0.8],
  }
const IMAGE_FIT_DEFAULT: [number, number] = [1600, 0.8]
/** a small picture that already fits is sent as it is without trying to re-encode it */
const KEEP_SMALL = 150 * 1024

/** what the bytes really are: phones and in-app browsers (WeChat) sometimes give an empty or wrong
    file.type, and iPhone photos can be HEIC */
async function sniffType(file: File): Promise<string> {
  const h = new Uint8Array(await file.slice(0, 32).arrayBuffer())
  const at = (i: number, t: string) =>
    [...t].every((c, k) => h[i + k] === c.charCodeAt(0))
  if (h[0] === 0xff && h[1] === 0xd8 && h[2] === 0xff) return "image/jpeg"
  if (h[0] === 0x89 && at(1, "PNG")) return "image/png"
  if (at(0, "RIFF") && at(8, "WEBP")) return "image/webp"
  if (at(0, "GIF8")) return "image/gif"
  if (at(4, "ftyp")) {
    const brand = String.fromCharCode(...h.slice(8, 12))
    if (/^(heic|heix|hevc|hevx|heim|heis|mif1|msf1)$/.test(brand))
      return "image/heic"
    if (/^avi[fs]$/.test(brand)) return "image/avif"
  }
  return file.type
}

/** decode a picture the browser can show (including HEIC on iPhone): an <img> first, it copes with
    large photos (24/48 MP) on iOS where createImageBitmap can fail, then createImageBitmap */
async function decodeImage(
  file: File,
): Promise<{ src: CanvasImageSource; w: number; h: number; done: () => void }> {
  const url = URL.createObjectURL(file)
  try {
    const img = new Image()
    img.decoding = "async"
    img.src = url
    await img.decode()
    if (img.naturalWidth && img.naturalHeight)
      return {
        src: img,
        w: img.naturalWidth,
        h: img.naturalHeight,
        done: () => URL.revokeObjectURL(url),
      }
  } catch {
    /* try the next way */
  }
  URL.revokeObjectURL(url)
  if (typeof createImageBitmap !== "function") throw new Error("decode")
  const bmp = await createImageBitmap(file)
  return { src: bmp, w: bmp.width, h: bmp.height, done: () => bmp.close() }
}

/** photos straight from a phone are large or HEIC: re-encode as a JPEG of at most `maxSide` px on the long
    side; the original is kept only when it is a PNG/JPEG/WebP that is already smaller than the JPEG would be.
    Returns null when the browser cannot read the picture at all. */
async function prepareImage(
  file: File,
  type: string,
  [maxSide, quality]: [number, number],
): Promise<File | null> {
  const known = IMAGE_TYPES.includes(type)
  const asIs = () =>
    file.type === type ? file : new File([file], file.name, { type })
  let pic: Awaited<ReturnType<typeof decodeImage>>
  try {
    pic = await decodeImage(file)
  } catch {
    return null
  }
  try {
    const scale = Math.min(1, maxSide / Math.max(pic.w, pic.h))
    if (known && scale === 1 && file.size <= KEEP_SMALL) return asIs()
    const w = Math.max(1, Math.round(pic.w * scale))
    const h = Math.max(1, Math.round(pic.h * scale))
    const canvas = document.createElement("canvas")
    canvas.width = w
    canvas.height = h
    const ctx = canvas.getContext("2d")
    if (!ctx) return null
    ctx.fillStyle = "#fff" // a transparent PNG becomes a JPEG on white, not on black
    ctx.fillRect(0, 0, w, h)
    ctx.imageSmoothingQuality = "high"
    ctx.drawImage(pic.src, 0, 0, w, h)
    const blob = await new Promise<Blob | null>((ok) =>
      canvas.toBlob(ok, "image/jpeg", quality),
    )
    canvas.width = canvas.height = 0 // iOS keeps canvas memory until it is shrunk
    if (blob?.type !== "image/jpeg") return known ? asIs() : null
    /* the original is already the smaller file: send it */
    if (known && blob.size >= file.size) return asIs()
    return new File(
      [blob],
      `${file.name.replace(/\.[^.]+$/, "") || "image"}.jpg`,
      { type: "image/jpeg" },
    )
  } finally {
    pic.done()
  }
}

/* one picture is decoded at a time (a 24 MP photo is ~100 MB once decoded; phones run out of memory with
   several), and at most three uploads run at once */
function limiter(n: number) {
  let running = 0
  const queue: (() => void)[] = []
  return async <T>(job: () => Promise<T>): Promise<T> => {
    if (running >= n) await new Promise<void>((go) => queue.push(go))
    running++
    try {
      return await job()
    } finally {
      running--
      queue.shift()?.()
    }
  }
}
const decodeSlot = limiter(1)
const uploadSlot = limiter(3)

/** PUT the bytes with upload progress (fetch cannot report it) */
function putWithProgress(
  url: string,
  headers: Record<string, string>,
  body: Blob,
  onProgress: ((sent: number) => void) | undefined,
  timeoutMs: number,
): Promise<{ status: number; code?: string }> {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest()
    x.open("PUT", url)
    for (const [k, v] of Object.entries(headers)) x.setRequestHeader(k, v)
    x.timeout = timeoutMs
    if (onProgress)
      x.upload.onprogress = (e) => {
        if (e.lengthComputable && e.total) onProgress(e.loaded / e.total)
      }
    x.onload = () => {
      let code: string | undefined
      try {
        code = (JSON.parse(x.responseText) as { code?: string }).code
      } catch {
        /* no body */
      }
      resolve({ status: x.status, code })
    }
    x.onerror = () => reject(new Error("上传失败，请检查网络后重试"))
    x.ontimeout = () => reject(new Error("上传超时了，请检查网络后重试"))
    x.send(body)
  })
}

/** an upload error people can act on (thrown as a plain Error: callers show err.message) */
const uploadError = (status: number | undefined, code?: string) =>
  new Error(
    status === 413 || code === "MEDIA_TOO_LARGE"
      ? "图片太大了，请换一张或截图后再发"
      : status === 415 || code === "MEDIA_INVALID_IMAGE"
        ? "这张图片无法识别，请换一张（JPG、PNG 或 WebP）"
        : status === 429
          ? "上传太频繁了，请稍后再试"
          : status === 401
            ? "登录已失效，请重新登录"
            : status === 503
              ? "服务器正忙，请稍后重试"
              : "上传失败，请检查网络后重试",
  )

const UPLOAD_TIMEOUT_MS = 120_000

/** reserve, upload and return the media id; throws an Error whose message is a Chinese sentence */
export async function uploadMedia(
  original: File,
  purpose: MediaPurpose,
  opts: {
    /** 0–1 as the bytes go up (preparing the picture counts as the first few percent) */
    onProgress?: (p: number) => void
  } = {},
): Promise<string> {
  const prog = opts.onProgress
  prog?.(0)
  const isImagePurpose = purpose !== "MESSAGE_ATTACHMENT"
  const sniffed = await sniffType(original)
  const looksImage =
    sniffed.startsWith("image/") ||
    (!sniffed && /\.(jpe?g|png|webp|heic|heif|gif|avif)$/i.test(original.name))
  let file = original
  let type = sniffed
  if (isImagePurpose || looksImage) {
    const ready =
      looksImage || !sniffed
        ? await decodeSlot(() =>
            prepareImage(
              original,
              sniffed,
              (purpose && IMAGE_FIT[purpose]) || IMAGE_FIT_DEFAULT,
            ),
          )
        : null
    if (ready) {
      file = ready
      type = ready.type
    } else if (isImagePurpose || !ATTACH_TYPES.includes(type)) {
      throw new Error(
        /heic|heif/.test(sniffed) || /\.hei[cf]$/i.test(original.name)
          ? "这个浏览器读不了 HEIC 照片，请在相册里截图后再发，或换一张 JPG"
          : "这张图片无法读取，请换一张（JPG、PNG 或 WebP）",
      )
    }
  }
  const allowed = isImagePurpose ? IMAGE_TYPES : ATTACH_TYPES
  const limit = isImagePurpose || type.startsWith("image/") ? 10 : 20
  if (!allowed.includes(type))
    throw new Error(
      isImagePurpose
        ? "请选择 JPG、PNG 或 WebP 图片"
        : "请选择图片、视频、PDF 或文本文件",
    )
  if (file.size === 0) throw new Error("这个文件是空的，请换一个")
  if (file.size > limit * 1024 * 1024)
    throw new Error(`文件不能超过 ${limit} MB`)
  prog?.(0.04)
  return uploadSlot(async () => {
    let reservation: { id: string; upload_token: string }
    try {
      reservation = (
        await MediaService.reserveMedia({
          body: {
            filename: file.name.slice(0, 255) || "image.jpg",
            mime_type: type as MediaReserve["mime_type"],
            purpose,
            size_bytes: file.size,
            sha256: await hashFile(file),
          },
          throwOnError: true,
        })
      ).data
    } catch (e) {
      const r = (
        e as { response?: { status?: number; data?: { code?: string } } }
      ).response
      throw uploadError(r?.status, r?.data?.code)
    }
    prog?.(0.08)
    const headers: Record<string, string> = {
      "X-Upload-Token": reservation.upload_token,
      "Content-Type": type,
    }
    const t = token()
    if (t) headers.Authorization = `Bearer ${t}`
    const res = await putWithProgress(
      `${API_BASE}/media/uploads/${reservation.id}`,
      headers,
      file,
      prog && ((f) => prog(0.08 + 0.92 * f)),
      UPLOAD_TIMEOUT_MS,
    )
    if (res.status < 200 || res.status >= 300)
      throw uploadError(res.status, res.code)
    prog?.(1)
    return reservation.id
  })
}

const objectUrls = new Map<string, string>()

/** thumbnail widths the server makes (GET /media/{id}?w=); wider means the original */
const THUMB_WIDTHS = [160, 320, 480, 960] as const

/**
 * the thumbnail width for an image shown `cssPx` CSS pixels wide on this screen; 0 = the original.
 * Density is capped at 2: on a 3x phone the difference is hard to see, the bytes over a slow link are not.
 */
export function thumbWidth(cssPx: number) {
  const dpr = Math.min(
    typeof window === "undefined" ? 1 : window.devicePixelRatio || 1,
    2,
  )
  return THUMB_WIDTHS.find((w) => w >= cssPx * dpr) ?? 0
}

/**
 * an object URL for a media id (media is served only with the bearer token).
 * `cssPx`: how wide the image is shown, in CSS pixels; the server then sends a
 * resized copy (images only; anything else comes back as is). Leave it out for
 * the full file, e.g. in the picture viewer.
 */
export function useMediaUrl(id: string | null | undefined, cssPx?: number) {
  const w = cssPx ? thumbWidth(cssPx) : 0
  const q = useQuery({
    queryKey: ["media", id, w],
    enabled: !!id,
    staleTime: Number.POSITIVE_INFINITY,
    gcTime: 30 * 60_000,
    retry: 1,
    queryFn: async () => {
      const key = w ? `${id}?w=${w}` : String(id)
      const hit = objectUrls.get(key)
      if (hit) return hit
      const res = await authFetch(`/media/${key}`)
      if (!res.ok) throw new Error(`media ${res.status}`)
      const url = URL.createObjectURL(await res.blob())
      objectUrls.set(key, url)
      return url
    },
  })
  return q.data ?? null
}

/** rendered sizes for useMediaUrl: avatars, feed pictures, chat pictures, covers */
export const MEDIA_PX = {
  avatar: 80,
  grid: 240,
  one: 480,
  chat: 240,
  cover: 480,
} as const

export async function downloadMedia(id: string, filename: string) {
  const res = await authFetch(`/media/${id}`)
  if (!res.ok) throw new Error("文件已失效或没有权限下载")
  const url = URL.createObjectURL(await res.blob())
  const a = document.createElement("a")
  a.href = url
  a.download = filename
  a.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
}

/* ---------------- server-sent events ---------------- */
export interface SseEvent {
  id: number | null
  event: string
  data: unknown
}

/** Reads an SSE endpoint until it ends or the signal aborts; reconnects a few times from the last event id. */
export async function readEvents(
  path: string,
  onEvent: (e: SseEvent) => void,
  signal: AbortSignal,
  o: { attempts?: number } = {},
) {
  let cursor = 0
  for (
    let attempt = 0;
    attempt < (o.attempts ?? 3) && !signal.aborted;
    attempt++
  ) {
    try {
      const res = await authFetch(path, {
        headers: {
          Accept: "text/event-stream",
          ...(cursor ? { "Last-Event-ID": String(cursor) } : {}),
        },
        signal,
      })
      if (!res.ok || !res.body) return
      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ""
      while (!signal.aborted) {
        const { done, value } = await reader.read()
        if (done) return
        buffer += decoder.decode(value, { stream: true })
        for (;;) {
          const m = /\r?\n\r?\n/.exec(buffer)
          if (!m) break
          const frame = buffer.slice(0, m.index)
          buffer = buffer.slice(m.index + m[0].length)
          const ev: SseEvent = { id: null, event: "message", data: null }
          const data: string[] = []
          for (const line of frame.split(/\r?\n/)) {
            if (line.startsWith("id:"))
              ev.id = Number(line.slice(3).trim()) || null
            else if (line.startsWith("event:")) ev.event = line.slice(6).trim()
            else if (line.startsWith("data:"))
              data.push(line.slice(5).replace(/^ /, ""))
          }
          if (ev.id) cursor = ev.id
          if (data.length) {
            const raw = data.join("\n")
            try {
              ev.data = JSON.parse(raw)
            } catch {
              ev.data = raw
            }
          }
          if (data.length || ev.event !== "message") onEvent(ev)
        }
      }
    } catch {
      if (signal.aborted) return
      await new Promise((r) => window.setTimeout(r, 800))
    }
  }
}
