import { useEffect, useState } from "react"

export function AuthorizedImage({ id, alt }: { id: string; alt: string }) {
  const [url, setUrl] = useState<string | null>(null)
  useEffect(() => {
    const controller = new AbortController()
    let objectUrl: string | null = null
    void fetch(`${import.meta.env.VITE_API_URL ?? ""}/api/v1/media/${id}`, {
      headers: { Authorization: `Bearer ${localStorage.getItem("access_token") ?? ""}` },
      signal: controller.signal,
    }).then((response) => {
      if (!response.ok) throw new Error("Image unavailable")
      return response.blob()
    }).then((blob) => {
      if (controller.signal.aborted) return
      objectUrl = URL.createObjectURL(blob)
      setUrl(objectUrl)
    }).catch(() => { if (!controller.signal.aborted) setUrl(null) })
    return () => {
      controller.abort()
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [id])
  return url ? <img src={url} alt={alt} loading="lazy" /> : <span className="discover-image-placeholder">图片加载中或不可访问</span>
}
