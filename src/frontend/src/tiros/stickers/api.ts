/* Saved stickers (「我的收藏」): GET/POST/DELETE /stickers/me, uploads with progress. See README.md. */
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { API_BASE, authFetch, token } from "../api/base"

export interface MySticker {
  id: string
  media_id: string
  position: number
  mime_type: string
  size_bytes: number
  mine: boolean
  created_at: string
}
export interface MyStickers {
  items: MySticker[]
  /** the plan's cap (header X-Sticker-Limit, from billing/plans.py) */
  limit: number | null
}

export const STICKERS_KEY = ["stickers", "me"] as const

/** the server's Chinese message for an error body, or a fallback */
async function errorText(res: Response, fallback: string) {
  try {
    const b = (await res.json()) as { message?: string; detail?: unknown }
    if (typeof b.message === "string") return b.message
  } catch {
    /* no body */
  }
  return fallback
}

export function useMyStickers(enabled = true) {
  return useQuery({
    queryKey: STICKERS_KEY,
    enabled,
    staleTime: 60_000,
    queryFn: async (): Promise<MyStickers> => {
      const res = await authFetch("/stickers/me")
      if (!res.ok) throw new Error(await errorText(res, "收藏没有加载出来"))
      const limit = Number(res.headers.get("X-Sticker-Limit"))
      return {
        items: (await res.json()) as MySticker[],
        limit: limit > 0 ? limit : null,
      }
    },
  })
}

export function useStickerCache() {
  const qc = useQueryClient()
  return {
    add: (s: MySticker) =>
      qc.setQueryData<MyStickers>(STICKERS_KEY, (old) =>
        old
          ? { ...old, items: [s, ...old.items.filter((x) => x.id !== s.id)] }
          : old,
      ),
    remove: (id: string) =>
      qc.setQueryData<MyStickers>(STICKERS_KEY, (old) =>
        old ? { ...old, items: old.items.filter((x) => x.id !== id) } : old,
      ),
    refresh: () => void qc.invalidateQueries({ queryKey: STICKERS_KEY }),
  }
}

export const STICKER_ACCEPT =
  "image/gif,image/webp,image/png,image/jpeg,video/mp4,video/quicktime,video/webm"

/** POST /stickers/me/upload with the file as the body; onProgress 0–1 while the bytes go up.
    Throws an Error whose message is a Chinese sentence. */
export function uploadSticker(
  file: File,
  onProgress?: (f: number) => void,
): Promise<{ sticker: MySticker; notice: string | null }> {
  const limit = file.type.startsWith("video/") ? 10 : 2
  if (!STICKER_ACCEPT.split(",").includes(file.type))
    return Promise.reject(new Error("请选择 GIF、图片或短视频"))
  if (file.size > limit * 1024 * 1024)
    return Promise.reject(new Error(`文件不能超过 ${limit} MB`))
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest()
    x.open("POST", `${API_BASE}/stickers/me/upload`)
    x.setRequestHeader("Content-Type", file.type)
    const t = token()
    if (t) x.setRequestHeader("Authorization", `Bearer ${t}`)
    x.timeout = 120_000
    if (onProgress)
      x.upload.onprogress = (e) => {
        if (e.lengthComputable && e.total) onProgress(e.loaded / e.total)
      }
    x.onload = () => {
      let body: {
        message?: string
        sticker?: MySticker
        notice?: string | null
      } = {}
      try {
        body = JSON.parse(x.responseText)
      } catch {
        /* no body */
      }
      if (x.status >= 200 && x.status < 300 && body.sticker)
        resolve({ sticker: body.sticker, notice: body.notice ?? null })
      else
        reject(
          new Error(
            body.message ??
              (x.status === 413 ? "文件太大了" : "上传失败，请稍后重试"),
          ),
        )
    }
    x.onerror = () => reject(new Error("上传失败，请检查网络后重试"))
    x.ontimeout = () => reject(new Error("上传超时了，请检查网络后重试"))
    x.send(file)
  })
}

/** 收藏 a sticker or picture you can see (from a message) */
export async function saveSticker(mediaId: string): Promise<MySticker> {
  const res = await authFetch("/stickers/me", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ media_id: mediaId }),
  })
  if (!res.ok) throw new Error(await errorText(res, "没有收藏成功"))
  return (await res.json()) as MySticker
}

export async function deleteSticker(id: string): Promise<void> {
  const res = await authFetch(`/stickers/me/${id}`, { method: "DELETE" })
  if (!res.ok && res.status !== 404)
    throw new Error(await errorText(res, "没有删除成功"))
}
