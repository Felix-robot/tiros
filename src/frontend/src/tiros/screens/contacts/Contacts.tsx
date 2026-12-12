/* 我的联系人 (opened from the 我 tab; was the 通讯录 tab): a 新的联系人 row while requests wait, then people A–Z with an
   index, and its own search page (csearch). 新的联系人 and 群聊 also sit at the top of 消息.
   People = 联系人 (matched and both accepted, or a 联系人申请 the other side accepted) plus people you follow mutually.
   添加联系人 (header, V9 add-contact-sheet) opens the search: find someone by name or Tiros 号, open their page, 加联系人. */
import { useQuery } from "@tanstack/react-query"
import { type ReactNode, useEffect, useRef, useState } from "react"
import { type CommunityPublic, PublicProfilesService } from "@/client"
import { MEDIA_PX, useMediaUrl } from "../../api/base"
import { useMe } from "../../api/me"
import { Ico } from "../../core/icons"
import {
  Av,
  Badge,
  Blank,
  Circle,
  ErrorBlank,
  Hdr,
  Loading,
  SearchField,
} from "../../core/kit"
import { useNav } from "../../core/nav"
import { azGroups, norm } from "../../core/util"
import {
  incomingRequests,
  type PersonLite,
  rememberHandle,
  useContactPeople,
  useContactRelations,
  useGroupsCount,
  useRelationLabel,
} from "./people"

/** the matched part of a name in the accent (V9 hlt) */
export function hlt(text: string, q: string): ReactNode {
  const t = String(text ?? "")
  const s = q.trim()
  if (!s) return t
  const i = t.toLowerCase().indexOf(s.toLowerCase())
  if (i < 0) return t
  return (
    <>
      {t.slice(0, i)}
      <mark>{t.slice(i, i + s.length)}</mark>
      {t.slice(i + s.length)}
    </>
  )
}

/* second line: relation, then their 一句话介绍 (or @handle when they have none) */
const relLine = (p: PersonLite) =>
  ["互相关注", p.headline || (p.handle ? `@${p.handle}` : "")]
    .filter(Boolean)
    .join(" · ")

function PersonRow({
  p,
  q = "",
  cls = "frow",
}: {
  p: PersonLite
  q?: string
  cls?: string
}) {
  const nav = useNav()
  const avatar = useMediaUrl(p.avatarId, MEDIA_PX.avatar)
  const open = () =>
    void nav.push(
      p.handle
        ? { n: "person", id: p.handle }
        : { n: "person", p: { userId: p.id } },
    )
  return (
    <button type="button" className={`crow compact ${cls}`} onClick={open}>
      <Av name={p.name} id={p.id} src={avatar} />
      <div className="mid">
        <div className="nm">
          <b>{hlt(p.name, q)}</b>
        </div>
        <div className="pv">{q ? hlt(relLine(p), q) : relLine(p)}</div>
      </div>
    </button>
  )
}

export function ContactsScreen() {
  const me = useMe()
  const nav = useNav()
  const people = useContactPeople(me.id)
  const relations = useContactRelations()
  const nReq = incomingRequests(relations.data, me.id).length
  const scrollRef = useRef<HTMLDivElement>(null)
  const list = (people.data ?? []).filter((p) => p.id !== me.id)
  const az = azGroups(list, (p) => p.name)
  const nContacts = list.filter((p) => p.contact).length
  const nMutual = list.length - nContacts
  const jump = (L: string) => {
    const sc = scrollRef.current
    const sec = sc?.querySelector<HTMLElement>(`#fz-${L === "#" ? "hash" : L}`)
    if (sc && sec) sc.scrollTop = sec.offsetTop - 108
  }

  return (
    <>
      <Hdr
        l={<Circle icon="back" label="返回" onClick={() => void nav.pop()} />}
        c={
          <button
            type="button"
            className="search-cap glass"
            onClick={() => void nav.push({ n: "csearch" }, { fade: true })}
          >
            <Ico n="search" />
            <span>搜索联系人</span>
          </button>
        }
        r={
          <Circle
            icon="userplus"
            label="添加联系人"
            onClick={() => void nav.push({ n: "csearch" }, { fade: true })}
          />
        }
      />
      <div className="scroll ct-scroll" id="pg-friends" ref={scrollRef}>
        {nReq ? (
          <div className="list">
            <button
              type="button"
              className="crow compact jg-row cr-entry"
              onClick={() => void nav.push({ n: "contactreqs" })}
            >
              <span className="gi-lg">
                <Ico n="userplus" />
              </span>
              <div className="mid">
                <div className="nm">
                  <b>新的联系人</b>
                </div>
              </div>
              <span className="trail">
                <Badge n={nReq} />
                <Ico n="chev" c="chev" />
              </span>
            </button>
          </div>
        ) : null}
        {people.isPending ? (
          <Loading />
        ) : people.isError ? (
          <ErrorBlank
            error={people.error}
            retry={() => void people.refetch()}
          />
        ) : list.length ? (
          <>
            {az.map(([L, xs]) => (
              <div
                className="az-sec"
                id={`fz-${L === "#" ? "hash" : L}`}
                key={L}
              >
                <div className="az-h">{L}</div>
                <div className="list">
                  {xs.map((p) => (
                    <PersonRow key={p.id} p={p} />
                  ))}
                </div>
              </div>
            ))}
            <p className="foot center">
              {nContacts} 位联系人{nMutual ? ` · ${nMutual} 位互相关注` : ""}
            </p>
          </>
        ) : (
          <Blank title="还没有联系人">
            让 Tiro 帮你找人，或点右上角搜索名字、Tiros
            号添加联系人；互相关注的人也会显示在这里。
          </Blank>
        )}
      </div>
      {list.length ? (
        <nav className="az" aria-label="按字母跳转" data-prefix="fz">
          {az.map(([L]) => (
            <button
              type="button"
              key={L}
              aria-label={`跳到 ${L}`}
              onClick={() => jump(L)}
            >
              {L}
            </button>
          ))}
        </nav>
      ) : null}
    </>
  )
}

function GroupRow({ g, q }: { g: CommunityPublic; q: string }) {
  const nav = useNav()
  const name = g.my_alias || g.name
  return (
    <button
      type="button"
      className="crow compact"
      onClick={() => void nav.push({ n: "group", id: g.id })}
    >
      <Av name={name} id={g.id} />
      <div className="mid">
        <div className="nm">
          <b>{hlt(name, q)}</b>
        </div>
        <div className="pv">群聊 · {g.member_count} 位成员</div>
      </div>
    </button>
  )
}

function useDebounced<T>(v: T, ms: number) {
  const [d, setD] = useState(v)
  useEffect(() => {
    const t = window.setTimeout(() => setD(v), ms)
    return () => window.clearTimeout(t)
  }, [v, ms])
  return d
}

/** 找人 (csearch, from the 消息 ＋ menu): 好友 (互相关注, old contacts) and joined groups on this device, then other
    people from 搜索用户 with where I stand with them (互相关注 / 已关注 / 关注了你) */
export function ContactSearchScreen() {
  const me = useMe()
  const nav = useNav()
  const [q, setQ] = useState("")
  const people = useContactPeople(me.id)
  const groups = useGroupsCount()
  const term = useDebounced(q.trim(), 250)
  const remote = useQuery({
    queryKey: ["tiros", "people", "search", term],
    enabled: term.length > 0,
    staleTime: 30_000,
    queryFn: async () => {
      const hits = (
        await PublicProfilesService.profilesSearchPeople({
          query: { q: term, limit: 20 },
          throwOnError: true,
        })
      ).data
      for (const h of hits) rememberHandle(h.user_id, h.handle)
      return hits
    },
  })
  const n = norm(q)
  const ps = n
    ? (people.data ?? []).filter((p) =>
        norm(`${p.name}${p.handle ?? ""}`).includes(n),
      )
    : []
  const gs = n
    ? (groups.data ?? []).filter((g) =>
        norm(`${g.my_alias ?? ""}${g.name}`).includes(n),
      )
    : []
  /* people already listed under 好友 above are not repeated; everyone else the search found stays */
  const listed = new Set([me.id, ...ps.map((p) => p.id)])
  const others = (remote.data ?? []).filter((h) => !listed.has(h.user_id))

  return (
    <div className="scroll srch" style={{ paddingTop: 62 }}>
      <div className="search-wrap">
        <SearchField
          value={q}
          onChange={setQ}
          placeholder="搜索名字、Tiros 号或群聊"
          label="搜索"
          autoFocus
        />
        <button type="button" className="cancel" onClick={() => void nav.pop()}>
          取消
        </button>
      </div>
      <div id="sres">
        {n ? (
          <>
            {ps.length ? (
              <>
                <div className="sec-title">
                  <span>好友</span>
                </div>
                <div className="list plain">
                  {ps.map((p) => (
                    <PersonRow key={p.id} p={p} q={q} cls="" />
                  ))}
                </div>
              </>
            ) : null}
            {gs.length ? (
              <>
                <div className="sec-title">
                  <span>群聊</span>
                </div>
                <div className="list plain">
                  {gs.map((g) => (
                    <GroupRow key={g.id} g={g} q={q} />
                  ))}
                </div>
              </>
            ) : null}
            {!ps.length && !gs.length ? (
              <div className="blank">
                <b>好友里没有「{q.trim()}」</b>
              </div>
            ) : null}
            <div className="sec-title">
              <span>用户</span>
            </div>
            {remote.isPending && term ? (
              <Loading label="正在搜索" />
            ) : others.length ? (
              <div className="list plain">
                {others.map((h) => (
                  <OtherRow
                    key={h.user_id}
                    id={h.user_id}
                    name={h.display_name}
                    handle={h.handle}
                    headline={h.headline ?? ""}
                    avatarId={h.avatar_media_id}
                    q={q}
                  />
                ))}
              </div>
            ) : (
              <p className="foot">
                没有找到公开主页的「{q.trim()}
                」。能搜到的是允许被搜索的人，以及你的好友。
              </p>
            )}
          </>
        ) : null}
      </div>
    </div>
  )
}

function OtherRow({
  id,
  name,
  handle,
  headline,
  avatarId,
  q,
}: {
  id: string
  name: string
  handle: string
  headline: string
  avatarId: string | null
  q: string
}) {
  const nav = useNav()
  const me = useMe()
  const avatar = useMediaUrl(avatarId, MEDIA_PX.avatar)
  const state = useRelationLabel(me.id, id)
  return (
    <button
      type="button"
      className="crow compact"
      onClick={() => void nav.push({ n: "person", id: handle })}
    >
      <Av name={name} id={id} src={avatar} />
      <div className="mid">
        <div className="nm">
          <b>{hlt(name, q)}</b>
        </div>
        <div className="pv">{hlt(headline || `@${handle}`, q)}</div>
      </div>
      {state ? <span className="state">{state}</span> : null}
    </button>
  )
}
