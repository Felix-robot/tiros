import { createFileRoute, redirect } from "@tanstack/react-router"
import { isLoggedIn } from "@/hooks/session"
import { SignupPage } from "@/tiros/auth/AuthPages"

export const Route = createFileRoute("/signup")({
  component: SignupPage,
  beforeLoad: async () => {
    if (isLoggedIn()) throw redirect({ to: "/" })
  },
  head: () => ({ meta: [{ title: "注册 - Tiros" }] }),
})
