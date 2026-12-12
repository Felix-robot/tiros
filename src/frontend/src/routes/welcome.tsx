import { createFileRoute, redirect } from "@tanstack/react-router"
import { isLoggedIn } from "@/hooks/session"
import { WelcomePage } from "@/tiros/auth/Welcome"

export const Route = createFileRoute("/welcome")({
  component: WelcomePage,
  beforeLoad: async () => {
    if (isLoggedIn()) throw redirect({ to: "/" })
  },
  head: () => ({
    meta: [{ title: "Tiros - 每个人都有自己 AI 助手的社交网络" }],
  }),
})
