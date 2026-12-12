/* A recommended person as V9 shows one: avatar, name, institution (self-reported, so labelled 自填 · 未认证)
   and headline. Used by find-people candidates and the research card's community recommendation. */
import { MEDIA_PX, useMediaUrl } from "../../api/base"
import { Av } from "../../core/kit"
import type { Route } from "../../core/nav"

export interface PersonBits {
  userId: string
  name: string
  handle?: string | null
  avatarMediaId?: string | null
  institution?: string | null
  headline?: string | null
}

/** the person page, by handle as the contacts group registers it, else by user id */
export const personRoute = (p: PersonBits): Route =>
  p.handle
    ? { n: "person", id: p.handle }
    : { n: "person", p: { userId: p.userId } }

export function PersonAv({ p, cls }: { p: PersonBits; cls?: string }) {
  const src = useMediaUrl(p.avatarMediaId, MEDIA_PX.avatar)
  return <Av name={p.name} id={p.userId} src={src} cls={cls} />
}

/** institution line: the school is what the person typed, never checked */
export function Inst({ p }: { p: PersonBits }) {
  if (!p.institution) return null
  return (
    <>
      {p.institution}
      <span className="pa-unver">自填 · 未认证</span>
    </>
  )
}
