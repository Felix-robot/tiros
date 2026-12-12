import { createFileRoute, redirect } from "@tanstack/react-router"
import { inviteCodeFromInput } from "@/components/mobile/inviteLink"

// QR codes encode FRONTEND_HOST/join/<code>. Keep the code through login or
// sign-up (same session) and land on the join confirmation page afterwards.
export const Route = createFileRoute("/join/$code")({
  beforeLoad: ({ params }) => {
    const code = inviteCodeFromInput(params.code)
    if (code) sessionStorage.setItem("tiros.pendingInviteCode", code)
    throw redirect({ href: code ? `/?join=${code}` : "/" })
  },
})
