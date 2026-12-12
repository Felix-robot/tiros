import { createFileRoute, redirect } from "@tanstack/react-router"
import { isLoggedIn } from "@/hooks/session"
import { ResetPage } from "@/tiros/auth/AuthPages"

export const Route = createFileRoute("/reset-password")({
  component: ResetPage,
  beforeLoad: async () => {
    if (isLoggedIn()) throw redirect({ to: "/" })
  },
  head: () => ({ meta: [{ title: "设置新密码 - Tiros" }] }),
})
