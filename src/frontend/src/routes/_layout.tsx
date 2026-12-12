import {
  createFileRoute,
  Outlet,
  redirect,
  useLocation,
} from "@tanstack/react-router"

import { lazy, Suspense } from "react"
import { inviteCodeFromSearch } from "@/components/mobile/inviteLink"
import { postIdFromSearch } from "@/components/mobile/postLink"
import { profileHandleFromSearch } from "@/components/mobile/profileLink"
import { isLoggedIn } from "@/hooks/session"

export const Route = createFileRoute("/_layout")({
  component: Layout,
  beforeLoad: async ({ location }) => {
    /* the router's location, not window.location: on iOS WeChat the address bar never changes (main.tsx) */
    const search = location.searchStr ?? ""
    const invitation = new URLSearchParams(search).get("invite")
    if (invitation && /^[A-Za-z0-9_-]{30,200}$/.test(invitation))
      sessionStorage.setItem("tiros.pendingInvite", invitation)
    const postId = postIdFromSearch(search)
    if (postId) sessionStorage.setItem("tiros.pendingPost", postId)
    const profileHandle = profileHandleFromSearch(search)
    if (profileHandle)
      sessionStorage.setItem("tiros.pendingProfile", profileHandle)
    const joinCode = inviteCodeFromSearch(search)
    if (joinCode) sessionStorage.setItem("tiros.pendingInviteCode", joinCode)
    if (!isLoggedIn()) {
      /* a shared link (invite, post, profile, group code) goes straight to sign-in and opens
         after it; a plain visit first sees what Tiros is */
      const deep = invitation || postId || profileHandle || joinCode
      throw redirect({ to: deep ? "/login" : "/welcome" })
    }
  },
})

const AdminShell = lazy(() => import("@/components/AdminShell"))

function Layout() {
  const pathname = useLocation({ select: (location) => location.pathname })
  if (pathname === "/") return <Outlet />
  return (
    <Suspense fallback={null}>
      <AdminShell>
        <Outlet />
      </AdminShell>
    </Suspense>
  )
}
