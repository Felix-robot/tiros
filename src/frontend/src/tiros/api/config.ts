/* Optional services on this server (no sign-in needed), e.g. whether it can send email. null when the server
   does not answer, so callers fall back to the safe text. */
import { useQuery } from "@tanstack/react-query"
import type { PublicConfig } from "@/client"
import { UtilsService } from "./authCalls"

export type { PublicConfig }

export function usePublicConfig() {
  return useQuery({
    queryKey: ["tiros", "public-config"],
    queryFn: async (): Promise<PublicConfig | null> => {
      try {
        return (await UtilsService.publicConfig({ throwOnError: true })).data
      } catch {
        return null
      }
    },
    staleTime: 10 * 60_000,
  })
}
