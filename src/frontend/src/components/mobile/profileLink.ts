const HANDLE = /^[a-z][a-z0-9_-]{2,31}$/

export function profileHandleFromSearch(search: string): string | null {
  const value = new URLSearchParams(search).get("profile")?.toLowerCase() ?? ""
  return HANDLE.test(value) ? value : null
}

export function profileShareUrl(origin: string, handle: string): string {
  if (!HANDLE.test(handle)) throw Error("Invalid profile handle")
  const url = new URL("/", origin)
  url.searchParams.set("profile", handle)
  return url.toString()
}
