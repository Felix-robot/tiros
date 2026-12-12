/* Choose people (V9 pickusers, as a sheet): for 只给谁看 / 不给谁看 and for @ in the composer.
   Sources: contacts, the people I follow and my followers; 好友 · 互相关注的人 · 粉丝, search over all. */
import { useQuery } from "@tanstack/react-query"
import { type ReactNode, useState } from "react"
import { ContactsService, FollowsService, type FollowUser } from "@/client"
import { useMe } from "../../api/me"
import { Ico } from "../../core/icons"
import { Blank, ErrorBlank, Loading, SearchField } from "../../core/kit"
import { closeLayer, openLayer, Sheet } from "../../core/layers"
import { norm } from "../../core/util"
import { K, notePerson, type Person } from "./api"
import { Hl } from "./bits"
import { AuthorAv } from "./PostRow"

interface Cand extends Person {
  rel: string
  contact: boolean
  mutual: boolean
  fan: boolean
}

async function follows(
  uid: string,
  dir: "following" | "followers",
): Promise<FollowUser[]> {
  const out: FollowUser[] = []
  let cursor: string | undefined
  for (let i = 0; i < 4; i++) {
    const o = {
      path: { user_id: uid },
      query: { cursor, limit: 50 },
      throwOnError: true as const,
    }
    const page = (
      dir === "following"
        ? await FollowsService.listFollowing(o)
        : await FollowsService.listFollowers(o)
    ).data
    out.push(...page.items)
    if (!page.next_cursor) break
    cursor = page.next_cursor
  }
  return out
}

function usePickable(uid: string) {
  return useQuery({
    queryKey: [...K.people, uid],
    enabled: !!uid,
    staleTime: 60_000,
    queryFn: async () => {
      const [contacts, following, followers] = await Promise.all([
        ContactsService.getContacts({ throwOnError: true }).then((r) =>
          r.data.filter((c) => c.status === "ACCEPTED"),
        ),
        follows(uid, "following"),
        follows(uid, "followers"),
      ])
      const map = new Map<string, Cand>()
      const get = (
        id: string,
        name: string | null | undefined,
        handle: string | null | undefined,
        avatar?: string | null,
      ) => {
        let c = map.get(id)
        if (!c) {
          c = {
            id,
            name: name || handle || "用户",
            handle,
            avatar,
            rel: "",
            contact: false,
            mutual: false,
            fan: false,
          }
          map.set(id, c)
        }
        c.handle = c.handle ?? handle
        c.avatar = c.avatar ?? avatar
        return c
      }
      for (const c of contacts)
        get(c.peer_id, c.peer_name, c.peer_handle).contact = true
      for (const f of following) {
        const c = get(f.user_id, f.display_name, f.handle, f.avatar_media_id)
        if (f.follows_me) c.mutual = true
      }
      for (const f of followers) {
        const c = get(f.user_id, f.display_name, f.handle, f.avatar_media_id)
        c.fan = true
        if (f.i_follow) c.mutual = true
      }
      for (const c of map.values()) {
        c.rel = c.mutual
          ? "互相关注"
          : c.fan
            ? "关注了你"
            : c.contact
              ? "好友"
              : c.handle
                ? `@${c.handle}`
                : ""
        notePerson({
          id: c.id,
          name: c.name,
          handle: c.handle,
          avatar: c.avatar,
        })
      }
      const all = [...map.values()].filter((c) => c.id !== uid)
      const rec = contacts
        .flatMap((c) => all.filter((x) => x.id === c.peer_id))
        .slice(0, 6)
      const inRec = new Set(rec.map((c) => c.id))
      return {
        all,
        rec,
        mutual: following.flatMap((f) =>
          all.filter((x) => x.id === f.user_id && x.mutual && !inRec.has(x.id)),
        ),
        fans: followers.flatMap((f) =>
          all.filter(
            (x) => x.id === f.user_id && !x.mutual && !inRec.has(x.id),
          ),
        ),
      }
    },
  })
}

function PickSheet({
  title,
  sel,
  needHandle,
  done,
}: {
  title: string
  sel: Person[]
  needHandle?: boolean
  done: (ps: Person[]) => void
}) {
  const me = useMe()
  const q = usePickable(me.id)
  const [picked, setPicked] = useState(() => new Map(sel.map((p) => [p.id, p])))
  const [s, setS] = useState("")
  const ok = (c: Cand) => !needHandle || !!c.handle
  const toggle = (c: Cand) =>
    setPicked((m) => {
      const next = new Map(m)
      if (next.has(c.id)) next.delete(c.id)
      else
        next.set(c.id, {
          id: c.id,
          name: c.name,
          handle: c.handle,
          avatar: c.avatar,
        })
      return next
    })
  const row = (c: Cand) => {
    const on = picked.has(c.id)
    return (
      // biome-ignore lint/a11y/useSemanticElements: V9 pickusers row (a button with a round check mark)
      <button
        type="button"
        key={c.id}
        className="row press pk-row"
        role="checkbox"
        aria-checked={on}
        onClick={() => toggle(c)}
      >
        <AuthorAv
          userId={c.id}
          name={c.name}
          handle={c.handle}
          media={c.avatar ?? undefined}
          cls="sm"
        />
        <span className="tx">
          <b>
            <Hl text={c.name} q={s} />
          </b>
          {c.rel ? <small>{c.rel}</small> : null}
        </span>
        <span className={`cbx ${on ? "on" : ""}`} aria-hidden="true">
          <Ico n="check" />
        </span>
      </button>
    )
  }
  const sec = (t: string, arr: Cand[]) =>
    arr.length ? (
      <>
        <div className="cap">
          {t}
          <span className="cap-r">{arr.length}</span>
        </div>
        <div className="glist set">{arr.map(row)}</div>
      </>
    ) : null
  const n = picked.size
  let body: ReactNode
  if (q.isPending) body = <Loading />
  else if (q.isError)
    body = <ErrorBlank error={q.error} retry={() => void q.refetch()} />
  else {
    const nq = norm(s)
    if (nq) {
      const hits = q.data.all.filter(
        (c) => ok(c) && norm(c.name + (c.handle ?? "")).includes(nq),
      )
      body = hits.length ? (
        <div className="glist set">{hits.map(row)}</div>
      ) : (
        <div className="blank">没有找到「{s.trim()}」</div>
      )
    } else {
      const rec = q.data.rec.filter(ok)
      const mutual = q.data.mutual.filter(ok)
      const fans = q.data.fans.filter(ok)
      body =
        rec.length || mutual.length || fans.length ? (
          <>
            {sec("好友", rec)}
            {sec("互相关注的人", mutual)}
            {sec("粉丝", fans)}
          </>
        ) : (
          <Blank title="还没有可以选的人">
            互相关注之后，就能在这里选到对方。
          </Blank>
        )
    }
  }
  return (
    <Sheet
      title={title}
      snaps={[0.92]}
      cls="pick-sheet"
      left={{ label: "取消" }}
      right={{
        label: `完成${n ? `（${n}）` : ""}`,
        onClick: () => {
          done([...picked.values()])
          void closeLayer()
        },
      }}
    >
      <SearchField value={s} onChange={setS} placeholder="搜索" />
      {body}
    </Sheet>
  )
}

export function openPeoplePicker(o: {
  title: string
  sel: Person[]
  needHandle?: boolean
  done: (ps: Person[]) => void
}) {
  openLayer(<PickSheet {...o} />, "sheet")
}
