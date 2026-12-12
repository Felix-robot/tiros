import { createFileRoute, redirect } from "@tanstack/react-router"
import { isLoggedIn } from "@/hooks/session"
import { RecoverPage } from "@/tiros/auth/AuthPages"

export const Route = createFileRoute("/recover-password")({
  component: RecoverPage,
  beforeLoad: async () => {
    if (isLoggedIn()) throw redirect({ to: "/" })
  },
  head: () => ({ meta: [{ title: "找回密码 - Tiros" }] }),
})
