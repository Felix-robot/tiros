import { createFileRoute } from "@tanstack/react-router"
import { LegalPage } from "@/tiros/auth/LegalPage"

export const Route = createFileRoute("/terms")({
  component: () => <LegalPage kind="terms" />,
  head: () => ({ meta: [{ title: "用户协议 - Tiros" }] }),
})
