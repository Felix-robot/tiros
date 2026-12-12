import { sha256 } from "@noble/hashes/sha2.js"
import { MediaService } from "@/client"
import type { MediaReserve } from "@/client"

const imageTypes = ["image/png", "image/jpeg", "image/webp"] as const
type ImageMime = (typeof imageTypes)[number]

export async function uploadImage(
  file: File, purpose: "POST_IMAGE" | "PROFILE_AVATAR" | "PROFILE_COVER",
): Promise<string> {
  if (!imageTypes.includes(file.type as ImageMime) || file.size === 0 || file.size > 10 * 1024 * 1024)
    throw new Error("请选择 10 MB 以内的 PNG、JPEG 或 WebP 图片")
  const hash = Array.from(sha256(new Uint8Array(await file.arrayBuffer())))
    .map((byte) => byte.toString(16).padStart(2, "0")).join("")
  const reservation = (await MediaService.reserveMedia({ body: {
    filename: file.name.slice(0, 255), mime_type: file.type as ImageMime,
    purpose,
    size_bytes: file.size, sha256: hash,
  } })).data
  const response = await fetch(`${import.meta.env.VITE_API_URL ?? ""}/api/v1/media/uploads/${reservation.id}`, {
    method: "PUT",
    headers: {
      Authorization: `Bearer ${localStorage.getItem("access_token") ?? ""}`,
      "X-Upload-Token": reservation.upload_token,
      "Content-Type": file.type,
    },
    body: file,
  })
  if (!response.ok) throw new Error("图片上传失败")
  return reservation.id
}

export const uploadPostImage = (file: File) => uploadImage(file, "POST_IMAGE")

export async function uploadMessageAttachment(file: File): Promise<string> {
  const supported = ["image/png", "image/jpeg", "image/webp", "application/pdf", "text/plain", "video/mp4", "video/webm"]
  if (!supported.includes(file.type) || file.size === 0 || file.size > 20 * 1024 * 1024)
    throw new Error("请选择 20 MB 以内的图片、视频、PDF 或 UTF-8 文本文件")
  if (file.type.startsWith("image/") && file.size > 10 * 1024 * 1024)
    throw new Error("图片不能超过 10 MB")
  const hash = Array.from(sha256(new Uint8Array(await file.arrayBuffer())))
    .map((byte) => byte.toString(16).padStart(2, "0")).join("")
  const reservation = (await MediaService.reserveMedia({ body: {
    filename: file.name.slice(0, 255), mime_type: file.type as MediaReserve["mime_type"],
    purpose: "MESSAGE_ATTACHMENT", size_bytes: file.size, sha256: hash,
  } })).data
  const response = await fetch(`${import.meta.env.VITE_API_URL ?? ""}/api/v1/media/uploads/${reservation.id}`, {
    method: "PUT",
    headers: {
      Authorization: `Bearer ${localStorage.getItem("access_token") ?? ""}`,
      "X-Upload-Token": reservation.upload_token,
      "Content-Type": file.type,
    },
    body: file,
  })
  if (!response.ok) throw new Error("附件上传失败")
  return reservation.id
}

export async function downloadMessageAttachment(id: string, filename: string): Promise<void> {
  const response = await fetch(`${import.meta.env.VITE_API_URL ?? ""}/api/v1/media/${id}`, {
    headers: { Authorization: `Bearer ${localStorage.getItem("access_token") ?? ""}` },
  })
  if (!response.ok) throw new Error("附件已失效或无权下载")
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement("a")
  anchor.href = url
  anchor.download = filename
  anchor.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
}
