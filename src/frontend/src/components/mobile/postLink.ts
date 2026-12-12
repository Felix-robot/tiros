const POST_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

export function postIdFromSearch(search: string): string | null {
  const value = new URLSearchParams(search).get("post")
  return value && POST_ID.test(value) ? value.toLowerCase() : null
}

export function postShareUrl(origin: string, postId: string): string {
  if (!POST_ID.test(postId)) throw Error("Invalid post id")
  const url = new URL("/", origin)
  url.searchParams.set("post", postId.toLowerCase())
  return url.toString()
}
