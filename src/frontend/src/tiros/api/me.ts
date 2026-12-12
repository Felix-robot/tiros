/* The signed-in user: account + public profile (name, handle, avatar), shared by the drawer, headers and forms. */
import { useQuery } from "@tanstack/react-query"
import {
  FollowsService,
  MessagingService,
  PublicProfilesService,
  UsersService,
} from "@/client"
import { MEDIA_PX, useMediaUrl } from "./base"

export const qk = {
  me: ["tiros", "me"] as const,
  myProfile: ["tiros", "my-profile"] as const,
  followSummary: (userId: string) =>
    ["tiros", "follow-summary", userId] as const,
  dmList: ["tiros", "dm-list"] as const,
}

export const accountQuery = {
  queryKey: qk.me,
  queryFn: async () =>
    (await UsersService.readUserMe({ throwOnError: true })).data,
  staleTime: 5 * 60_000,
}
export function useAccount() {
  return useQuery(accountQuery)
}

/** null when the user has not set up a public profile yet */
export const myProfileQuery = {
  queryKey: qk.myProfile,
  queryFn: async () => {
    try {
      const d = (await PublicProfilesService.profilesGetMyPublicProfile()).data
      /* no page yet: the server sends null, which the client hands back as {} (12-12: saving 简介 then sent a
         body without handle / display_name and showed 「Tiros 号需要 3–32 位」) */
      return d && typeof d === "object" && "handle" in d && d.handle ? d : null
    } catch (e) {
      if ((e as { response?: { status?: number } }).response?.status === 404)
        return null
      throw e
    }
  },
  staleTime: 60_000,
}
export function useMyProfile() {
  return useQuery(myProfileQuery)
}

export interface Me {
  id: string
  name: string
  handle: string
  email: string
  bio: string
  institution: string
  avatarUrl: string | null
  avatarMediaId: string | null
  isAdmin: boolean
  ready: boolean
}

export function useMe(): Me {
  const acc = useAccount()
  const prof = useMyProfile()
  const avatarUrl = useMediaUrl(prof.data?.avatar_media_id, MEDIA_PX.avatar)
  const u = acc.data
  const p = prof.data
  return {
    id: u?.id ?? "",
    name:
      p?.display_name ||
      u?.full_name ||
      (u?.email ? u.email.split("@")[0] : ""),
    handle: p?.handle ?? "",
    email: u?.email ?? "",
    bio: p?.bio ?? "",
    institution: p?.institution ?? "",
    avatarUrl,
    avatarMediaId: p?.avatar_media_id ?? null,
    isAdmin: !!u?.is_superuser,
    ready: !!u,
  }
}

/** ``staleMs`` 0 on someone's profile: a follow-back since the last visit must show (互相关注 unlocks 私信) */
export function useFollowSummary(
  userId: string | null | undefined,
  staleMs = 60_000,
) {
  return useQuery({
    queryKey: qk.followSummary(userId ?? ""),
    enabled: !!userId,
    queryFn: async () =>
      (
        await FollowsService.followsSummary({
          path: { user_id: String(userId) },
          throwOnError: true,
        })
      ).data,
    staleTime: staleMs,
  })
}

/** unread direct messages for the tab badge (group rooms add theirs from the messages screens) */
export function useDmUnread() {
  return useQuery({
    queryKey: qk.dmList,
    queryFn: async () =>
      (await MessagingService.getConversations({ throwOnError: true })).data,
    refetchInterval: 30_000,
    staleTime: 15_000,
    select: (list) => list.reduce((n, c) => n + (c.unread_count ?? 0), 0),
  })
}
