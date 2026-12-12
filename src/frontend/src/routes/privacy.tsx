import { createFileRoute } from "@tanstack/react-router"
import { LegalPage } from "@/tiros/auth/LegalPage"

export const Route = createFileRoute("/privacy")({
  component: () => <LegalPage kind="privacy" />,
  head: () => ({ meta: [{ title: "隐私政策 - Tiros" }] }),
})
