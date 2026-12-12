/* 关注 / 粉丝 / 互相关注 ({n:"follows", id: userId, p:{which}}): cursor pages; when the owner keeps the list private
   only the reason reaches the page. 互相关注 (= 好友, who can 私信) is GET /users/{id}/following?mutual=true.
   FollowBtn is shared with the profile pages and 通知. */
import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { type ReactNode, useState } from "react"
import {
  type FollowSummary,
  FollowsService,
  type FollowUser,
  PersonaService,
  PrivacyService,
} from "@/client"
import { MEDIA_PX, useMediaUrl } from "../../api/base"
import { qk, useFollowSummary, useMe } from "../../api/me"
import { orgCall } from "../../api/org"
import { Ico } from "../../core/icons"
import { Av, Blank, ErrorBlank, Loading, NavBar, Seg } from "../../core/kit"
import { toast } from "../../core/layers"
import { type Route, useNav } from "../../core/nav"
import {
  errText,
  fmtN,
  knownHandle,
  pk,
  refreshRelations,
  rememberHandle,
  statusOf,
} from "./people"

type Which = "following" | "followers" | "mutual"

export function FollowBtn({
  userId,
  name,
  iFollow,
  followsMe,
  onChange,
}: {
  userId: string
  name: string
  iFollow: boolean
  followsMe: boolean
  onChange?: (s: FollowSummary) => void
}) {
  const qc = useQueryClient()
  const me = useMe()
  const [busy, setBusy] = useState(false)
  /* optimistic: the button and counts flip on tap, the server answer replaces them, a failure puts them back */
  const click = async () => {
    if (busy) return
    setBusy(true)
    const on = !iFollow
    const key = qk.followSummary(userId)
    const prev = qc.getQueryData<FollowSummary>(key)
    const guess: FollowSummary = {
      ...prev,
      user_id: userId,
      following_count: prev?.following_count ?? 0,
      followers_count: Math.max(
        0,
        (prev?.followers_count ?? 0) +
          (prev && prev.i_follow !== on ? (on ? 1 : -1) : 0),
      ),
      i_follow: on,
      follows_me: followsMe,
      mutual: on && followsMe,
    }
    void qc.cancelQueries({ queryKey: key })
    if (prev) qc.setQueryData(key, guess)
    onChange?.(guess)
    try {
      const opts = { path: { user_id: userId }, throwOnError: true as const }
      const s = (
        on
          ? await FollowsService.follow(opts)
          : await FollowsService.unfollow(opts)
      ).data
      qc.setQueryData(key, s)
      refreshRelations(qc, me.id)
      onChange?.(s)
      /* 互相关注: the server opened the chat with a greeting from me; show it in 消息 now */
      if (on && s?.mutual) {
        void qc.invalidateQueries({ queryKey: qk.dmList })
        toast(`你和 ${name} 互相关注了，可以在消息里聊天`)
      } else toast(on ? `已关注 ${name}` : `已取消关注 ${name}`)
    } catch (e) {
      if (prev) qc.setQueryData(key, prev)
      onChange?.(prev ?? { ...guess, i_follow: !on, mutual: !on && followsMe })
      toast(`${on ? "关注" : "取消关注"}没成功：${errText(e)}`)
    } finally {
      setBusy(false)
    }
  }
  return iFollow ? (
    <button
      type="button"
      className="btn line sm fbtn"
      aria-pressed="true"
      onClick={() => void click()}
    >
      {followsMe ? "互相关注" : "已关注"}
    </button>
  ) : (
    <button
      type="button"
      className="btn primary sm fbtn"
      aria-pressed="false"
      onClick={() => void click()}
    >
      {followsMe ? "回关" : "关注"}
    </button>
  )
}

function FollowRow({
  u,
  meId,
  over,
  setOver,
}: {
  u: FollowUser
  meId: string
  over?: FollowSummary
  setOver: (s: FollowSummary) => void
}) {
  const nav = useNav()
  const avatar = useMediaUrl(u.avatar_media_id, MEDIA_PX.avatar)
  const page = useQuery({
    queryKey: pk.page(u.user_id),
    enabled: !u.display_name,
    queryFn: async () =>
      (
        await PersonaService.getPersonPage({
          path: { user_id: u.user_id },
          throwOnError: true,
        })
      ).data,
    staleTime: 60_000,
  })
  const name = u.display_name || page.data?.full_name || "Tiros 用户"
  const iFollow = over ? over.i_follow : u.i_follow
  const followsMe = over ? over.follows_me : u.follows_me
  const self = u.user_id === meId
  const open = () => {
    if (self) return void nav.push({ n: "me" })
    const h = u.handle ?? knownHandle(u.user_id)
    void nav.push(
      h ? { n: "person", id: h } : { n: "person", p: { userId: u.user_id } },
    )
  }
  return (
    <div className="crow compact">
      <button type="button" className="pcell press" onClick={open}>
        <Av name={name} id={u.user_id} src={avatar} self={self} />
        <span className="nm">
          <b>{name}</b>
          <small>
            {self
              ? "你自己"
              : iFollow && followsMe
                ? "互相关注"
                : followsMe
                  ? "关注了你"
                  : u.handle
                    ? `@${u.handle}`
                    : "未公开主页"}
          </small>
        </span>
      </button>
      {self ? null : (
        <FollowBtn
          userId={u.user_id}
          name={name}
          iFollow={iFollow}
          followsMe={followsMe}
          onChange={setOver}
        />
      )}
    </div>
  )
}

export function FollowsScreen({ r }: { r: Route }) {
  const me = useMe()
  const nav = useNav()
  const userId = r.id || me.id
  const own = !!userId && userId === me.id
  const [which, setWhich] = useState<Which>(
    r.p?.which === "followers" || r.p?.which === "mutual"
      ? r.p.which
      : "following",
  )
  const [over, setOver] = useState<Record<string, FollowSummary>>({})
  const sum = useFollowSummary(userId)
  const page = useQuery({
    queryKey: pk.page(userId),
    enabled: !!userId && !own && !r.p?.name,
    queryFn: async () =>
      (
        await PersonaService.getPersonPage({
          path: { user_id: userId },
          throwOnError: true,
        })
      ).data,
    staleTime: 60_000,
  })
  const privacy = useQuery({
    queryKey: pk.privacy,
    enabled: own,
    queryFn: async () =>
      (await PrivacyService.getMyPrivacy({ throwOnError: true })).data,
  })
  const list = useInfiniteQuery({
    queryKey: pk.follows(userId, which),
    enabled: !!userId,
    retry: false,
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam }) => {
      const opts = {
        path: { user_id: userId },
        query: { limit: 30, cursor: pageParam },
        throwOnError: true as const,
      }
      const res =
        which === "mutual"
          ? await orgCall<{ items: FollowUser[]; next_cursor?: string | null }>(
              `/users/${userId}/following?mutual=true&limit=30${pageParam ? `&cursor=${encodeURIComponent(pageParam)}` : ""}`,
            )
          : (which === "following"
              ? await FollowsService.listFollowing(opts)
              : await FollowsService.listFollowers(opts)
            ).data
      for (const u of res.items) rememberHandle(u.user_id, u.handle)
      return res
    },
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  })
  const name = own ? me.name : String(r.p?.name ?? page.data?.full_name ?? "")
  const handle = own
    ? me.handle
    : String(r.p?.handle ?? knownHandle(userId) ?? "")
  const items = list.data?.pages.flatMap((p) => p.items) ?? []
  const s = sum.data
  const vis = privacy.data?.follows_visibility

  let body: ReactNode
  if (list.isPending) body = <Loading />
  else if (list.isError) {
    if (statusOf(list.error) === 403)
      body = (
        <Blank
          title={
            <>
              <Ico n="lockk" /> 列表不公开
            </>
          }
        >
          {s?.mutual
            ? "对方设置了关注列表仅自己可见。"
            : "对方没有向你公开关注列表，数量仍然可见。"}
        </Blank>
      )
    else
      body = <ErrorBlank error={list.error} retry={() => void list.refetch()} />
  } else
    body = (
      <>
        {own && vis && vis !== "ALL" ? (
          <p className="foot" style={{ margin: "0 0 8px" }}>
            {vis === "MUTUAL"
              ? "只有互相关注的人能看到你的列表"
              : "只有你能看到你的列表"}{" "}
            ·{" "}
            <button
              type="button"
              className="link"
              onClick={() => void nav.push({ n: "privacy" })}
            >
              隐私设置
            </button>
          </p>
        ) : null}
        {items.length ? (
          <div className="list plain">
            {items.map((u) => (
              <FollowRow
                key={u.user_id}
                u={u}
                meId={me.id}
                over={over[u.user_id]}
                setOver={(x) => setOver((o) => ({ ...o, [u.user_id]: x }))}
              />
            ))}
          </div>
        ) : (
          <Blank>
            {which === "following"
              ? "还没有关注任何人"
              : which === "mutual"
                ? own
                  ? "还没有互相关注的人。关注对方后就能私信"
                  : "还没有互相关注的人"
                : "还没有粉丝"}
          </Blank>
        )}
        {list.hasNextPage ? (
          <button
            type="button"
            className="more-row"
            disabled={list.isFetchingNextPage}
            onClick={() => void list.fetchNextPage()}
          >
            {list.isFetchingNextPage ? "正在加载…" : "加载更多"}
          </button>
        ) : null}
      </>
    )

  return (
    <>
      <NavBar t={name || (handle ? `@${handle}` : "关注")} />
      <div className="scroll fl-scroll">
        <Seg<Which>
          id="fl-seg"
          items={[
            ["following", `关注 ${s ? fmtN(s.following_count) : ""}`.trim()],
            ["followers", `粉丝 ${s ? fmtN(s.followers_count) : ""}`.trim()],
            [
              "mutual",
              `互相关注 ${s ? fmtN((s as { mutual_count?: number }).mutual_count ?? 0) : ""}`.trim(),
            ],
          ]}
          active={which}
          onChange={setWhich}
        />
        <div id="flres">{body}</div>
      </div>
    </>
  )
}
