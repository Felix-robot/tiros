/* 选择 (V9 pickusers, a page): search, people I chat with, mutual follows, followers; several can be picked; 完成.
   openPeoplePicker(nav, {title, selected, max, done}) opens it; done receives the people picked. */
import { useQuery } from "@tanstack/react-query"
import { useState } from "react"
import { FollowsService, type FollowUser } from "@/client"
import { useMe } from "../../api/me"
import { Ico } from "../../core/icons"
import { Loading, NavBar, PillBtn, SearchField } from "../../core/kit"
import { toast } from "../../core/layers"
import { type Nav, useNav } from "../../core/nav"
import { norm } from "../../core/util"
import { useChatList } from "./rows"
import { MAv } from "./ui"

export interface Picked {
  /** user id */
  id: string
  name: string
  handle?: string | null
}
interface Ctx {
  title: string
  sel: Picked[]
  max: number
  done: (people: Picked[]) => void
}
let ctx: Ctx | null = null

export function openPeoplePicker(
  nav: Nav,
  o: {
    title: string
    selected?: Picked[]
    max?: number
    done: (people: Picked[]) => void
  },
) {
  ctx = { title: o.title, sel: o.selected ?? [], max: o.max ?? 0, done: o.done }
  void nav.push({ n: "pickusers" })
}

interface Cand extends Picked {
  media?: string | null
  why: string
}

async function allFollows(
  kind: "following" | "followers",
  uid: string,
): Promise<FollowUser[]> {
  const out: FollowUser[] = []
  let cursor: string | null | undefined
  for (let i = 0; i < 5; i++) {
    const page = (
      kind === "following"
        ? await FollowsService.listFollowing({
            path: { user_id: uid },
            query: { limit: 100, cursor },
          })
        : await FollowsService.listFollowers({
            path: { user_id: uid },
            query: { limit: 100, cursor },
          })
    ).data
    out.push(...page.items)
    cursor = page.next_cursor
    if (!cursor) break
  }
  return out
}

export function PickUsersScreen() {
  const nav = useNav()
  const me = useMe()
  const c = ctx
  const [q, setQ] = useState("")
  const [sel, setSel] = useState<Picked[]>(() => c?.sel ?? [])
  const chats = useChatList()
  const following = useQuery({
    queryKey: ["tiros", "msgs", "following", me.id],
    enabled: !!me.id,
    staleTime: 60_000,
    queryFn: () => allFollows("following", me.id),
  })
  const followers = useQuery({
    queryKey: ["tiros", "msgs", "followers", me.id],
    enabled: !!me.id,
    staleTime: 60_000,
    queryFn: () => allFollows("followers", me.id),
  })
  if (!c)
    return (
      <>
        <NavBar t="选择" />
        <div className="scroll pk-scroll">
          <div className="blank">没有要选择的内容</div>
        </div>
      </>
    )
  const seen = new Set<string>([me.id])
  const take = (p: Cand) => {
    if (!p.id || seen.has(p.id)) return false
    seen.add(p.id)
    return true
  }
  const fol = (f: FollowUser, why: string): Cand => ({
    id: f.user_id,
    name: f.display_name || f.handle || "用户",
    handle: f.handle,
    media: f.avatar_media_id,
    why,
  })
  const recent = chats.rows
    .filter((r) => r.kind !== "group" && r.peerId)
    .map(
      (r): Cand => ({
        id: r.peerId ?? "",
        name: r.title,
        handle: r.handle,
        why: r.handle ? `@${r.handle}` : "最近聊天",
      }),
    )
    .filter(take)
    .slice(0, 6)
  const mutual = (following.data ?? [])
    .filter((f) => f.follows_me)
    .map((f) => fol(f, "互相关注"))
    .filter(take)
  const fans = (followers.data ?? [])
    .filter((f) => !f.i_follow)
    .map((f) => fol(f, "关注了你"))
    .filter(take)
  const rest = (following.data ?? [])
    .map((f) => fol(f, f.handle ? `@${f.handle}` : "你关注的人"))
    .filter(take)
  const on = (id: string) => sel.some((p) => p.id === id)
  const toggle = (p: Cand) => {
    if (on(p.id)) setSel((s) => s.filter((x) => x.id !== p.id))
    else if (c.max && sel.length >= c.max) toast(`最多选择 ${c.max} 人`)
    else setSel((s) => [...s, { id: p.id, name: p.name, handle: p.handle }])
  }
  const row = (p: Cand) => (
    <button
      type="button"
      key={p.id}
      className="row press pk-row"
      aria-pressed={on(p.id)}
      onClick={() => toggle(p)}
    >
      <MAv name={p.name} id={p.id} media={p.media} cls="sm" />
      <span className="tx">
        <b>{p.name}</b>
        <small>{p.why}</small>
      </span>
      <span className={`cbx ${on(p.id) ? "on" : ""}`} aria-hidden="true">
        <Ico n="check" />
      </span>
    </button>
  )
  const sec = (t: string, arr: Cand[]) =>
    arr.length ? (
      <div key={t}>
        <div className="cap">
          {t}
          <span className="cap-r">{arr.length}</span>
        </div>
        <div className="glist set">{arr.map(row)}</div>
      </div>
    ) : null
  const nq = norm(q)
  const all = [...recent, ...mutual, ...fans, ...rest]
  const hits = nq
    ? all.filter((p) => norm(p.name + (p.handle ?? "")).includes(nq))
    : []
  const loading = following.isLoading || followers.isLoading
  return (
    <>
      <NavBar
        t={c.title}
        right={
          <PillBtn
            label={`完成${sel.length ? `（${sel.length}）` : ""}`}
            onClick={() => {
              c.done(sel)
              ctx = null
              void nav.pop()
            }}
          />
        }
      />
      <div className="scroll pk-scroll">
        <SearchField value={q} onChange={setQ} placeholder="搜索" />
        {nq ? (
          hits.length ? (
            <div className="glist set">{hits.map(row)}</div>
          ) : (
            <div className="blank">没有找到「{q.trim()}」</div>
          )
        ) : (
          <>
            {sec("最近聊天", recent)}
            {sec("互关好友", mutual)}
            {sec("粉丝", fans)}
            {sec("关注", rest)}
            {loading ? (
              <Loading />
            ) : !all.length ? (
              <div className="blank">还没有可以选择的人</div>
            ) : null}
          </>
        )}
      </div>
    </>
  )
}
