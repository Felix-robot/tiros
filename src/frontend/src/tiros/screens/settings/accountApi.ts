/* Account calls. A password or email change returns a fresh token (the server revokes the older ones), and
   退出所有设备 revokes every token, this one included. */
import { type QueryClient, useQueryClient } from "@tanstack/react-query"
import { useNavigate } from "@tanstack/react-router"
import { UsersService } from "@/client"
import { clearPersisted } from "@/lib/persist"

export { type PublicConfig, usePublicConfig } from "../../api/config"

/** keep this device signed in after the server signed every other device out */
function keepToken(t?: string | null) {
  if (t) localStorage.setItem("access_token", t)
}

export async function changePassword(current: string, next: string) {
  const res = await UsersService.updatePasswordMe({
    body: { current_password: current, new_password: next },
    throwOnError: true,
  })
  keepToken(res.data.access_token)
}

export async function changeEmail(email: string, currentPassword: string) {
  const res = await UsersService.updateUserMe({
    body: { email, current_password: currentPassword },
    throwOnError: true,
  })
  keepToken(res.data.access_token)
  return res.data
}

/** 退出所有设备: every token stops working, this one included */
export async function revokeSessions() {
  await UsersService.revokeMySessions({ throwOnError: true })
}

/** sign out on this device: forget the token and every cached answer, then the sign-in page */
export function signOutHere(qc: QueryClient) {
  localStorage.removeItem("access_token")
  clearPersisted()
  void qc.cancelQueries()
  qc.clear()
}

export function useSignOut() {
  const qc = useQueryClient()
  const navigate = useNavigate()
  return () => {
    signOutHere(qc)
    void navigate({ to: "/login" })
  }
}
