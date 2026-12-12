// Server problem+json bodies carry ready-to-show Chinese text in `detail`.
// Generic framework messages (English) fall back to the caller's copy.
export function problemDetail(error: unknown, fallback: string): string {
  const body = (error as { response?: { data?: unknown } } | null)?.response?.data ?? error
  const detail = (body as { detail?: unknown } | null)?.detail
  return typeof detail === "string" && /[\u4e00-\u9fff]/.test(detail) ? detail : fallback
}
